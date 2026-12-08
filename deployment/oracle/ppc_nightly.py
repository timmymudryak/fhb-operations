"""Review and safely reconcile the FHB PPC pipeline on the always-on Oracle host."""
import collections
import fcntl
import json
import os
import re
import sys
from datetime import datetime,timezone,timedelta
from pathlib import Path
import shutil
import subprocess
import tempfile
import traceback
import stat
from uuid import uuid4
from zoneinfo import ZoneInfo

from daily_evidence import atomic, sha_file, ROOT
from leo_http import key_from_file
from field_evidence import attributed
from portfolio_sources import census
from ppc_decisions import classify,identity_gap,norm,phone,protected,street,time_at
from ppc_highlevel import Closed,HighLevel,PPC_SOURCES,QUALIFIED,hash_value
from ppc_release import runtime_receipt
from ppc_budget_snapshot import snapshot as snapshot_budget
from ppc_seller_reader import ppc_reader_for_host
from ppc_release_evidence import approval_for,verified_refs
from ppc_semantic_review import SemanticReviewer
from ppc_openai_review import OpenAISemanticReviewer,REJECTION_HOLDS

PACIFIC=ZoneInfo("America/Los_Angeles")
COHORT=datetime(2026,10,1,tzinfo=PACIFIC)
HOME=Path("/srv/fhb/system/runtime-state/cloud-jobs/ppc-grading")
SOURCE_HOLDS={"semantic authorization or primary citations changed before save","semantic pilot fresh citation proof changed","latest human or seller evidence needs interpretation","insufficient evidence for a grading decision","changed historical evidence precedes a later documented outcome",
              "seller phone and property or email could not confirm one exact Leo file",
              "original PPC inquiry date and source lack independent confirmation","unknown pipeline stage or multiple opportunities for this contact",
              "published workflow would run or has unverified stage effects","published workflow stage effects unverified",
              "published workflow definitions unavailable","previous write has unverified outcome","protected or changed identity on fresh read",
              "opportunity changed before save","opportunity changed during side-effect review","evidence changed before save","corroborated stage route unavailable"}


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
    fields={"notes":("id","leadId","kind","tag","body","author","createdAt","editedAt"),
            "messages":("id","leadId","contactId","direction","fromE164","toE164","body","createdAt","sentBy","sentVia","logged","isReaction"),
            "calls":("id","leadId","contactId","direction","fromE164","toE164","status","startedAt","answeredAt","voicemail","transcript","hasRecording")}
    stream={}
    for kind,options in (("notes",{}),("messages",{"include_logged":"true"}),("calls",{"include":"transcript"})):
        source=rows(read,kind,{"lead_id":lid,**options})
        stream[kind]=sorted(({k:r.get(k) for k in fields[kind]} for r in source),key=lambda r:r["id"])
    return stream


