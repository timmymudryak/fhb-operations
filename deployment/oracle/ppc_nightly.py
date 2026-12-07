"""Review and safely reconcile the FHB PPC pipeline on the always-on Oracle host."""
import collections
import fcntl
import json
import os
from datetime import datetime,timezone,timedelta
from pathlib import Path
import shutil
import subprocess
import tempfile
import stat
from uuid import uuid4
from zoneinfo import ZoneInfo

from daily_evidence import atomic, reader_for_host, ROOT
from leo_http import key_from_file
from portfolio_sources import census
from ppc_decisions import classify,identity,norm,phone,protected,street,time_at
from ppc_highlevel import Closed,HighLevel,PPC_SOURCES,hash_value

PACIFIC=ZoneInfo("America/Los_Angeles")
COHORT=datetime(2026,10,1,tzinfo=PACIFIC)
HOME=Path("/srv/fhb/system/runtime-state/cloud-jobs/ppc-grading")

def load(path,default):
    return json.loads(path.read_bytes()) if path.exists() else default


def rows(read,kind,query):
    result=[]; seen=set(); ids=set()
    q={"limit":100,**query}
    while True:
        page=read("leo_"+kind+"_list",q)
        for item in page[kind]:
            if item["id"] in ids:
                raise Closed("repeat Leo record in source pagination")
            ids.add(item["id"]);result.append(item)
        if "next_cursor" not in page:
            raise Closed("Leo source pagination incomplete")
        cur=page["next_cursor"]
        if cur in (None,"") and not page.get("has_more"):
            return result
        if not cur or cur in seen or not page[kind]:
            raise Closed("Leo source pagination incomplete")
        seen.add(cur);q={**q,"cursor":cur}


def events(read,lid):
    return {k:rows(read,k,{"lead_id":lid,**options}) for k,options in
            (("notes",{}),("messages",{"include_logged":"true"}),("calls",{"include":"transcript"}))}


def original_inquiry(opp,contact):
    # An opportunity recreated for an older contact cannot establish a new inquiry.
    # GHL opportunity and first-party contact creation must corroborate one source/time window.
    if norm(opp.get("source")) not in PPC_SOURCES or norm(contact.get("source"))!=norm(opp.get("source")):
        return None
    if not opp.get("createdAt") or not contact.get("dateAdded"):
        return None
    opportunity,first_contact=time_at(opp["createdAt"]),time_at(contact["dateAdded"])
    if abs(first_contact-opportunity)>timedelta(hours=24):
        return None
    return min(first_contact,opportunity)


def scope(opp,stage):
    return (opp["id"],opp["contactId"],opp["pipelineId"],opp["locationId"],stage,opp.get("status"))


def preserved(opp):
    transient={"pipelineStageId","updatedAt","lastStageChangeAt","lastStageChangeDate","lastUpdatedAt","indexVersion","lastActionDate"}
    return {k:v for k,v in opp.items() if k not in transient}


def archive(folder,day,report):
    target=folder/(day+"."+uuid4().hex+".json.age")
    with tempfile.NamedTemporaryFile(dir=folder,delete=False) as out:
        tmp=Path(out.name)
    try:
        with tmp.open("wb") as out:
            subprocess.run([shutil.which("age") or "/usr/local/bin/age","-r",(ROOT/"recovery-recipient.txt").read_text().strip()],
                           input=json.dumps(report,separators=(",",":")).encode(),stdout=out,check=True)
            out.flush();os.fsync(out.fileno())
        with tmp.open("rb") as f:
            if f.readline(22)!=b"age-encryption.org/v1\n":
                raise Closed("private receipt encryption did not finish")
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    return target.name


def check_write(api,read,ctx,folder,intents,workflow_review):
    oid,cid,lid,stage,target,stages= (ctx[k] for k in ("oid","cid","lid","stage","target","stages"))
    existing=api.opportunity(oid)
    if scope(existing,existing["pipelineStageId"])!=ctx["scope"] or existing.get("updatedAt")!=ctx["updated"]:
        return "opportunity changed before save"
    live=read("leo_lead_get",{"id":lid})
    if protected(live) or not identity(api.contact(cid),live):
        return "protected or changed identity on fresh read"
    fresh=events(read,lid)
    if hash_value(fresh)!=ctx["evidence_hash"] or hash_value(live["lead"])!=ctx["lead_hash"]:
        return "evidence changed before save"
    try:
        if not api.harmless(api.workflows(),workflow_review,(stage,target)):
            return "published workflow stage effects unverified"
    except Closed:
        return "published workflow definitions unavailable"
    final=api.opportunity(oid)
    if final!=existing:
        return "opportunity changed during side-effect review"
    intents[oid]={"from":stage,"to":target,"stage_id":stages[target],"before":preserved(final),"leo_id":lid,
                  "at":datetime.now(timezone.utc).isoformat(),"evidence":ctx["evidence_hash"]}
    atomic(folder/"intent.json",intents)
    try:
        api.set_stage(oid,stages[stage],target,stages)
    except Exception:
        pass  # A lost acknowledgement still needs an independent read.
    return reconcile(api,oid,intents[oid])


