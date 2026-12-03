"""Single-use verified import of an exact six-row human-reviewed private package.

Install reviewed-six-native-text-fields.json and the referenced <call-id>-device-asr.json
files owner-only in runtime-state/cloud-jobs/reviewed-field-once/. 'verify' is read-only.
'probe' opens and cancels the visible empty editor. Only 'apply' can submit.
No scheduled importer or general text extraction uses this package.
"""
from datetime import datetime, timezone
import argparse
import copy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
from urllib.parse import urlsplit
from urllib.request import Request, build_opener
from uuid import UUID

PACKAGE_HASH="31a1ac62f0fde3ffe5f9845d8c619f3ac0f182f17825c426f227b3dbec06dc85"
OWNER_HASH={
    "9a956f8dea0cf971f893179d39ab885704e2ca1897bc9a266cf28533003c408b":"9ad8512a68ccd9dbdade65a3bfca142d9a27b50ca5b99c78e5decb9779712c5e",
    "eaff296c4a953e1270e2fd24bf849425e2e1ca759526c97acb9ca13a3850b929":"9fb45c0d7189faee061c11390d6cd0dc2846668d409a5950ddcf55406a6f7902",
}
SUPPLEMENTAL_CALLS={
    ("9a956f8dea0cf971f893179d39ab885704e2ca1897bc9a266cf28533003c408b", "custom_fields.property_condition"):
        "3a59022b44bef87cefecff0ebb55a2bdfad54941590a00e49169d280fa09b453",
    ("9a956f8dea0cf971f893179d39ab885704e2ca1897bc9a266cf28533003c408b", "custom_fields.mortgage"):
        "7a4c7d7440491f328f90b49e28e3f48b93e343fd8d17e5d5fc1bd740f423e682",
}
LABELS={"custom_fields.property_condition":"Property condition","custom_fields.reason_for_selling":"Reason for selling",
        "custom_fields.mortgage":"Mortgage"}
AUDIO_HOST="leo-crm-dev-files.s3.us-east-1.amazonaws.com"


def cloud():
    return Path(os.environ.get("FHB_CLOUD_SYSTEM","/srv/fhb/system"))/"runtime-state/cloud-jobs"


def folder():return cloud()/"reviewed-field-once"


def sha(data):return hashlib.sha256(data).hexdigest()


def canonical(value):
    return sha(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode())


def require(ok,why):
    if not ok:raise ValueError(why)


def private(path,maximum=2500000):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o077,"unsafe private evidence permissions")
        content=f.read(maximum+1);require(len(content)<=maximum,"evidence size limit")
        return content


def load():
    versioned=folder()/("reviewed-six-native-text-fields."+PACKAGE_HASH+".json")
    path=versioned if versioned.exists() else folder()/"reviewed-six-native-text-fields.json"
    raw=private(path)
    require(sha(raw)==PACKAGE_HASH,"reviewed package bytes changed")
    info=json.loads(raw);rows=info["rows"]
    require(info["schema"]==1 and len(rows)==6,"unexpected review schema")
    slots=set();records=set()
    for r in rows:
        fingerprint=r["fingerprint_sha256"]
        require(canonical({k:v for k,v in r.items() if k!="fingerprint_sha256"})==fingerprint,"review row differs")
        require(str(UUID(r["lead_id"]))==r["lead_id"] and r["field"] in LABELS and r["before"] is None,"unexpected review target")
        primary=r["call"];additional=r.get("additional_call")
        allowed_dates={primary["started_at"]}
        if additional:
            expected=SUPPLEMENTAL_CALLS.get((primary["original_sha256"], r["field"]))
            require(expected and additional["original_sha256"]==expected and additional["id"]!=primary["id"] and
                    additional["ranges"],"unknown additional recorded witness")
            allowed_dates.add(additional["started_at"])
        require(primary["original_sha256"] in OWNER_HASH and r["event_at"] in allowed_dates,"unrecognized source")
        require(0<len(r["value"])<=500 and len(r["slack"]["refs"]) and r["call"]["ranges"],"incomplete evidence")
        slots.add((r["lead_id"],r["field"]));records.add(r["lead_id"])
    require(len(slots)==6 and len(records)==2,"review package has duplicate or missing records")
    return rows


def row_for(lid,field,value,fingerprint):
    matches=[r for r in load() if (r["lead_id"],r["field"],r["value"],r["fingerprint_sha256"])==(lid,field,value,fingerprint)]
    require(len(matches)==1,"exact field/value absent from verified package")
    return matches[0]


