"""Rebuild the original reviewed cross-system identity and exception index on Oracle."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
from daily_evidence import atomic
from ppc_decisions import classify,norm,street,time_at
from field_evidence import attributed
from ppc_outcomes import dialogue,turns

FOLDER=Path("/srv/fhb/system/runtime-state/cloud-jobs/ppc-grading")
ORIGINAL=Path("/srv/fhb/ppc-grading-handoff/ppc-grading-handoff-20261207T231621Z")
def digest(data):
    return hashlib.sha256(data).hexdigest()

def derive():
    receipt=json.loads((FOLDER/"initial-receipt.json").read_bytes())
    payload=subprocess.check_output(["/usr/local/bin/age","-d","-i","/srv/fhb/keys/host-recovery",ORIGINAL/"ppc-grading-checkpoint.tar.gz.cloud.age"])
    if digest(payload)!=receipt["archive_sha256"]:
        raise ValueError("Archived material differs from the verified December 7 handoff")
    with tarfile.open(fileobj=io.BytesIO(payload)) as t:
        def load(name):return json.load(t.extractfile(name))
        info=load("private/current-source-evidence.json")
        exception=load("private/exceptions-recheck/current-source-evidence.json")
        decisions=load("outputs/ppc-exceptions-recheck-2026-12-07/lead-review.json")
        inv=load("outputs/ppc-grading-refresh-2026-12-07/current-inventory.json")
        baseline=json.loads((FOLDER/"baseline.json").read_bytes())
        old={r["Opportunity ID"]:r for r in inv}
        result={}
        for oid,row in baseline.items():
            lid=row["lead"]
            profile=exception["source"].get(lid,{}).get("detail") or info["details"].get(lid,{})
            seller=profile.get("contact") or {}; c0=old[oid]; phone=c0.get("phone") or ""
            if isinstance(phone,str):
                phone="".join(c for c in phone if c.isdigit())[-10:]
            else:phone=""
            phone_ok=phone and any(str(p.get("e164",""))[-10:]==phone and not p.get("bad_at") for p in profile.get("phones",[]))
            if not (lid and seller.get("id") and profile.get("lead",{}).get("id")==lid and phone_ok):
                continue
            result[oid]={"ghl_contact":c0["Contact ID"],"leo_lead":lid,"leo_contact":seller["id"],"source_phone_sha":digest(phone.encode())}
            # The native call must have created the original lead, with that seller's
            # phone and native IDs, before its original PPC opportunity was recorded.
            if norm(c0.get("source"))=="ppc call" and row.get("inquiry")==c0.get("Created on") and profile["lead"].get("created_at"):
                archive_calls={c["id"]:c for block in (info.get("deepCalls",{}).get(lid,{}),exception["source"].get(lid,{}).get("calls",{}))
                               for c in block.get("calls",[])}
                matching=[]
                for c in archive_calls.values():
                    if c.get("direction")!="inbound" or not c.get("startedAt") or not attributed(profile,lid,c,c.get("fromE164")):
                        continue
                    if str(c.get("fromE164",""))[-10:]!=phone:continue
                    started=time_at(c["startedAt"])
                    if (abs((started-time_at(profile["lead"]["created_at"])).total_seconds())<=1 and
                            0<=(time_at(row["inquiry"])-started).total_seconds()<=90):
                        matching.append({"id":c["id"],"at":c["startedAt"],"native_created":profile["lead"]["created_at"],"opportunity_created":c0["Created on"]})
                if len(matching)==1:result[oid]["original_inbound_call"]=matching[0]
        for item in decisions:
            # A documented historic email disagreement may carry forward only for the
            # exact same IDs, phone, property and unchanged pair of original emails.
            oid=item["ghlId"];lid=item["leoId"];reason=item["reason"].lower()
            if oid not in result or item["result"]!="moved_verified" or "match exact phone" not in reason or "despite differing emails" not in reason:continue
            profile=exception["source"][lid]["detail"]
            gh_email=norm(old[oid].get("email"));leo_email=norm(profile.get("email") or profile["contact"].get("email"))
            subject=street(profile.get("property_street") or profile["lead"].get("property_line1"))
            if gh_email and leo_email and gh_email!=leo_email and subject:
                result[oid]["reviewed_email_variance"]={"ghl_email":digest(gh_email.encode()),"leo_email":digest(leo_email.encode()),"native_street":digest(subject.encode())}
        cases={x["ghlId"]:{"reason":x["reason"],"leo_id":x["leoId"]} for x in decisions if x["result"]=="reviewed_retained"}
        source_transcripts={}
        def observe(value):
            if isinstance(value,list):
                for child in value:observe(child)
            elif isinstance(value,dict):
                if value.get("id") and value.get("transcript"):
                    source_transcripts[value["id"]]=value["transcript"]
                for child in value.values():
                    if isinstance(child,(list,dict)):observe(child)
        observe(info);observe(exception)
        speaker_coverage={"source_calls_with_existing_transcript":len(source_transcripts),"rep_seller_labels":0,
            "rep_only":0,"numbered_roles_corroborated":0,"ambiguous_or_unsupported":0}
        for text in source_transcripts.values():
            labels={k for k,v in dialogue(text)}
            if labels=={"rep","seller"}:key="rep_seller_labels"
            elif labels=={"rep"}:key="rep_only"
            elif turns(text):key="numbered_roles_corroborated"
            else:key="ambiguous_or_unsupported"
            speaker_coverage[key]+=1
        acceptance={}
        for item in decisions:
            if item["result"]!="moved_verified":continue
            raw=exception["source"][item["leoId"]]
            stream={k:raw[k][k] for k in ("messages","calls","notes")}
            proposed,reason,refs=classify(raw["detail"],stream,None,item["from"],implicit_subject=True)
            if proposed and proposed!=item["to"]:
                raise ValueError("Parser contradicts a verified original primary-evidence decision")
            acceptance[item["ghlId"]]={"leo_id":item["leoId"],"verified_stage":item["to"],"rule_reproduced":proposed==item["to"],
                "basis":reason if proposed else "Preserved original verified decision; independent evidence insufficient for a new correction",
                "source_refs":refs}
    if len(cases)!=23 or len(baseline)!=284 or len(acceptance)!=7:
        raise ValueError("Unexpected reviewed source cohort")
    return {"schema":1,"archive":receipt["archive_sha256"],"identities":result,"prior_unresolved":cases,"archived_acceptance":acceptance,"transcript_coverage":speaker_coverage}

if __name__=="__main__":
    index=derive()
    atomic(FOLDER/"ppc-prior.json",index)
    print("Verified historical contact bindings:",len(index["identities"]),"previously unresolved:",len(index["prior_unresolved"]))
