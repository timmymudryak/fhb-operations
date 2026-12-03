"""Read dated evidence for active deals whose only open tasks are generic reminders."""
import hashlib
import json
import re
from datetime import datetime, timezone

# The starting date matches the beginning of the signed-file review. A fixed boundary
# makes the comparison reproducible when an older item crosses a rolling time window.
SINCE = "2026-11-27T00:00:00Z"
FEEDS = {
    "notes": ("leo_notes_list", {"updated_since": SINCE}, "notes", ("id","body","kind","tag","pinned","createdAt","editedAt")),
    "texts": ("leo_messages_list", {"since": SINCE, "include_logged":"true"}, "messages", ("id","contactId","direction","body","isOptOut","status","transcript","createdAt")),
    "calls": ("leo_calls_list", {"since": SINCE,"include":"transcript"}, "calls", ("id","direction","startedAt","durationSec","outcome","note","aiSummary","transcript","contactName")),
    "files": ("leo_lead_files_list", {}, "files", ("id","name","size_bytes","folder_id","created_at")),
    "appointments": ("leo_appointments_list", {"from": SINCE}, "appointments", ("id","title","start_at","end_at","scheduled_at","starts_at","ends_at","status","outcome","notes","appointment_at","startAt","endAt","userId","ownerName","kind","location")),
    "showings": ("leo_lead_showings_list", {}, "showings", ("id","showing_at","platform","status","proposed_by_us","replaces_id","answered_at","note","notes")),
    "retrades": ("leo_retrades_list", {}, "retrades", ("id","status","outcome","amount","amount_requested","amount_agreed","reason","note","notes","attemptedOn","originalPrice","proposedPrice","acceptedFromPrice","createdAt","updatedAt")),
    "task_history": ("leo_tasks_list", {"status":"any"}, "tasks", ("id","title","owners","due_at","completed_at","status","description")),
}
READS = {spec[0] for spec in FEEDS.values()} | {"leo_lead_get"}


TIM_LEO_ID = "8062b115-86c3-4147-805f-16f71c2ff710"
TIM_NAMES = {"tim", "tim mudryak", "timmy", "timmy mudryak", "timothy mudryak"}
ACCEPTS = re.compile(r"^I(?: will|['’]ll| am going to) (?:personally )?(?:take (?:over|ownership|responsibility|the lead)|handle|own|decide|step in)\b", re.I)
CONDITIONAL = re.compile(r"\b(?:if|unless|might|maybe|possibly|could|perhaps|only when|not|never)\b|[?]", re.I)


def tim_statements(feed, row):
    if feed == "texts":
        author = (row.get("sentBy") or {}).get("id")
        if row.get("direction") != "outbound" or row.get("purpose") != "manual" or row.get("logged") or row.get("isReaction"):
            return []
    elif feed == "notes":
        author = (row.get("author") or {}).get("userId")
        if row.get("kind") != "text":
            return []
    else:
        return []
    if author != TIM_LEO_ID:
        return []
    # Only Tim's own direct statement at the start of the original. A quoted
    # suggestion, a conditional offer or an automatic text is insufficient.
    body = (row.get("body") or "").strip()
    first = re.split(r"(?<=[.!?])(?:\s+|$)|[\r\n]", body, maxsplit=1)[0]
    return [first] if 12 <= len(first) <= 500 and ACCEPTS.search(first) and not CONDITIONAL.search(body) else []


def captured_record(feed, row, fields):
    saved = {k: row[k] for k in fields if k in row}
    statements = tim_statements(feed, row)
    if statements:
        saved["tim_statements"] = statements
    return saved


def tim_assignment(action):
    return action.get("route") == "Tim decision" or (action.get("owner") or "").strip().casefold() in TIM_NAMES


def evidenced_tim_choice(action, references):
    opt = action.get("tim_opt_in") or {}
    if not isinstance(opt, dict) or not isinstance(opt.get("quote"), str) or not opt["quote"].strip():
        return False
    return (action.get("route") == "Tim decision" and (action.get("owner") or "").strip().casefold() in TIM_NAMES
            and opt.get("at") != "Undated in source" and opt.get("type") in ("notes", "texts")
            and any(all(ref.get(k) == opt.get(k) and opt.get(k) for k in ("type","id","at")) for ref in references))