def match_seller(read,person,profile,binding,inquiry,unique,source,opportunity_created=None):
    gap=identity_gap(person,profile,binding,inquiry,unique)
    if gap!="historical identity known but original inquiry minute is uncorroborated" or norm(source)!="ppc call":
        return gap,None
    lid=profile["lead_id"];when=time_at(inquiry).replace(second=0,microsecond=0)
    matches=[]
    origin=(binding or {}).get("original_inbound_call") or {}
    pinned=(origin.get("opportunity_created") and opportunity_created and
            time_at(origin["opportunity_created"])==time_at(opportunity_created)==time_at(inquiry) and
            origin.get("native_created")==profile["lead"].get("created_at"))
    for call in rows(read,"calls",{"lead_id":lid}):
        if (call.get("direction")=="inbound" and phone(call.get("fromE164"))==phone(person.get("phone"))
                and attributed(profile,lid,call,call.get("fromE164")) and call.get("startedAt")
                and (time_at(call["startedAt"]).replace(second=0,microsecond=0)==when or
                     (pinned and call["id"]==origin.get("id") and call["startedAt"]==origin.get("at")))):
            matches.append(call["id"])
    return (None,matches[0]) if len(matches)==1 else (gap,None)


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
    transient={"pipelineStageId","updatedAt","lastStageChangeAt","lastStageChangeDate","lastUpdatedAt","indexVersion","lastActionDate","pipelineStageUId","stageTime","effectiveProbability"}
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
    if not api.single_opportunity(cid,oid):
        return "unknown pipeline stage or multiple opportunities for this contact"
    existing=api.opportunity(oid)
    if scope(existing,existing["pipelineStageId"])!=ctx["scope"] or existing.get("updatedAt")!=ctx["updated"]:
        return "opportunity changed before save"
    live=read("leo_lead_get",{"id":lid})
    contact=api.contact(cid)
    current_sellers={r["id"] for r in rows(read,"leads",{"phone":contact["phone"],"archived":"any"})} if phone(contact.get("phone")) else set()
    current_unique=current_sellers=={lid}
    gap,inquiry_ref=match_seller(read,contact,live,ctx.get("binding"),ctx.get("inquiry"),current_unique,ctx.get("source"),existing.get("createdAt"))
    if lid not in current_sellers or current_unique!=ctx.get("unique",False) or protected(live) or gap or inquiry_ref!=ctx.get("inquiry_ref"):
        return "protected or changed identity on fresh read"
    fresh=events(read,lid)
    if hash_value(fresh)!=ctx["evidence_hash"] or hash_value(live["lead"])!=ctx["lead_hash"]:
        return "evidence changed before save"
    if ctx.get("semantic_approval"):
        approved=approval_for(ctx["semantic_proposal"],live,fresh,ctx["semantic_start"],current_unique,ctx["semantic_provider"])
        if approved!=ctx["semantic_approval"]:return "semantic authorization or primary citations changed before save"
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


def proof(folder,name,run_id):
    if not name or not isinstance(name,dict) or name.get("environment")!=run_id:
        return False
    filename=name.get("receipt","")
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9a-f]{32}\.json\.age",filename):
        return False
    path=folder/filename
    return path.is_file() and not path.is_symlink() and sha_file(path)==name["sha256"]


def read_workflow_review():
    path=Path(__file__).with_name("ppc-reviewed-workflows.json")
    if not path.exists():
        return {}
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:
        raise Closed("workflow audit enrollment ownership changed")
    return load(path,{})


def advisory_review(reviewers,profile,stream,start):
    """Only an explicitly enrolled reviewer can see eligible ambiguous original evidence."""
    lid=profile["lead_id"];verified=verified_refs(profile,stream)
    if not any(("calls",c["id"]) in verified and c.get("transcript") and time_at(c["startedAt"])>=start for c in stream["calls"]):
        return None
    local,external=reviewers
    if external.release_context():
        return external.review(lid,stream,start,verified_refs=verified,profile=profile)
    if local.unavailable is None:
        return local.review(lid,stream,start,verified_refs=verified)
    return {"status":"coverage_gap","reason":"no_verified_enrollment","suggested_stage":None,"citations":[]}


