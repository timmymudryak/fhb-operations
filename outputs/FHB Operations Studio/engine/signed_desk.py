"""Refresh the signed-deal desk from Leo and verify new evidence-backed decisions."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import uuid

from deal_evidence import changes_since_review, evidenced_tim_choice, fingerprint, generic, ownership_current, read_decisions, reconstruct_previous_index, tim_assignment
from leo_reader import capture
from paths import EXCHANGE, FOUNDATION, STATE, atomic, vault
from prepare import signed_packet
from run import lock, read_json, render, save_json, utc

WORK = STATE / "signed-desk"
DECISIONS = FOUNDATION / "evidence/signed-next-actions"
ROUTES = {"Tim decision", "Cris intervention", "Prepare for decision", "Waiting on third party",
          "Scheduled checkpoint", "Routine execution"}
FIELDS = ("owner", "waiting_on", "action", "checkpoint", "proof", "escalation", "basis")
DATES = ("editedAt", "createdAt", "startedAt", "created_at", "showing_at", "completed_at", "due_at",
         "updatedAt", "attemptedOn", "start_at", "starts_at", "startAt", "scheduled_at","archived_at","stage_entered_at")


def reviewed():
    return read_decisions(DECISIONS)


def timestamp(value):
    stamp=datetime.fromisoformat(value.replace("Z","+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Include the time zone on an operational recheck")
    return stamp.astimezone(timezone.utc)


def timing(row):
    priority=row.get("priority","normal")
    if priority not in ("immediate","normal"):
        raise ValueError("Priority must be immediate or normal")
    after=row.get("review_after")
    if after:
        if timestamp(after)<=datetime.now(timezone.utc):
            raise ValueError("Choose a future operational evidence recheck")
        after=timestamp(after).isoformat()
    return {"priority":priority,"review_after":after}


def render_deals(census, mode):
    now = utc()
    batch = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    data = signed_packet(census)
    data.update(batch=batch, prepared=now, sourceMode=mode)
    save_json(EXCHANGE / "input/deals.json", data)
    (EXCHANGE / "out").mkdir(parents=True, exist_ok=True)
    dest = vault() / "FHB Operations/Reports"
    dest.mkdir(parents=True, exist_ok=True)
    hashes = render(["deals"], batch, dest)
    save_json(STATE / "receipts" / (batch + ".json"), {
        "run": batch, "time": now, "action": "signed-desk", "source": mode,
        "leo_at": census["captured_at"], "reports": {"deals": hashes["deals"]}})
    return batch


def triage(census, history):
    decisions = []
    for deal in [*census["deals"], *census.get("previously_reviewed_outside",[])]:
        key = deal["id"]
        previous = history.get(key, {})
        is_generic = not deal.get("outside_signed_desk") and generic(deal,census["tasks"])
        if not is_generic and (not previous or previous.get("monitoring")=="released"):
            continue
        source = census["deal_evidence"].get(key, {})
        matches = bool(source.get("complete") and previous.get("monitoring")!="released" and previous.get("schema") == source.get("schema")
                       and previous.get("fingerprint") == source.get("fingerprint") and ownership_current(previous))
        changed = [name for name, feed in source.get("feeds", {}).items()
                   if feed != previous.get("feeds", {}).get(name)]
        due=bool(matches and previous.get("review_after") and timestamp(census["captured_at"])>=timestamp(previous["review_after"]))
        decisions.append({"lead_id": key, "address": deal["address"], "verified": matches and not due,
                          "generic":is_generic,"outside_signed_desk":bool(deal.get("outside_signed_desk")),
                          "evidence_matches":matches,"checkpoint_due":due,
                          "source_complete": bool(source.get("complete")), "changed": changed,
                          "route": previous.get("route") if matches else "Evidence review",
                          "additional_routes": [a["route"] for a in previous.get("additional", [])] if matches else []})
    return decisions


def refresh():
    private = {}
    census = capture(private)
    history = reviewed()
    indexes=[]
    for key,source in census["deal_evidence"].items():
        before=history.get(key,{})
        if source.get("complete") and before.get("schema")==source.get("schema") and not before.get("record_index"):
            same=before.get("fingerprint")==source.get("fingerprint")
            index=source.get("record_index") if same else reconstruct_previous_index(before,private[key],key)
            if index is None:continue
            indexes.append({"lead_id":key,"fingerprint":before["fingerprint"],"reviewed_at":before["reviewed_at"],
                            "record_index":index})
            before["record_index"]=index
    if indexes:
        name=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%S")+"-"+uuid.uuid4().hex[:6]
        save_json(DECISIONS/(name+".json"),{"schema":1,"decisions":[],"evidence_indexes":indexes})
    rows = triage(census, history)
    pending = {r["lead_id"]: r for r in rows if not r["verified"]}
    # The working copy is restricted to cases requiring a new reading. Each successful
    # refresh replaces the prior packet and keeps raw correspondence out of recovery releases.
    facts = {k: private[k] for k in pending if k in private}
    changes={key:changes_since_review(history.get(key,{}),census["deal_evidence"][key]) for key in facts}
    save_json(WORK / "review-input.json", {"captured_at": census["captured_at"], "cases": facts,"changes":changes})
    save_json(STATE / "sources/leo.json", census)
    batch = render_deals(census, "Fresh Leo read")
    result = {"run": batch, "captured_at": census["captured_at"], "checked": len(rows),
              "verified": len(rows) - len(pending), "needs_review": list(pending.values()),
              "routes": {route: sum(r["verified"] and (r["route"] == route or route in r["additional_routes"]) for r in rows) for route in sorted(ROUTES)}}
    save_json(WORK / "last-check.json", result)
    return result


def validate_draft(row, current, facts, previous):
    if row.get("fingerprint") != current.get("fingerprint") or not current.get("complete"):
        raise ValueError("This draft needs the current complete Leo evidence fingerprint")
    if row.get("route") not in ROUTES:
        raise ValueError("Unrecognized decision route")
    for field in FIELDS:
        val = row.get(field)
        if not isinstance(val, str) or not val.strip() or len(val) > 1800:
            raise ValueError("Missing or invalid field: " + field)
    if re.fullmatch(r"follow[ -]?up(?: with seller/agent)?[.!]?", row["action"].strip(), re.I):
        raise ValueError("A generic reminder cannot be the next action")
    refs = row.get("references")
    if not isinstance(refs, list) or not refs:
        raise ValueError("Each decision needs a current Leo record")
    seen = set()
    clean = []
    matched_live = False
    for ref in refs:
        feed, ident, at = (ref.get(k) for k in ("type", "id", "at"))
        if feed not in facts and ref in previous.get("references", []) and (feed, ident) not in seen:
            seen.add((feed, ident))
            clean.append({"type": feed, "id": ident, "at": at})
            continue
        if feed == "deal" and ident == row["lead_id"]:
            candidates = [facts.get("deal", {})]
        else:
            pool = facts.get(feed)
            candidates = [r for r in pool if r.get("id") == ident] if isinstance(pool, list) else []
        if not candidates or (feed, ident) in seen:
            raise ValueError("Reference is duplicated or does not belong to this file")
        allowed = {v for k, v in candidates[0].items() if k in DATES and isinstance(v, str)}
        when = next((v for v in allowed if v == at), None)
        if (allowed and not when) or (not allowed and at not in (None,"","Undated in source")):
            raise ValueError("Reference date differs from the actual source record")
        seen.add((feed, ident))
        matched_live = True
        clean.append({"type": feed, "id": ident, "at": when or "Undated in source"})
    if not matched_live:
        raise ValueError("At least one reference must match this fresh Leo capture")
    def choice(action):
        if not tim_assignment(action):
            return {}
        opt = action.get("tim_opt_in")
        if not evidenced_tim_choice(action, clean):
            raise ValueError("A Tim decision needs his own dated, cited statement accepting this action.")
        source = next((r for r in facts.get(opt["type"], []) if r.get("id") == opt["id"]), {})
        if opt["quote"] not in source.get("tim_statements", []):
            raise ValueError("The original does not verify Tim personally accepted this action.")
        return {"tim_opt_in": {k: opt[k] for k in ("type", "id", "at", "quote")}}
    primary_choice = choice(row)
    visibility = row.get("tim_visibility", "")
    if not isinstance(visibility, str) or len(visibility) > 1000:
        raise ValueError("Describe the documented issue Tim may choose to review in 1000 characters or fewer.")
    additional = []
    recorded_routes = {row["route"]}
    for action in row.get("additional", []):
        if action.get("route") not in {"Tim decision", "Cris intervention"} or action["route"] in recorded_routes:
            raise ValueError("Use separate owners for independent decisions")
        fields = ("owner", "action", "checkpoint", "proof")
        if not all(isinstance(action.get(k), str) and 0 < len(action[k].strip()) <= 1200 for k in fields):
            raise ValueError("An additional decision needs an accountable owner, action, checkpoint and proof")
        additional.append({**{k: action[k].strip() for k in ("route", *fields)}, **choice(action)})
        recorded_routes.add(action["route"])
    monitoring=row.get("monitoring","continue")
    if monitoring not in ("continue","released"):
        raise ValueError("Choose whether this file still needs monitoring")
    if monitoring=="released":
        reason=row.get("release_reason")
        if not isinstance(reason,str) or not reason.strip() or len(reason)>1200 or row["route"] in {"Tim decision","Cris intervention"} or additional:
            raise ValueError("Releasing a case needs proof that its outstanding owner interventions are resolved")
    return {**{k: row[k].strip() for k in FIELDS}, **timing(row), **primary_choice, "tim_visibility":visibility.strip(), "schema": current["schema"], "lead_id": row["lead_id"],
            "address":facts.get("deal",{}).get("address"),"monitoring":monitoring,
            "record_index":current.get("record_index"),
            "release_reason":row.get("release_reason","").strip() if monitoring=="released" else None,
            "route": row["route"], "fingerprint": current["fingerprint"], "feeds": current["feeds"],
            "references": clean, "additional": additional, "reviewed_at": datetime.now(timezone.utc).isoformat()}


def apply_decisions(draft, *, operator=None, request_id=None):
    if operator is not None and (not isinstance(operator,dict) or not isinstance(operator.get("name"),str) or not operator["name"].strip()):
        raise ValueError("An evidence reviewer needs a name")
    census = read_json(STATE / "sources/leo.json")
    pending = read_json(WORK / "review-input.json")
    if pending["captured_at"] != census["captured_at"]:
        raise ValueError("Run the signed-deal check again before applying this draft")
    rows = (read_json(draft) if isinstance(draft,Path) else draft)["decisions"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("The draft contains no decisions")
    receipt_file=None
    result_file=None
    if request_id:
        receipt_file=DECISIONS/("operator-"+str(uuid.UUID(request_id))+".json")
        result_file=WORK/"operator-results"/(str(uuid.UUID(request_id))+".json")
        digest=fingerprint({"rows":rows,"operator":operator})
        if receipt_file.exists():
            saved=read_json(receipt_file)
            if saved.get("request_digest")!=digest:
                raise ValueError("This submission ID already belongs to a different decision.")
            if result_file.exists():return read_json(result_file)
            result=finish_review(census,pending)
            save_json(result_file,result)
            return result
    history = reviewed()
    current = {r["lead_id"]: r for r in triage(census, history) if not r["verified"]}
    confirmed = {}
    for row in rows:
        key = row.get("lead_id")
        if key in confirmed or key not in current or key not in pending["cases"]:
            raise ValueError("Draft case is duplicated, already current, or missing source details")
        if row.get("monitoring")=="released" and current[key]["generic"]:
            raise ValueError("This active file still has only a generic reminder. Record its next evidence checkpoint.")
        confirmed[key] = validate_draft(row, census["deal_evidence"][key], pending["cases"][key], history.get(key, {}))
        if operator:confirmed[key]["reviewed_by"]=operator
    name = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
    record={"schema":1,"decisions":list(confirmed.values())}
    if receipt_file:record["request_digest"]=digest
    save_json(receipt_file or DECISIONS / (name + ".json"),record)
    result=finish_review(census,pending)
    if result_file:save_json(result_file,result)
    return result


def finish_review(census,pending):
    rows=triage(census,reviewed())
    remaining={r["lead_id"] for r in rows if not r["verified"]}
    batch = render_deals(census, "Leo capture with evidence-backed decision update")
    pending["cases"] = {k:v for k,v in pending["cases"].items() if k in remaining}
    pending["changes"] = {k:v for k,v in pending.get("changes",{}).items() if k in remaining}
    save_json(WORK / "review-input.json", pending)
    result = {"run": batch, "captured_at": census["captured_at"], "checked": len(rows),
              "verified": sum(r["verified"] for r in rows), "needs_review": [r for r in rows if not r["verified"]],
              "routes": {route: sum(r["verified"] and (r["route"] == route or route in r["additional_routes"]) for r in rows) for route in sorted(ROUTES)}}
    save_json(WORK / "last-check.json", result)
    return result


def set_checkpoints(draft):
    census=read_json(STATE/"sources/leo.json")
    history=reviewed()
    matches={r["lead_id"] for r in triage(census,history) if r["evidence_matches"]}
    seen=set()
    changes=[]
    for entry in read_json(draft)["checkpoints"]:
        key=entry["lead_id"]
        if key in seen or key not in matches or any(history[key][f]!=entry.get(f) for f in ("fingerprint","reviewed_at")):
            raise ValueError("The selected evidence or review changed. Run a fresh check.")
        seen.add(key)
        changes.append({"lead_id":key,"fingerprint":entry["fingerprint"],"reviewed_at":entry["reviewed_at"],
                        "set_at":utc(),**timing(entry)})
    if not changes:raise ValueError("No operational rechecks supplied")
    name=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%S")+"-"+uuid.uuid4().hex[:6]
    save_json(DECISIONS/(name+".json"),{"schema":1,"decisions":[],"checkpoints":changes})
    return {"updated":len(changes),"run":render_deals(census,"Saved Leo capture with updated operational rechecks")}


if __name__ == "__main__":
    os.umask(0o077)
    ap = argparse.ArgumentParser(description=__doc__)
    modes = ap.add_subparsers(dest="action", required=True)
    modes.add_parser("check")
    apply = modes.add_parser("apply")
    apply.add_argument("draft", type=Path)
    checks=modes.add_parser("set-checkpoints")
    checks.add_argument("draft",type=Path)
    args = ap.parse_args()
    with lock():
        if args.action=="check":result=refresh()
        elif args.action=="set-checkpoints":result=set_checkpoints(args.draft)
        else:result=apply_decisions(args.draft)
        if args.action in ("check","apply"):
            from case_drafting import publish
            try:
                publish()
            except (RuntimeError,OSError,ValueError) as error:
                result["draft_report_issue"]=str(error)[:300]
    print(json.dumps(result, indent=2))