def link_profile(row,p):
    key=row["field"].split(".",1)[1];lead=p["lead"];cid=row["contact_id"];phone=row["phone"]
    require(p["lead_id"]==lead["id"]==row["lead_id"] and p["contact"]["id"]==lead["contact_id"]==cid and
            p["property_address"]==row["address"] and p.get("phone")==phone and
            any(s.get("e164")==phone and not s.get("bad_at") for s in p.get("phones",[])),"reviewed address, contact or current phone differs")
    require(canonical(p["owners"])==OWNER_HASH.get(row["call"]["original_sha256"]),"reviewed ownership changed")
    cells=[s for s in p.get("additional_details",[]) if s.get("key")==key]
    require(len(cells)==1 and cells[0].get("label")==LABELS[row["field"]] and "value" in cells[0],"native field label changed")
    return cells[0]["value"]


def verify_slack(row):
    from underwriting_slack import for_lead, folder as slack_folder, client, key_from_file, all_messages, KEY
    s=row["slack"];ts=s["thread_ts"]
    require(s["channel"]=="C0B92TL2H2S","unknown reviewed channel")
    archived=json.loads(private(slack_folder()/"index.json",30*1024*1024))
    require(archived["threads"][ts]["sha256"]==s["archive_sha256"],"original Slack archive changed")
    found=[v for v in for_lead(row["lead_id"]) if v["thread_ts"]==ts and v["channel"]==s["channel"]]
    require(len(found)==1,"exact archived Slack discussion unavailable")
    t=found[0]
    require(all(t.get(k)==row[k] for k in ("lead_id","address","contact_id","phone")),"Slack lead linkage differs")
    archived_msgs=t["messages"]
    request=client(key_from_file(KEY));request("auth.test",{})
    msgs=all_messages(request,"conversations.replies",{"channel":s["channel"],"ts":ts})
    display=lambda messages:{m["ts"]:(m.get("user",""),m.get("text","")) for m in messages}
    require(msgs and msgs[0]["ts"]==ts and len(msgs)==len(archived_msgs) and display(archived_msgs)==display(msgs),
            "fresh complete Slack discussion differs from reviewed original")
    require(any(m["ts"]==ts for m in msgs),"Slack root missing")
    for ref in s["refs"]:
        witness=[m for m in msgs if m["ts"]==ref["ts"] and m["user"]==ref["user"]]
        require(len(witness)==1 and sha(witness[0]["text"].encode())==ref["sha256"],"Slack message author or original text differs")


def verify_call(row,fetch,c=None):
    from leo_http import SameOriginOnly
    c=c or row["call"]; lid=row["lead_id"]; source=c["id"]; cid=row["contact_id"]
    require(c["lead_id"]==lid and c["contact_id"]==cid and c["primary_phone"]==row["phone"],"call review identity differs")
    observed=[];args={"lead_id":lid,"since":c["started_at"],"limit":100};seen=set()
    while True:
        page=fetch("leo_calls_list",args.copy());observed.extend(r for r in page["calls"] if r["id"]==source)
        cursor=page["next_cursor"]
        if not cursor:break
        require(cursor not in seen,"repeated call cursor");seen.add(cursor);args["cursor"]=cursor
    require(len(observed)==1,"original Leo call unavailable")
    actual=observed[0]
    for k,v in {"leadId":lid,"contactId":cid,"startedAt":c["started_at"],"direction":c["direction"],
                "fromE164":c["from_e164"],"toE164":c["to_e164"],"hasRecording":True}.items():
        require(actual.get(k)==v,"live original call metadata differs")
    source_phone=actual["fromE164"] if c["direction"]=="inbound" else actual["toE164"]
    require(source_phone==row["phone"],"recording party no longer matches")
    u=urlsplit(actual["recordingUrl"])
    require(u.scheme=="https" and u.netloc==AUDIO_HOST and u.path.startswith("/tenants/"),"unknown original recording location")
    digest=hashlib.sha256();size=0
    with build_opener(SameOriginOnly()).open(Request(actual["recordingUrl"],method="GET"),timeout=60) as res:
        require(res.status==200,"original Leo recording unavailable")
        while True:
            part=res.read(262144)
            if not part:break
            size+=len(part);require(size<=c["source_bytes"],"recording size differs");digest.update(part)
    require(size==c["source_bytes"] and digest.hexdigest()==c["original_sha256"],"live Leo recording bytes differ")
    original=private(folder()/(str(UUID(source))+"-device-asr.json"))
    require(sha(original)==c["derived_transcript_sha256"],"reviewed transcription differs")
    segments=json.loads(original)
    for start,end in c["ranges"]:
        require(0<=start<end<=actual["durationSec"] and any(x["text"].strip() and x["start"]<end and x["end"]>start for x in segments),
                "reviewed original audio interval unavailable")


def prove(row,profile,fetch):
    link_profile(row,profile)
    verify_slack(row);verify_call(row,fetch)
    if row.get("additional_call"):
        verify_call(row,fetch,row["additional_call"])


