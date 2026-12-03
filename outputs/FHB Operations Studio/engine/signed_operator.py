"""Show a pending signed handoff or record the signed-in reviewer's decision."""
from contextlib import redirect_stdout
from datetime import datetime,timezone
import io
import json
import os
import sys
from uuid import UUID

from case_drafting import SENSITIVE_SOURCE,make_packet,publish,safe_text
from run import lock,read_json,save_json
from signed_desk import DATES,FIELDS,STATE,WORK,apply_decisions,reviewed,triage

DATE_ORDER=("editedAt","updatedAt","createdAt","startedAt","created_at","completed_at","showing_at",
            "attemptedOn","start_at","starts_at","startAt","scheduled_at","due_at","archived_at","stage_entered_at")
ROLE_OWNERS={"Tim decision":"Tim Mudryak","Cris intervention":"Cris Santos"}


def choices(key,facts,previous,delta):
    changed={(row["type"],row["id"]) for row in delta or []}
    selected={(r["type"],r["id"]) for r in previous.get("references",[])}
    packet=make_packet(key,facts,previous,delta or [],"Operator review","preview")
    excerpts={(s["kind"].split(".")[0],s["id"]):s["text"] for s in packet["sources"]}
    items=[]
    for feed,rows in facts.items():
        for row in rows if isinstance(rows,list) else [rows]:
            rid=row.get("id") or (key if feed=="deal" else None)
            if not rid:continue
            at=next((row[k] for k in DATE_ORDER if k in DATES and isinstance(row.get(k),str) and row[k]),"Undated in source")
            linked={}
            if feed=="linked_correspondence":
                linked["sourceLeadId"]=row["leadId"]
                body=row.get("body") or row.get("transcript") or ""
                if body and not SENSITIVE_SOURCE.search(body):
                    excerpts[feed,rid]=safe_text(body)[:840]
            items.append({**linked,"type":feed,"id":rid,"at":at,"changed":(feed,rid) in changed,
                          "cited":(feed,rid) in selected,"tim_statements":[s for s in row.get("tim_statements", []) if not SENSITIVE_SOURCE.search(s)],"excerpt":excerpts.get((feed,rid))})
    items.sort(key=lambda r:(r["type"],r["id"]))
    items.sort(key=lambda r:(r["changed"],r["cited"],bool(r["excerpt"]),r["at"] if r["at"]!="Undated in source" else ""),reverse=True)
    return items


def queue(key=None):
    census=read_json(STATE/"sources/leo.json")
    pending=read_json(WORK/"review-input.json")
    if census["captured_at"]!=pending["captured_at"]:raise ValueError("A capture is publishing. Refresh the queue.")
    history=reviewed()
    rows=[r for r in triage(census,history) if not r["verified"]]
    if not key:
        return {"captured":census["captured_at"],"cases":[{k:r[k] for k in ("lead_id","address","source_complete","checkpoint_due","changed")} for r in rows]}
    item=next((r for r in rows if r["lead_id"]==key),None)
    if not item:raise ValueError("This case is no longer awaiting review.")
    facts=pending["cases"].get(key)
    if not facts or not item["source_complete"]:raise ValueError("Wait for a complete Leo capture before recording a decision.")
    before=history.get(key,{})
    previous={k:before[k] for k in (*FIELDS,"tim_opt_in","tim_visibility","route","priority","review_after","additional","reviewed_at","monitoring","references") if k in before}
    return {"lead_id":key,"address":item["address"],"captured":census["captured_at"],
            "fingerprint":census["deal_evidence"][key]["fingerprint"],"generic":item["generic"],
            "previous":previous,"sources":choices(key,facts,before,pending.get("changes",{}).get(key))}


def save(message):
    submitted=message["decision"]
    keys=(*FIELDS,"tim_opt_in","tim_visibility","lead_id","route","fingerprint","priority","review_after","references","additional","monitoring","release_reason")
    row={k:submitted[k] for k in keys if k in submitted}
    row["lead_id"]=str(UUID(row["lead_id"]))
    if row["route"] in ROLE_OWNERS:row["owner"]=ROLE_OWNERS[row["route"]]
    if not isinstance(row.get("additional",[]),list):raise ValueError("Invalid additional owner decision.")
    for a in row.get("additional",[]):
        if a["route"] in ROLE_OWNERS:a["owner"]=ROLE_OWNERS[a["route"]]
    if not isinstance(row.get("references"),list) or not row["references"]:raise ValueError("Select at least one source record.")
    operator=message["operator"]
    if not isinstance(operator,dict) or not all(isinstance(operator.get(k),str) and 0<len(operator[k])<=180 for k in ("id","name")):
        raise ValueError("The signed-in reviewer's identity is required.")
    result=apply_decisions({"decisions":[row]},operator={"id":operator["id"],"name":operator["name"]},request_id=str(UUID(message["request_id"])))
    from signed_schedule import due_time,report
    latest=read_json(WORK/"last-check.json")
    now=datetime.now(timezone.utc)
    next_check,reason=due_time(now,latest,reviewed())
    save_json(WORK/"schedule-health.json",report(now,latest,"Checked",next_check,reason))
    issue=None
    try:publish()
    except (RuntimeError,OSError,ValueError):issue="The verified decision is saved. The separate evidence draft needs a refresh."
    return {"run":result["run"],"verified":result["verified"],"monitored":result["checked"],"draftIssue":issue}


def main():
    os.umask(0o077)
    try:
        message=json.load(sys.stdin)
        with lock(),redirect_stdout(io.StringIO()):
            if message["mode"]=="read":value=queue(str(UUID(message["lead_id"])) if message.get("lead_id") else None)
            elif message["mode"]=="save":value=save(message)
            else:raise ValueError("Unknown review action.")
        response={"ok":True,"data":value}
    except (ValueError,KeyError,TypeError,AttributeError,RuntimeError,OSError) as err:
        if isinstance(err,ValueError):reason=str(err)[:240]
        elif isinstance(err,RuntimeError) and "Another FHB refresh" in str(err):reason="A Leo refresh is running. Retry after it finishes."
        elif isinstance(err,(KeyError,TypeError,AttributeError)):reason="The review is incomplete or its source changed. Refresh the case."
        else:reason="The review could not finish publishing. Retry the same submission."
        response={"ok":False,"error":reason}
    print(json.dumps(response,ensure_ascii=False))


if __name__=="__main__":main()
