"""Draft internal case handoffs locally from current Leo evidence and preserve their review status."""
import argparse
from datetime import datetime, timezone
import hashlib
import os
import re
import uuid

from deal_evidence import evidenced_tim_choice,record_index,tim_assignment
from flows import FLOWS
from paths import atomic,EXCHANGE,STATE,vault
from run import lock,n8n,read_json,save_json,start_model
from signed_desk import reviewed,WORK


TEXT_FIELDS={
    # Messages filed on a second property require a human to attribute them.
    "texts":("body","transcript"),"calls":("transcript","note","aiSummary","outcome"),
    "notes":("body",),"showings":("note","notes","status"),"appointments":("notes","outcome","title","status"),
    "task_history":("description","title"),"open_tasks":("description","title"),"files":("name",),
    "retrades":("reason","note","notes","outcome","status"),"deal":("stage",),
}

SENSITIVE_SOURCE=re.compile(r"\b(?:ssn|social security|last (?:four|4)|date of birth|dob|passport|routing number|account number|credit card|debit card|driver.s license number|password|passcode|verification code|one.time (?:pin|code)|log[ -]?in|sign[ -]?in|user ?name|tax id|private key)\b|\b\d{3}-\d{2}-\d{4}\b",re.I)


def safe_text(text):
    text=re.sub(r"https?://\S+|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}","[omitted]",str(text),flags=re.I)
    text=re.sub(r"(?i)\b((?:lockbox|gate|door|alarm|access|entry)\s*(?:code|pin)?\s*(?:is|:|#|=)?\s*)[A-Z0-9-]*\d[A-Z0-9-]{2,}\b",r"\1[omitted]",text)
    text=re.sub(r"(?<!\d)(?:\+?1[ -]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}(?!\d)","[omitted]",text)
    return " ".join(text.split())


def make_packet(key,facts,previous,delta,reason,batch):
    changed={(r["type"],r["id"]) for r in (delta or []) if r["change"]!="no longer returned"}
    cited={(r.get("type"),r.get("id")) for r in previous.get("references",[])}
    index=record_index(facts,key)
    candidates=[]
    for kind,fields in TEXT_FIELDS.items():
        payload=facts.get(kind) or []
        for row in (payload if isinstance(payload,list) else [payload]):
            rid=row.get("id") or key
            if (kind,rid) not in changed and not row.get("id") and kind!="deal":continue
            selected=next((f for f in fields if isinstance(row.get(f),str) and row[f].strip()),None)
            if not selected:continue
            if kind=="open_tasks" and row.get("title","").strip().casefold()=="follow up with seller/agent":continue
            raw=row[selected]
            if SENSITIVE_SOURCE.search(raw):continue
            stamp=index[kind][rid]["at"] or ""
            rank=3 if (kind,rid) in changed else 2 if (kind,rid) in cited else 1
            evidence=safe_text(raw)
            if len(evidence)<10:continue
            if len(evidence)>840:
                evidence=evidence[:490]+" […] "+evidence[-330:]
            candidates.append((rank,stamp,kind,rid,selected,evidence,str(row.get("direction") or "unspecified")))
    candidates.sort(reverse=True)
    sources=[]
    for rank,stamp,kind,rid,field,excerpt,direction in candidates:
        if len(sources)>=6:break
        sources.append({"label":"S"+str(len(sources)+1),"id":rid,"kind":kind+"."+field,"when":stamp,"text":excerpt,
                        "direction":direction})
    previous = dict(previous)
    if tim_assignment(previous) and not evidenced_tim_choice(previous, previous.get("references", [])):
        previous.update(owner="Unverified",route="Evidence review")
    previous["additional"] = [a for a in previous.get("additional", []) if not tim_assignment(a)
                              or evidenced_tim_choice(a, previous.get("references", []))]
    return {"batch":batch,"id":key,"address":facts["deal"].get("address") or "Previously reviewed file","sources":sources,
            "reason":reason,"immediate":previous.get("priority")=="immediate","earlier":{
                "action":safe_text(previous.get("action","None recorded")),"owner":previous.get("owner","Unknown"),
                "reviewed_at":previous.get("reviewed_at"),"route":previous.get("route","Evidence review"),
                "checkpoint":safe_text(previous.get("checkpoint","")),"proof":safe_text(previous.get("proof","")),
                "additional":[{"owner":x["owner"],"action":safe_text(x["action"])} for x in previous.get("additional",[])]}}