def unchanged(before,after,field):
    key=field.split(".",1)[1]
    def guard(p):
        l=copy.deepcopy(p["lead"]);l.pop("updated_at",None)
        values=l.get("custom_fields") or {};values.pop(key,None);l["custom_fields"]=values
        return l,{k:p.get(k) for k in ("owners","stage","board","phones","marketing","money","tags","contact","related_contacts")}
    return guard(before)==guard(after)


def atomic(path,data):
    fd,tmp=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,"w") as f:
            json.dump(data,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
        directory=os.open(path.parent,os.O_RDONLY)
        try:os.fsync(directory)
        finally:os.close(directory)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


def process(row,mode,fetch):
    import field_browser
    from verified_field_writer import activity
    fp=row["fingerprint_sha256"];lid=row["lead_id"];field=row["field"];value=row["value"]
    journal=folder()/(fp+".receipt.json")
    read=lambda:fetch("leo_lead_get",{"id":lid})
    before=read();prove(row,before,fetch)
    req=field_browser.target(lid,field,value,before,review_fp=fp)
    state=field_browser.native_state(req,before)
    entry=json.loads(private(journal)) if journal.exists() else {}
    if mode=="verify":
        return {"state":state,"sources":"verified","submitted":False}
    if mode=="probe":
        if state!="blank":return {"state":state,"submitted":False}
        return field_browser.run(lid,field,value,before,"probe",review_fp=fp,fetch=fetch)
    if entry.get("status")=="Verified":
        return {"state":"already_verified" if state=="matches" else "protected after prior verification","submitted":False}
    if entry.get("status") in ("Submitted","Unverified"):
        after=read()
        valid=(field_browser.native_state(req,after)=="matches" and unchanged(entry["before"],after,field)
               and activity(fetch,lid,entry["cut"])==entry["baseline"])
        entry.update(status="Verified" if valid else "Unverified",after=after,verified_at=datetime.now(timezone.utc).isoformat());atomic(journal,entry)
        return {"state":entry["status"],"submitted":False}
    if state!="blank":return {"state":state,"submitted":False}
    cut=datetime.now(timezone.utc).isoformat()
    effects=activity(fetch,lid,cut)
    # Before and the exact intended text are durable before any possible form entry.
    entry={"status":"Submitted","fingerprint":fp,"before":before,"baseline":effects,"cut":cut,"field":field,"value":value}
    atomic(journal,entry)
    outcome=field_browser.run(lid,field,value,before,"write",review_fp=fp,fetch=fetch)
    if not outcome["submitted"]:
        entry.update(status="No submission",result=outcome);atomic(journal,entry)
        return outcome
    after=read();later=activity(fetch,lid,cut)
    valid=field_browser.native_state(req,after)=="matches" and unchanged(before,after,field) and effects==later
    entry.update(status="Verified" if valid else "Unverified",after=after,after_activity=later,result=outcome,verified_at=datetime.now(timezone.utc).isoformat())
    atomic(journal,entry)
    return {"state":entry["status"],"submitted":True}


def main():
    parser=argparse.ArgumentParser();parser.add_argument("mode",choices=("verify","probe","apply"));parser.add_argument("--fingerprint")
    parser.add_argument("--lead-id")
    args=parser.parse_args();rows=load()
    if args.lead_id:
        rows=[r for r in rows if r["lead_id"]==args.lead_id];require(len(rows)==3,"unknown reviewed lead")
    if args.fingerprint:
        rows=[r for r in rows if r["fingerprint_sha256"]==args.fingerprint];require(len(rows)==1,"unknown reviewed row")
    from field_browser import reader
    fetch=reader();results=[]
    stop_records=set()
    for entry in rows:
        if entry["lead_id"] in stop_records:
            results.append({"fingerprint":entry["fingerprint_sha256"],"state":"held for earlier readback","submitted":False});continue
        # Use the same per-host lock as other enrolled native writes; browser separately takes tc-submit.lock.
        with (cloud()/"operations-dm.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            try:
                out=process(entry,args.mode,fetch)
            except (ValueError,RuntimeError,OSError,KeyError,TypeError) as error:
                journal=folder()/(entry["fingerprint_sha256"]+".receipt.json")
                attempted=json.loads(private(journal)).get("status") in ("Submitted","Unverified") if journal.exists() else False
                # The uncertainty belongs to this record alone. Never resubmit a possible save.
                out={"state":"Unverified" if attempted else "held","reason":str(error)[:200] if isinstance(error,ValueError) else type(error).__name__,
                     "submitted":attempted}
        results.append({"fingerprint":entry["fingerprint_sha256"],**out})
        if out["state"]=="Unverified":stop_records.add(entry["lead_id"])
    print(json.dumps(results))

if __name__=="__main__":main()