def ownership_current(row):
    return all(not tim_assignment(a) or evidenced_tim_choice(a, row.get("references", []))
               for a in [row, *(row.get("additional") or [])])


def review_instant(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("A saved review or checkpoint is missing its time zone")
    return stamp.astimezone(timezone.utc)


def decision_timeline(rows, checkpoints):
    pending=[]
    for row in rows:
        pending.append((review_instant(row["reviewed_at"]),0,row))
    for mark in checkpoints:
        pending.append((review_instant(mark["set_at"]),1,mark))
    history, last = {}, {}
    for at, kind, item in sorted(pending,key=lambda e:e[:2]):
        key=item["lead_id"]
        previous=last.get(key)
        if kind:
            if not previous or any(item[k]!=previous[k] for k in ("fingerprint","reviewed_at")):
                continue
            event={"kind":"Recheck scheduled","at":item["set_at"],"recheck":item.get("review_after"),
                   "priority":item.get("priority"),"reviewer":(item.get("reviewed_by") or {}).get("name")}
            events=history[key]["events"]
            if events[-1]!=event:events.append(event)
            continue
        if previous and review_instant(previous["reviewed_at"])==at:
            continue
        last[key]=item
        actions=[{k:a.get(k) for k in ("owner","route","action","checkpoint","proof")}
                 for a in (item,*(item.get("additional") or []))]
        prior_actions=history[key]["lastActions"] if previous else []
        changed=[]
        if previous:
            for field,label in (("owner","Accountable person"),("route","Owner involvement"),("action","Next action"),
                                ("checkpoint","Timing"),("proof","Completion criteria")):
                if [a[field] for a in prior_actions]!=[a[field] for a in actions]:changed.append(label)
            for field,label in (("waiting_on","Waiting on"),("escalation","Escalation condition"),("priority","Priority"),
                                ("basis","Basis"),("fingerprint","Leo evidence")):
                if previous.get(field)!=item.get(field):changed.append(label)
        label="First recorded handoff" if not previous else "Handoff reviewed"
        if item.get("monitoring")=="released":label="Monitoring released"
        elif previous and previous.get("monitoring")=="released":label="Monitoring resumed"
        ledger=history.setdefault(key,{"id":key,"address":item.get("address"),"events":[]})
        if item.get("address"):ledger["address"]=item["address"]
        ledger["lastActions"]=actions
        ledger["events"].append({"at":item["reviewed_at"],"kind":label,"changes":changed,"actions":actions,
            "reviewer":(item.get("reviewed_by") or {}).get("name"),"basis":item.get("basis"),
            "waiting":item.get("waiting_on"),"reason":item.get("release_reason"),"recheck":item.get("review_after"),
            "references":[{k:r.get(k) for k in ("type","id","at")} for r in item.get("references",[])]})
    for ledger in history.values():del ledger["lastActions"]
    return history


def read_decisions(directory, history=None):
    records, checkpoints, indexes = {}, [], []
    history_rows=[]
    for file in sorted(directory.glob("*.json")):
        batch=json.loads(file.read_text())
        if history is not None:history_rows.extend(batch["decisions"])
        for row in batch["decisions"]:
            previous=records.get(row["lead_id"])
            if previous is None or review_instant(row["reviewed_at"])>review_instant(previous["reviewed_at"]):
                records[row["lead_id"]]=row
        checkpoints.extend(batch.get("checkpoints",[]))
        indexes.extend(batch.get("evidence_indexes",[]))
    if history is not None:history.update(decision_timeline(history_rows,checkpoints))
    for mark in sorted(checkpoints,key=lambda item:review_instant(item["set_at"])):
        row=records.get(mark["lead_id"])
        if row and all(row[k]==mark[k] for k in ("fingerprint","reviewed_at")):
            row.update(review_after=mark["review_after"],priority=mark["priority"])
    for index in indexes:
        row=records.get(index["lead_id"])
        if row and all(row[k]==index[k] for k in ("fingerprint","reviewed_at")):
            row["record_index"]=index["record_index"]
    return records


def fingerprint(value):
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def record_index(data,lead_id):
    index={}
    for feed,items in data.items():
        group={}
        for row in (items if isinstance(items,list) else [items]):
            key=lead_id if feed=="deal" else row["id"]
            values={**{k:v for k,v in row.items() if k!="terms"},**row.get("terms",{})} if feed=="deal" else row
            date_field=next((d for d in ("editedAt","updatedAt","completed_at","startedAt","createdAt","created_at",
                                         "answered_at","attemptedOn","showing_at","starts_at","start_at","due_at","contract_date")
                             if values.get(d)),None)
            group[key]={"hash":fingerprint(row),"fields":{k:fingerprint(v) for k,v in values.items() if k!="id"},
                        "at":values.get(date_field),"date_field":date_field}
        index[feed]=group
    return index


def changes_since_review(previous,current):
    before=previous.get("record_index")
    after=current.get("record_index")
    if before is None or after is None or not current.get("complete"):
        return None
    changes=[]
    for feed in sorted(set(before)|set(after)):
        old,new=before.get(feed,{}),after.get(feed,{})
        for key in sorted(set(old)|set(new)):
            a,b=old.get(key),new.get(key)
            if a and b and a["hash"]==b["hash"]:continue
            item=b or a
            af=(a or {}).get("fields",{})
            bf=(b or {}).get("fields",{})
            fields=sorted(k for k in set(af)|set(bf) if af.get(k)!=bf.get(k)) if a and b else []
            changes.append({"type":feed,"id":key,"change":"edited" if a and b else "added" if b else "no longer returned",
                            "fields":fields,"at":item.get("at"),"date_field":item.get("date_field")})
    return changes


def reconstruct_previous_index(previous, facts, lead_id):
    """Recover a legacy index only when the reconstructed data exactly matches its signed-off digest."""
    if not previous.get("feeds") or not previous.get("reviewed_at"):return None
    at=datetime.fromisoformat(previous["reviewed_at"].replace("Z","+00:00"))
    dates={"texts":"createdAt","notes":"createdAt","calls":"startedAt","files":"created_at","retrades":"createdAt"}
    original={}
    for feed,rows in facts.items():
        saved=previous["feeds"].get(feed)
        if saved is None:return None
        if fingerprint(rows)==saved["sha256"]:
            original[feed]=rows
            continue
        if feed not in dates or not isinstance(rows,list):return None
        prior=[]
        for row in rows:
            value=row.get(dates[feed])
            if not value:return None
            try:created=datetime.fromisoformat(value.replace("Z","+00:00"))
            except (ValueError,TypeError):return None
            if not created.tzinfo:return None
            if created<=at:prior.append(row)
        if len(prior)!=saved["count"] or fingerprint(prior)!=saved["sha256"]:return None
        original[feed]=prior
    if set(original)!=set(previous["feeds"]) or fingerprint(previous["feeds"])!=previous.get("fingerprint"):return None
    return record_index(original,lead_id)


def generic(deal, tasks):
    items = [t for t in tasks if t["lead_id"] == deal["id"]]
    return not deal["parked"] and bool(items) and all(t["title"].strip().casefold() == "follow up with seller/agent" for t in items)


def records(fetch, lead_id, spec):
    name, filters, key, fields = spec
    single = name in {"leo_lead_files_list","leo_lead_showings_list"}
    args = {"id":lead_id} if single else {"lead_id":lead_id,"limit":5 if key == "calls" else 20,**filters}
    result, seen, cursors = [], set(), set()
    while True:
        page = fetch(name, args)
        if key not in page or not isinstance(page[key], list):
            raise ValueError("Invalid result for " + name)
        for row in page[key]:
            if not row.get("id") or row["id"] in seen:
                raise ValueError("Overlapping or unidentified record in " + name)
            if (row.get("lead_id") or row.get("leadId") or lead_id) != lead_id:
                raise ValueError("A record belongs to a different property")
            seen.add(row["id"])
            if key == "tasks" and not row.get("completed_at") and row.get("status") not in ("done","completed"):
                continue  # open tasks are already fingerprinted from the main census
            result.append(captured_record("texts" if key == "messages" else key, row, fields))
        cursor = page.get("next_cursor")
        if single or not cursor:
            if key == "files" and len(result) >= 500:
                raise ValueError("File listing reached the service limit")
            return sorted(result, key=lambda item:item["id"])
        if cursor in cursors:
            raise ValueError("Repeated paging cursor in " + name)
        cursors.add(cursor)
        args = dict(args, cursor=cursor)


def collect(fetch, deal, tasks, details=None, lead=None):
    wid = deal["id"]
    lead = lead or fetch("leo_lead_get", {"id":wid})
    if lead["lead_id"] != wid:
        raise ValueError("Mismatched Leo file")
    # Exclude download links, temporary call URLs, transport timestamps and personal identifiers.
    terms = {k:v for k,v in lead["lead"].items() if any(word in k for word in ("price","emd","closing","contract","escrow","listing","access","photo","payoff","counter","inspection","expiration","signed","inspection","possession")) and not k.endswith(("url","link"))}
    summary = {"terms":terms, "dispo":deal["dispo"],"tc":deal["tc"],"exit":deal["exit"],"stage":deal["stage"],
        "target":deal["target"],"contract_date":deal["contract_date"],"address":deal["address"]}
    data = {"deal":summary, "open_tasks":sorted([t for t in tasks if t["lead_id"]==wid],key=lambda t:t["id"])}
    if deal.get("outside_signed_desk") or deal.get("parked"):
        summary.update(outside_signed_desk=bool(deal.get("outside_signed_desk")),parked=bool(deal.get("parked")),
                       archived_at=lead["lead"].get("archived_at"),stage_entered_at=lead["lead"].get("stage_entered_at"))
    data.update({k:records(fetch,wid,spec) for k,spec in FEEDS.items()})
    if details is not None:
        details[wid] = data
    feeds = {k:{"sha256":fingerprint(v),"count":len(v) if isinstance(v,list) else 1} for k,v in data.items()}
    return {"schema":1,"since":SINCE,"complete":True,"fingerprint":fingerprint(feeds),"feeds":feeds,"record_index":record_index(data,wid)}


def collect_all(fetch, deals, tasks, details=None, watched=(), fetched=None):
    output = {}
    for deal in deals:
        if generic(deal, tasks) or deal["id"] in watched:
            try:
                output[deal["id"]] = collect(fetch,deal,tasks,details,(fetched or {}).get(deal["id"]))
            except (KeyError, ValueError, RuntimeError, TimeoutError) as error:
                output[deal["id"]] = {"schema":1,"complete":False,"reason":str(error)[:180]}
    return output


def reconcile_recent_activity(fetch,deals,tasks,details,evidence,started):
    """Catch a new message, note or call arriving after its property's first read."""
    current={key for key,source in evidence.items() if source.get("complete")}
    checked={"since":started,"reread":0,"still_changing":0}
    if not current:return checked
    by_id={deal["id"]:deal for deal in deals}
    filters={"texts":{"updated_since":started,"include_logged":"true"},
             "notes":{"updated_since":started},"calls":{"since":started}}
    for attempt in range(2):
        reread=set()
        for feed,options in filters.items():
            name,_,collection,fields=FEEDS[feed]
            args={**options,"limit":100}
            cursors=set()
            while True:
                page=fetch(name,args)
                for row in page[collection]:
                    lead=row.get("leadId") or row.get("lead_id")
                    if lead not in current:continue
                    before=evidence[lead]["record_index"][feed].get(row["id"])
                    if before is None or before["hash"] != fingerprint(captured_record(feed, row, fields)):
                        reread.add(lead)
                cursor=page.get("next_cursor")
                if not cursor:break
                if cursor in cursors:raise RuntimeError("Repeated cursor while checking for new Leo activity.")
                cursors.add(cursor)
                args={**args,"cursor":cursor}
        if not reread:break
        if attempt==1:
            for key in reread:
                evidence[key]={"schema":1,"complete":False,"reason":"New Leo activity arrived during the second read. Retry this file."}
                if details is not None:details.pop(key,None)
            checked["still_changing"]=len(reread)
            break
        checked["reread"]=len(reread)
        evidence.update(collect_all(fetch,[by_id[key] for key in sorted(reread)],tasks,details,watched=reread))
        current={key for key in current if evidence[key].get("complete")}
    return checked