def render_case(packet):
    infile=EXCHANGE/"input/signed-draft.json"
    outfile=EXCHANGE/"out/signed-draft.md"
    save_json(infile,packet)
    try:
        n8n("execute","--id="+FLOWS["signed-draft"][1])
        text=outfile.read_text()
        head="<!-- fhb-generated "+packet["batch"]+" -->\n"
        if not text.startswith(head):raise ValueError("The draft came from a different run")
        return text[len(head):].rstrip()
    finally:
        infile.unlink(missing_ok=True)
        outfile.unlink(missing_ok=True)


def run_demo():
    batch=uuid.uuid4().hex
    facts={"deal":{"address":"Fictional training property","stage":"Under contract"},
           "texts":[{"id":"example-record","body":"Please wait for my written approval before scheduling the photographer.","createdAt":"2026-11-28T13:00:00Z"}]}
    packet=make_packet("example-training",facts,{},[{"type":"texts","id":"example-record","change":"added"}],
                       "Synthetic rehearsal of a new access instruction.",batch)
    output=render_case(packet)
    if "### Fictional training property" not in output:raise ValueError("The sample was not rendered")
    return output.replace("[Open the Leo file](https://leo.sm3marketing.com/leads/example-training)","Fictional training record.")


def publish():
    check=read_json(WORK/"last-check.json")
    pending=read_json(WORK/"review-input.json")
    if pending["captured_at"]!=check["captured_at"]:
        raise ValueError("Start with a fresh signed-deal check")
    history=reviewed()
    batch=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"-"+uuid.uuid4().hex[:6]
    lines=["<!-- fhb-generated "+batch+" -->","# Signed deal evidence drafts","",
           "Leo capture "+check["captured_at"]+". Each proposal needs review against its source before it can change an owner’s decision queue.",""]
    cases=check["needs_review"]
    model=None
    ready=False
    try:
        for item in cases:
            key=item["lead_id"]
            facts=pending["cases"].get(key)
            if not facts:
                lines.extend(["### "+item["address"],"","The current Leo source read is incomplete.",""])
                continue
            reason="An operational recheck came due." if item.get("checkpoint_due") else "The deal has new or changed evidence."
            packet=make_packet(key,facts,history.get(key,{}),pending.get("changes",{}).get(key),reason,batch+"-"+key)
            if not packet["sources"]:
                lines.extend(["### "+item["address"],"","No dated usable source excerpt was available. Inspect the Leo file.",""])
                continue
            try:
                if not ready:
                    model=start_model()
                    ready=True
                lines.extend([render_case(packet),""])
            except (OSError,RuntimeError,ValueError):
                lines.extend(["### "+item["address"],"","The local draft could not be verified. Open the current Leo evidence.",""])
    finally:
        if model is not None:model.terminate();model.wait(timeout=15)
    if not cases:lines+=["All "+str(check["verified"])+" monitored files had a current reviewed action.",""]
    lines+=["[[Signed deal handoff report]]"]
    destination=vault()/"FHB Operations/Reports/Signed deal evidence drafts.md"
    manifest=WORK/"draft-report-state.json"
    if destination.exists():
        old=destination.read_bytes()
        if not old.startswith(b"<!-- fhb-generated "):
            raise ValueError("The destination contains an independently written note")
        if not manifest.is_file() or read_json(manifest).get("sha256")!=hashlib.sha256(old).hexdigest():
            atomic(STATE/"recovered-report-edits"/(batch+"-signed-draft.md"),old.decode())
    note="\n".join(lines)+"\n"
    atomic(destination,note)
    save_json(manifest,{"sha256":hashlib.sha256(note.encode()).hexdigest(),"batch":batch,"source":check["captured_at"]})
    return destination


if __name__=="__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo",action="store_true")
    args=parser.parse_args()
    with lock():
        if args.demo:
            process=start_model()
            try:print(run_demo())
            finally:
                if process is not None:process.terminate();process.wait(timeout=15)
        else:
            print(publish())
