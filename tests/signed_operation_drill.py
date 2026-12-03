"""Exercise a fictional signed handoff through the normal operator and n8n entry points."""
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4


def seed(cfg):
    state=cfg["runtime"]/"operations"
    census=state/"sources/leo.json"
    if census.exists() or cfg["foundation"].parent.parent!=cfg["vault"].parent:
        raise ValueError("The practice exercise needs a fresh, disposable operations installation.")
    def save(path,body):
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(body))
    def digest(value):
        return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
    key,source=str(uuid4()),str(uuid4())
    now=datetime.now(timezone.utc).isoformat()
    deal={"id":key,"address":"Practice property","stage":"Signed","parked":False,"dispo":"Demo operations","tc":"Demo coordinator","target":None,"exit":"Assignment","contract_date":None}
    task={"id":str(uuid4()),"lead_id":key,"owners":["Demo coordinator"],"title":"Follow up with seller/agent","source":"practice","due_at":now}
    consent=str(uuid4())
    quote="I will take ownership of the revised economics decision."
    facts={"deal":{"address":deal["address"],"stage":deal["stage"]},"texts":[{"id":source,"createdAt":now,"body":"The sample lender requested a corrected rider before releasing funds."}], "notes":[{"id":consent,"createdAt":now,"body":quote,"tim_statements":[quote]}]}
    feeds={k:{"count":len(v) if isinstance(v,list) else 1,"sha256":digest(v)} for k,v in facts.items()}
    check={"schema":1,"complete":True,"feeds":feeds,"fingerprint":digest(feeds)}
    save(census,{"schema":1,"complete":True,"captured_at":now,"started_at":now,"tasks":[task],"deals":[deal],"deal_evidence":{key:check}})
    save(state/"signed-desk/review-input.json",{"captured_at":now,"cases":{key:facts},"changes":{key:[]}})
    save(state/"signed-desk/last-check.json",{"captured_at":now,"checked":1,"verified":0,"needs_review":[{"lead_id":key,"source_complete":True}]})
    return {"lead_id":key,"fingerprint":check["fingerprint"],"references":[{"type":"texts","id":source,"at":now},{"type":"notes","id":consent,"at":now}],"route":"Cris intervention",
            "waiting_on":"Practice lender","action":"Collect the corrected rider and present it to the lender.",
            "checkpoint":"Before the demonstration closing.","proof":"Lender acceptance of the corrected rider.","basis":"The lender requested the rider.",
            "escalation":"Cris retains the disposition. Tim elected to take the documented terms decision.","additional":[{"owner":"Tim Mudryak","route":"Tim decision","tim_opt_in":{"type":"notes","id":consent,"at":now,"quote":quote},"action":"Decide whether to accept changed economics.","checkpoint":"After reviewing the written change.","proof":"Recorded decision."}]}


def exercise(cfg,env):
    row=seed(cfg)
    script=cfg["studio"]/"engine/signed_operator.py"
    def request(data):
        proc=subprocess.run([sys.executable,"-B",str(script)],env=env,input=json.dumps(data),capture_output=True,text=True,check=True,timeout=220)
        result=json.loads(proc.stdout)
        if not result.get("ok"):raise ValueError(result.get("error"))
        return result["data"]
    if len(request({"mode":"read"})["cases"])!=1:raise ValueError("The demonstration handoff did not enter review")
    detail=request({"mode":"read","lead_id":row["lead_id"]})
    if not any("corrected rider" in (s["excerpt"] or "") for s in detail["sources"]):raise ValueError("Missing source excerpt")
    msg={"mode":"save","request_id":str(uuid4()),"operator":{"id":"demo-user","name":"Practice Reviewer"},"decision":row}
    receipt=request(msg)
    if receipt["verified"]!=1 or request(msg)["run"]!=receipt["run"]:raise ValueError("Decision confirmation or retry failed")
    folder=cfg["vault"]/"FHB Operations/Reports"
    handoff=json.loads((folder/"Signed deal owner decisions.json").read_text())
    file=handoff["files"][0]
    if handoff["batch"]!=receipt["run"] or file["reviewer"]!="Practice Reviewer" or [a["owner"] for a in file["actions"]]!=["Cris Santos","Tim Mudryak"]:
        raise ValueError("The native n8n output did not preserve both owner decisions and the signed-in reviewer")
    if request({"mode":"read"})["cases"]:raise ValueError("The confirmed case remained in the review queue")
    print("Fictional signed handoff verified through native n8n, including two owners, proof, provenance and a repeat submission.")