def reconcile(api,oid,intent):
    saved=api.opportunity(oid)
    if saved["pipelineStageId"]==intent["stage_id"] and preserved(saved)==intent["before"]:
        return "verified"
    return "previous write has unverified outcome"


def read_workflow_review():
    path=Path("/etc/fhb/ppc-reviewed-workflows.json")
    if not path.exists():
        return {}
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:
        raise Closed("workflow audit enrollment ownership changed")
    return load(path,{})


def run(api,read,folder,now):
    day=now.astimezone(PACIFIC).date().isoformat()
    initial=load(folder/"baseline.json",{})
    if not initial:
        raise Closed("verified review baseline missing")
    state=load(folder/"state.json",{})
    previous=state.get("records",{})
    issues=load(folder/"unresolved.json",{}).get("open",{})
    intents=load(folder/"intent.json",{})
    review=read_workflow_review()
    stages=api.stages(); names={v:k for k,v in stages.items()}
    gh=api.inventory(int(COHORT.timestamp()*1000),int(now.timestamp()*1000))
    leads,_=census(read)
    contacts={x["id"]:x for x in rows(read,"contacts",{})}
    phone_index=collections.defaultdict(set); email_index=collections.defaultdict(set); street_index=collections.defaultdict(set)
    for lid,l in leads.items():
        c=contacts.get(l.get("contactId"),{})
        for index,value in ((phone_index,phone(c.get("phone"))),(email_index,norm(l.get("contactEmail"))),(street_index,street(l.get("propertyLine1")))):
            if value:
                index[value].add(lid)
    counts=collections.Counter(); records={}; open_issues={}; items=[]
    old_until=time_at(state["last_scan"])-timedelta(days=2) if state.get("last_scan") else None
    changed=set()
    if old_until:
        for kind,field in (("notes","updated_since"),("calls","since"),("messages","updated_since")):
            changed.update(r["leadId"] for r in rows(read,kind,{field:old_until.isoformat()}) if r.get("leadId"))
    dup_contacts=collections.Counter(o.get("contactId") for o in gh.values())
    protected_contacts={o["contactId"] for o in gh.values() if o.get("contactId") and o["pipelineStageId"]==stages["Under Contract"]}
    for oid,opp in gh.items():
        baseline=initial.get(oid,{})
        if not baseline and norm(opp.get("source")) not in PPC_SOURCES:
            counts["unknown_source" if not opp.get("source") else "other_source"]+=1
            if not opp.get("source"):
                open_issues[oid]={"reason":"PPC source attribution missing","refs":[]}
            continue
        if baseline and time_at(baseline["inquiry"])<COHORT:
            counts["before_cohort"]+=1
            continue
        stage=names.get(opp["pipelineStageId"]); cid=opp.get("contactId"); old=previous.get(oid,{})
        row={"oid":oid,"stage":stage}; why=None; refs=[]
        if oid in intents:
            result=reconcile(api,oid,intents[oid])
            row["prior_write"]=result
            if result!="verified":
                why=result
            else:
                row["confirmed_intent"]=intents[oid]
        if not why and (cid in protected_contacts or baseline.get("stage")=="Under Contract"):
            row["result"]="protected";items.append(row);counts["protected"]+=1
            continue
        if not why and (not cid or not stage or dup_contacts[cid]!=1):
            why="unknown pipeline stage or multiple opportunities for this contact"
        if not why:
            person=api.contact(cid)
            if not baseline:
                original=original_inquiry(opp,person)
                if original is None:
                    why="original PPC inquiry date and source lack independent confirmation"
                elif original<COHORT:
                    counts["before_cohort"]+=1
                    continue
        if not why:
            candidates=set()
            for idx,value in ((phone_index,phone(person.get("phone"))),(email_index,norm(person.get("email"))),(street_index,street(person.get("address1")))):
                if value:
                    candidates.update(idx[value])
            if baseline.get("lead") in leads:
                candidates.add(baseline["lead"])
            profiles=[read("leo_lead_get",{"id":key}) for key in sorted(candidates)]
            matches=[p for p in profiles if identity(person,p)]
            if len(matches)!=1 or (baseline.get("lead") and matches[0]["lead_id"]!=baseline["lead"]):
                why="seller phone and property or email could not confirm one exact Leo file"
        if not why:
            profile=matches[0]; lid=profile["lead_id"]
            stamp=hash_value([scope(opp,stage),opp.get("updatedAt"),profile["lead"],person.get("phone"),person.get("email"),person.get("address1")])
            if protected(profile):
                row["result"]="protected";items.append(row);counts["protected"]+=1
                continue
            if (old.get("stamp")==stamp and old_until and lid not in changed and oid not in issues and
                not intents.get(oid) and int(hash_value(oid)[:4],16)%7!=now.astimezone(PACIFIC).weekday()):
                records[oid]=old;counts["unchanged_verified_inputs"]+=1
                continue
            stream=events(read,lid)
            bound=time_at(baseline["through"]) if baseline.get("through") and not baseline.get("unresolved") and stage==baseline.get("stage") else None
            dest,reason,refs=classify(profile,stream,bound,stage,baseline.get("unresolved"))
            row.update(leo_id=lid,proposed=dest,reason=reason,refs=[list(ref) for ref in refs])
            if not dest:
                why=reason
            elif dest!=stage:
                if dest not in stages or (stage!="New PPC Leads" and not refs):
                    why="corroborated stage route unavailable"
                else:
                    ctx={"oid":oid,"cid":cid,"lid":lid,"stage":stage,"target":dest,"stages":stages,"scope":scope(opp,opp["pipelineStageId"]),
                         "updated":opp.get("updatedAt"),"evidence_hash":hash_value(stream),"lead_hash":hash_value(profile["lead"])}
                    # Write-ahead evidence is durable before the native mutation is attempted.
                    row["source_archive"]=archive(folder,day,{"native_before":opp,"leo":profile,"sources":stream,"review":row})
                    result=check_write(api,read,ctx,folder,intents,review)
                    if result=="verified":
                        row["confirmed_intent"]=intents[oid]
                    else:
                        why=result
            records[oid]={"stamp":stamp,"lead":lid}
        if why:
            open_issues[oid]={"reason":why,"stage":stage,"leo_id":row.get("leo_id"),"refs":[list(ref) for ref in refs]}
        row["result"]="unresolved" if why else "verified_write" if row.get("confirmed_intent") else "retained"
        items.append(row);counts[row["result"]]+=1
    for oid in initial.keys()-gh.keys():
        open_issues[oid]={"reason":"previously reviewed opportunity absent from current same-window census","refs":[]}
    for oid in intents.keys()-gh.keys():
        open_issues[oid]={"reason":"prior unverified write absent from live census","refs":[]}
    delta={oid:i for oid,i in open_issues.items() if i!=issues.get(oid)}
    receipt=archive(folder,day,{"observed_at":now.isoformat(),"counts":counts,"decisions":items,
                               "open":open_issues,"new_or_changed":delta,"resolved":sorted(issues.keys()-open_issues.keys())})
    atomic(folder/"unresolved.json",{"open":open_issues,"new_or_changed":delta,"resolved":sorted(issues.keys()-open_issues.keys()),"receipt":receipt})
    atomic(folder/"state.json",{"last_scan":now.isoformat(),"records":records,"counts":counts,"receipt":receipt})
    for item in items:
        if item.get("confirmed_intent"):
            intents.pop(item["oid"],None)
    atomic(folder/"intent.json",intents)
    return {"status":"completed","new_or_changed":len(delta),"open":len(open_issues),"counts":counts,"receipt":receipt}


def main():
    os.umask(0o077)
    if not HOME.is_dir():
        raise Closed("Oracle grading state is not enrolled")
    with (HOME/"run.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        key=Path("/srv/fhb/keys/ghl-ppc")
        if not key.exists():
            from sys import exit
            print("Waiting for the dedicated HighLevel PPC integration. No grading run completed.",flush=True)
            exit(78)
        token=key_from_file(key)
        print(json.dumps(run(HighLevel(token),reader_for_host(),HOME,datetime.now(timezone.utc))))


if __name__=="__main__":
    main()