def run(api,read,folder,now,reviewers=None):
    if reviewers is None:reviewers=SemanticReviewer.from_enrollment(),OpenAISemanticReviewer.from_enrollment()
    day=now.astimezone(PACIFIC).date().isoformat()
    initial=load(folder/"baseline.json",{})
    if not initial:
        raise Closed("verified review baseline missing")
    state=load(folder/"state.json",{})
    previous=state.get("records",{})
    prior_issues=load(folder/"unresolved.json",{})
    issues=prior_issues.get("open",{})
    intents=load(folder/"intent.json",{})
    review=read_workflow_review()
    prior_index=load(folder/"ppc-prior.json",{})
    legacy=prior_index.get("prior_unresolved",{})
    versions=api.workflows()
    release=runtime_receipt()
    gate_files={k:v for k,v in release["files"].items() if k not in {"ppc_owner.py","ppc_prior.py","ppc_release.py"}}
    version=hash_value([5,gate_files,prior_index.get("archive"),api.enrollment,versions,review,sha_file(Path(__file__).with_name("ppc_workflow_audit.json"))])
    dry=state.get("dry_run"); pilot=state.get("pilot")
    if not proof(folder,dry,version):
        dry=None;pilot=None
    if not proof(folder,pilot,version):
        pilot=None
    phase="dry_run" if dry is None else "pilot" if pilot is None else "active"
    ready={}; pilot_attempted=False; pilot_verified=None
    semantic_gates=state.get("semantic_gates",{}); semantic_ready=collections.defaultdict(dict)
    semantic_attempted=False; semantic_verified={}
    stages=api.stages(); names={v:k for k,v in stages.items()}
    gh=api.inventory(int(COHORT.timestamp()*1000),int(now.timestamp()*1000))
    leads,_=census(read)
    phone_index={}; email_index=collections.defaultdict(set); street_index=collections.defaultdict(set)
    for lid,l in leads.items():
        for index,value in ((email_index,norm(l.get("contactEmail"))),(street_index,street(l.get("propertyLine1")))):
            if value:
                index[value].add(lid)
    counts=collections.Counter(); advice_counts=collections.Counter(); advice={}; advisory_queue={}; records={}; open_issues={}; source_holds={}; items=[]
    dup_contacts=collections.Counter(o.get("contactId") for o in gh.values())
    protected_stage_names={"Under Contract","Closed","Closed & Funded"}
    protected_stage_ids={stages[n] for n in protected_stage_names if n in stages}
    protected_contacts={o["contactId"] for o in gh.values() if o.get("contactId") and o["pipelineStageId"] in protected_stage_ids}
    for index,(oid,opp) in enumerate(gh.items()):
        if index%20==0:
            atomic(folder/"progress.json",{"started":now.isoformat(),"phase":phase,"processed":index,"inventory":len(gh)})
        baseline=initial.get(oid,{})
        if not baseline and norm(opp.get("source")) not in PPC_SOURCES:
            counts["unknown_source" if not opp.get("source") else "other_source"]+=1
            if not opp.get("source"):
                source_holds[oid]={"reason":"PPC source attribution missing","refs":[]}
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
        if not why and (cid in protected_contacts or baseline.get("stage") in protected_stage_names):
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
            primary_phone=phone(person.get("phone"))
            if primary_phone and primary_phone not in phone_index:
                # Leo's contacts directory contains disposition parties. The native lead
                # search covers seller phones, including secondary numbers and archived deals.
                phone_index[primary_phone]={r["id"] for r in rows(read,"leads",{"phone":person["phone"],"archived":"any"})}
            candidates=set(phone_index.get(primary_phone,set()))
            for idx,value in ((email_index,norm(person.get("email"))),(street_index,street(person.get("address1")))):
                if value:
                    candidates.update(idx[value])
            if baseline.get("lead") in leads:
                candidates.add(baseline["lead"])
            profiles=[read("leo_lead_get",{"id":key}) for key in sorted(candidates)]
            binding=prior_index.get("identities",{}).get(oid)
            inquiry=baseline.get("inquiry")
            unique=(len(phone_index.get(phone(person.get("phone")),set()))==1)
            checks={p["lead_id"]:match_seller(read,person,p,binding,inquiry,phone_index.get(primary_phone,set())=={p["lead_id"]},opp.get("source"),opp.get("createdAt")) for p in profiles}
            matches=[p for p in profiles if checks[p["lead_id"]][0] is None]
            if len(matches)!=1 or (baseline.get("lead") and matches[0]["lead_id"]!=baseline["lead"]):
                preferred=next((p for p in profiles if p["lead_id"]==baseline.get("lead")),None)
                if preferred is None and len(profiles)==1:preferred=profiles[0]
                gap=checks[preferred["lead_id"]][0] if preferred else None
                if len(matches)>1:gap="multiple native seller files satisfy the available evidence"
                why="Identity hold: "+(gap or "no single exact corroborated seller property")
        if not why:
            profile=matches[0]; lid=profile["lead_id"]
            inquiry_ref=checks[lid][1]
            if inquiry_ref:row["original_inquiry_call"]=inquiry_ref
            stamp=hash_value([scope(opp,stage),opp.get("updatedAt"),profile["lead"],person.get("phone"),person.get("email"),person.get("address1")])
            if protected(profile):
                row["result"]="protected";items.append(row);counts["protected"]+=1
                continue
            stream=events(read,lid)
            event_hash=hash_value(stream)
            if (phase=="active" and old.get("stamp")==stamp and old.get("source_hash")==event_hash
                    and oid not in issues and old.get("source_hold") is not True and not old.get("semantic_proposal") and not intents.get(oid)):
                records[oid]=old;counts["unchanged_verified_inputs"]+=1
                continue
            event_hashes={r["id"]:hash_value(r) for group in stream.values() for r in group}
            old_hashes=old.get("event_hashes")
            revised={key for key,value in event_hashes.items() if old_hashes is not None and old_hashes.get(key)!=value}
            original_unclear=bool(baseline.get("unresolved"))
            bound=time_at(baseline["through"]) if baseline.get("through") else None
            if old.get("confirmed_stage")==stage and old.get("confirmed_at"):
                bound=time_at(old["confirmed_at"]); original_unclear=False
            elif baseline and stage!=baseline.get("stage"):
                original_unclear=True
                if opp.get("lastStageChangeAt"):
                    bound=max(bound,time_at(opp["lastStageChangeAt"])) if bound else time_at(opp["lastStageChangeAt"])
            dest,reason,refs=classify(profile,stream,bound,stage,original_unclear,revised,implicit_subject=unique)
            semantic=None;cached=None;start=None
            if not dest and reason in {"latest human or seller evidence needs interpretation","insufficient evidence for a grading decision"}:
                start=bound or (time_at(inquiry) if inquiry else COHORT)
                if original_unclear and inquiry and stage==baseline.get("stage"):
                    start=time_at(inquiry)
                if baseline and stage!=baseline.get("stage") and not opp.get("lastStageChangeAt"):
                    # A human or unknown actor moved the stage. A missing boundary gives the
                    # semantic reviewer no proof that contradictory evidence is genuinely newer.
                    start=now
                previous_proposal=old.get("semantic_proposal") or {}
                if (previous_proposal.get("source_hash")==event_hash and previous_proposal.get("start")==start.isoformat()
                        and previous_proposal.get("proposal",{}).get("provider_receipt")):
                    from ppc_openai_review import verify_provider_receipt,matches_current_request
                    context=reviewers[1].release_context()
                    prior=previous_proposal["proposal"]
                    if context and verify_provider_receipt(prior,context) and matches_current_request(prior,profile,stream,start,verified_refs(profile,stream)):
                        cached=prior
                optional=cached or advisory_review(reviewers,profile,stream,start)
                if optional is not None:
                    row["advisory"]=optional;advice_counts[optional["status"]+"/"+optional["reason"]]+=1
                    if optional["status"]=="coverage_gap" and optional["reason"] in REJECTION_HOLDS|{"daily_budget_exhausted","monthly_budget_exhausted","run_budget_exhausted","provider_unavailable","provider_request_failed","budget_ledger_unavailable","already_reserved","no_verified_enrollment","project_key_missing"}:
                        advisory_queue[oid]={"reason":optional["reason"],"leo_id":lid,"source_sha256":event_hash}
                    if optional["status"]=="proposal":
                        advice[oid]=optional
                        if optional.get("provider_receipt"):cached=optional
                        semantic=approval_for(optional,profile,stream,start,unique,reviewers[1])
                        if semantic:
                            dest=semantic["stage"];reason="calibrated proposal independently corroborated by current primary evidence";refs=semantic["refs"]
            row.update(leo_id=lid,proposed=dest,reason=reason,refs=[list(ref) for ref in refs])
            if not dest:
                why=reason
            elif dest!=stage:
                if dest not in stages or (stage!="New PPC Leads" and not refs):
                    why="corroborated stage route unavailable"
                else:
                    ctx={"oid":oid,"cid":cid,"lid":lid,"stage":stage,"target":dest,"stages":stages,"scope":scope(opp,opp["pipelineStageId"]),
                         "updated":opp.get("updatedAt"),"evidence_hash":hash_value(stream),"lead_hash":hash_value(profile["lead"])}
                    ctx.update(binding=binding,inquiry=inquiry,unique=unique,inquiry_ref=inquiry_ref,source=opp.get("source"))
                    candidate=hash_value([oid,cid,lid,stage,dest,ctx["evidence_hash"],ctx["lead_hash"],semantic])
                    gate_key=None
                    if semantic:
                        # The gate is per approved model/stage, not per seller or individual quotes.
                        gate_key=hash_value([version,semantic["model"],semantic["calibration_sha256"],dest])
                        sg=semantic_gates.get(gate_key,{})
                        semantic_active=proof(folder,sg.get("pilot"),gate_key)
                        semantic_dry=sg.get("dry_run") or {}
                        semantic_preflight=(proof(folder,semantic_dry,gate_key) and semantic_dry.get("eligible",{}).get(oid)==candidate)
                        ctx.update(semantic_approval=semantic,semantic_proposal=cached,semantic_start=start,semantic_provider=reviewers[1])
                    try:
                        safe=api.harmless(versions,review,(stage,dest))
                    except Closed:
                        safe=False
                    if safe and not api.single_opportunity(cid,oid):
                        why="unknown pipeline stage or multiple opportunities for this contact"
                    elif not safe:
                        why="published workflow would run or has unverified stage effects"
                        if dest in QUALIFIED and versions.get("8a0ba82a-d322-4f25-9fb4-ba7d0257a194",[0])[0]==8:
                            times={r["id"]:time_at(r.get("createdAt") or r["startedAt"]) for group in stream.values() for r in group}
                            dates=[times.get(rid) for _,rid in refs]
                            if stage in QUALIFIED or baseline.get("stage") in QUALIFIED or old.get("confirmed_stage") in QUALIFIED:
                                why="Ads conversion hold: earlier qualification already documented"
                            elif not dates or any(d is None or d.astimezone(PACIFIC).date()!=now.astimezone(PACIFIC).date() for d in dates):
                                why="Ads conversion hold: historical or undated qualification; action cannot set original time"
                            else:
                                why="Ads conversion hold: current qualification; first enrollment and original conversion time unverified"
                    elif semantic and not semantic_active and not semantic_preflight:
                        semantic_ready[gate_key][oid]=candidate
                        if phase!="active":ready[oid]=candidate
                        row["preflight"]="calibrated proposal, separate sealed model preflight"
                    elif semantic and not semantic_active and semantic_attempted:
                        row["preflight"]="another controlled model pilot must finish"
                    elif phase=="dry_run":
                        ready[oid]=candidate
                        row["preflight"]="eligible, read only"
                    elif phase=="pilot" and (pilot_attempted or (dry or {}).get("eligible",{}).get(oid)!=candidate):
                        row["preflight"]="awaiting eligible pilot"
                        ready[oid]=candidate
                    else:
                        if phase=="pilot":
                            pilot_attempted=True
                        if semantic and not semantic_active:semantic_attempted=True
                        row["source_archive"]=archive(folder,day,{"native_before":opp,"leo":profile,"sources":stream,"review":row})
                        result=check_write(api,read,ctx,folder,intents,review)
                        if result=="verified":
                            row["confirmed_intent"]=intents[oid]
                            if phase=="pilot" or (semantic and not semantic_active):
                                check=read("leo_lead_get",{"id":lid})
                                if reconcile(api,oid,intents[oid])=="verified" and not protected(check) and api.workflows()==versions:
                                    if phase=="pilot":pilot_verified=oid
                                    if semantic and not semantic_active:
                                        reread=events(read,lid)
                                        if (hash_value(reread)==ctx["evidence_hash"] and
                                            approval_for(cached,check,reread,start,unique,reviewers[1])==semantic):
                                            semantic_verified[gate_key]=oid
                                        else:why="semantic pilot fresh citation proof changed"
                                else:
                                    why="pilot did not pass the independent release check"
                        else:
                            why=result
            records[oid]={"stamp":stamp,"source_hash":event_hash,"event_hashes":event_hashes,"lead":lid}
            if cached and start:
                records[oid]["semantic_proposal"]={"source_hash":event_hash,"start":start.isoformat(),"proposal":cached}
            if row.get("confirmed_intent") and not why:
                records[oid].update(confirmed_stage=row["confirmed_intent"]["to"],confirmed_at=now.isoformat())
            elif old.get("confirmed_stage")==stage and old.get("confirmed_at"):
                records[oid].update(confirmed_stage=stage,confirmed_at=old["confirmed_at"])
        if why:
            detail={"reason":why,"stage":stage,"leo_id":row.get("leo_id"),"refs":[list(ref) for ref in refs]}
            if why in SOURCE_HOLDS or why.startswith(("Ads conversion hold:","Identity hold:")):
                if oid in records:records[oid]["source_hold"]=True
                source_holds[oid]=detail
                if oid in legacy:
                    open_issues[oid]={**legacy[oid],"stage":stage,"refs":[],"previous_review":True}
            else:
                if oid in legacy and not refs:
                    detail={**legacy[oid],"stage":stage,"refs":[],"previous_review":True}
                open_issues[oid]=detail
        row["result"]="source_hold" if oid in source_holds else "unresolved" if why else "verified_write" if row.get("confirmed_intent") else "retained"
        items.append(row);counts[row["result"]]+=1
    atomic(folder/"progress.json",{"started":now.isoformat(),"phase":phase,"processed":len(gh),"inventory":len(gh)})
    for oid in initial.keys()-gh.keys():
        source_holds[oid]={"reason":"previously reviewed opportunity absent from current same-window census","refs":[]}
    for oid in intents.keys()-gh.keys():
        source_holds[oid]={"reason":"prior unverified write absent from live census","refs":[]}
    delta={oid:i for oid,i in open_issues.items() if i!=issues.get(oid) and not i.get("previous_review")}
    signal={oid:value for oid,value in prior_issues.get("signal_cases",{}).items() if oid in open_issues and not open_issues[oid].get("previous_review")}
    signal.update({oid:hash_value(value) for oid,value in delta.items()})
    receipt=archive(folder,day,{"observed_at":now.isoformat(),"phase":phase,"code_release":release,"workflow_versions":versions,"counts":counts,"decisions":items,
                               "open":open_issues,"source_holds":source_holds,"new_or_changed":delta,"resolved":sorted(issues.keys()-open_issues.keys())})
    atomic(folder/"unresolved.json",{"open":open_issues,"source_holds":source_holds,"new_or_changed":delta,"signal_cases":signal,"resolved":sorted(issues.keys()-open_issues.keys()),"receipt":receipt})
    identity_holds={oid:item["reason"] for oid,item in source_holds.items() if item["reason"].startswith("Identity hold:")}
    prior_identity=load(folder/"identity-initial.json",{})
    recovered=sorted(set(prior_identity.get("holds",{}))-set(identity_holds))
    atomic(folder/"identity-coverage.json",{"as_of":now.isoformat(),"receipt":receipt,"receipt_sha256":sha_file(folder/receipt),
        "original_reviewed":len(initial),"trusted_original_bindings":len(prior_index.get("identities",{})),
        "identity_holds":identity_holds,"with_original_review":sum(oid in initial for oid in identity_holds),
        "with_trusted_binding":sum(oid in prior_index.get("identities",{}) for oid in identity_holds),
        "categories":dict(collections.Counter(identity_holds.values())),"no_longer_on_previous_identity_hold":recovered})
    verified={"receipt":receipt,"sha256":sha_file(folder/receipt),"environment":version}
    if phase=="dry_run" or (phase=="pilot" and not pilot_verified and ready):
        # A new/changed candidate waits through a fresh, sealed preflight before a pilot.
        dry={**verified,"eligible":ready}
    if pilot_verified:
        pilot={**verified,"opportunity":pilot_verified}
    for gate_key,pool in semantic_ready.items():
        semantic_gates.setdefault(gate_key,{})["dry_run"]={**verified,"environment":gate_key,"eligible":pool}
    for gate_key,oid in semantic_verified.items():
        semantic_gates.setdefault(gate_key,{})["pilot"]={**verified,"environment":gate_key,"opportunity":oid}
    atomic(folder/"state.json",{"last_scan":now.isoformat(),"records":records,"counts":counts,"receipt":receipt,
                               "phase":phase,"code_release":release,"dry_run":dry,"pilot":pilot,"advisory_counts":advice_counts,"advisory_proposals":advice,"semantic_gates":semantic_gates,"advisory_queue":advisory_queue})
    for item in items:
        if item.get("confirmed_intent"):
            intents.pop(item["oid"],None)
    atomic(folder/"intent.json",intents)
    return {"status":"completed","phase":phase,"pilot_ready":(bool(ready) and not pilot_attempted and phase in {"dry_run","pilot"}) or (bool(semantic_ready) and not semantic_attempted),"new_or_changed":len(delta),"open":len(open_issues),"source_holds":len(source_holds),"counts":counts,"receipt":receipt}


def main():
    os.umask(0o077)
    if not HOME.is_dir():
        raise Closed("Oracle grading state is not enrolled")
    with (HOME/"run.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        key=Path("/srv/fhb/keys/ghl-ppc")
        health=HOME/"health.json"
        prior=load(health,{})
        now=datetime.now(timezone.utc)
        if not key.exists():
            reason="Waiting for the dedicated HighLevel PPC integration"
            atomic(health,{"state":"access_blocked","reason":reason,"first_seen":prior.get("first_seen",now.isoformat()),"last_seen":now.isoformat()})
            print(reason+". No grading run completed.",flush=True)
            sys.exit(78)
        atomic(health,{"state":"running","started":now.isoformat(),"last_complete":load(HOME/"state.json",{}).get("last_scan")})
        try:
            token=key_from_file(key)
            api=HighLevel(token)
            reader=ppc_reader_for_host()
            reviewers=SemanticReviewer.from_enrollment(),OpenAISemanticReviewer.from_enrollment()
            report=run(api,reader,HOME,now,reviewers)
            if report["pilot_ready"]:
                # The preceding read-only preflight has closed and its receipt is on disk.
                # A fresh pass revalidates it and may write exactly one eligible opportunity.
                report=run(api,reader,HOME,datetime.now(timezone.utc),reviewers)
            snapshot_budget(HOME)
        except Exception as exc:
            reason=str(exc) if isinstance(exc,Closed) else type(exc).__name__
            point=traceback.extract_tb(exc.__traceback__)[-1]
            atomic(health,{"state":"failed","reason":reason,"origin":f"{Path(point.filename).name}:{point.lineno} ({point.name})","first_seen":prior.get("first_seen",now.isoformat()) if prior.get("reason")==reason else now.isoformat(),"last_seen":now.isoformat()})
            print("PPC grading failed. The private health record identifies the cause.",flush=True)
            sys.exit(1)
        atomic(health,{"state":"completed","phase":report["phase"],"last_seen":now.isoformat(),"open":report["open"],"new_or_changed":report["new_or_changed"]})
        print(json.dumps(report))


if __name__=="__main__":
    main()
