"""Complete evidenced, active Leo checklist steps using the dedicated teammate."""
import json
import re
import os
import sys
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo

from cris_handoffs import instant, pages
from record_upkeep import property_zone, tc_evidence, tc_snapshot

CMA = "cma_received_and_reviewed"
# A note about receiving photos alone cannot prove property access is ready.
SUPPORTED = {"welcome_call", "client_care_call", "seller_intake_form", "complete_seller_intake_form",
             "photos_completed_and_received", "property_listed", "agent_photo_appointment_scheduled", CMA}
PRICE = r"\$?(?:[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d{4,6}|[1-9]\d{1,3}k)"
DECISION = re.compile(r"received[.!]\s*(?:we will|we'll) list at\s+" + PRICE + r"[.!]?", re.I)
DENIAL = re.compile(r"\b(?:wrong (?:file|property|cma)|disregard|sent in error|did not receive|never received)\b", re.I)
DAYS = 30
BROWSER = Path(__file__).with_name("tc_browser.cjs")
IDENTITY = Path("/srv/fhb/keys/leo-tc-identity.json")


def cma_proof(profile, messages):
    lid = profile["lead_id"]
    tc = profile["lead"].get("tc_assigned_to")
    agents = {c.get("contact_id") for c in profile["related_contacts"] if c.get("role") == "realtor"}
    threads = {}
    for msg in messages:
        if (msg.get("leadId") != lid or not msg.get("conversationId") or msg.get("contactId") not in agents
                or not msg.get("id") or msg.get("logged") or msg.get("isReaction") or msg.get("isOptOut")):
            continue
        outgoing = msg.get("direction") == "outbound"
        ends = (msg.get("fromE164"), msg.get("toE164"))
        if not all(ends):
            continue
        thread = (msg["contactId"], msg["conversationId"], ends if outgoing else ends[::-1])
        threads.setdefault(thread, []).append(msg)
    def from_tc(msg):
        return (tc and msg.get("direction") == "outbound" and msg.get("status") == "delivered"
                and msg.get("purpose") == "manual" and (msg.get("sentBy") or {}).get("id") == tc)
    def words(msg):
        return (msg.get("body") or "").strip()
    for thread in threads.values():
        thread.sort(key=lambda m: instant(m["createdAt"]))
        for end, decision in enumerate(thread):
            if not from_tc(decision) or not DECISION.fullmatch(words(decision)) or end < 4:
                continue
            valuation, sent, receipt = thread[end-3:end]
            if not all(m.get("direction") == "inbound" and m.get("status") == "received" for m in (valuation, sent, receipt)):
                continue
            value = words(valuation)
            if not (re.search(r"\bcma\b", value, re.I) and re.search(r"\b(?:median|low|high|quick sale)\b", value, re.I)
                    and len(re.findall(r"\$[\d,]+k?\b", value, re.I)) >= 2):
                continue
            if not re.fullmatch(r"(?:cma )?sent[.!]?", words(sent), re.I):
                continue
            if not re.fullmatch(r"please confirm receipt when you get (?:the |my )?email[.!]?", words(receipt), re.I):
                continue
            at = instant(decision["createdAt"])
            for request in reversed(thread[:end-3]):
                elapsed = at - instant(request["createdAt"])
                if elapsed > timedelta(hours=6):
                    break
                if not from_tc(request) or not re.fullmatch(r"did you send (?:the |a )?cma(?: yet)?\?", words(request), re.I):
                    continue
                if any(DENIAL.search(words(m)) for m in thread if instant(m["createdAt"]) >= instant(request["createdAt"])):
                    break
                return {"lead": lid, "step": CMA, "kind": "Listing agent exchange",
                        "id": decision["id"], "sources": [m["id"] for m in (request, valuation, sent, receipt, decision)],
                        "evidence_at": decision["createdAt"]}
    return None


def eligible(file, slug):
    return file and file["type"] in {"novation", "assignment"} and slug in SUPPORTED and slug in file["steps"] and not file["steps"][slug]["completion"]


def reviewed_texts(fetch, lid, since):
    return pages(fetch, "leo_messages_list", {"lead_id":lid, "since":since.isoformat(), "limit":200}, "messages")


def contemporaneous(stamp, now, lead):
    # The native checkbox has a recording timestamp and no effective-date input.
    observed = instant(stamp)
    if observed is None or not timedelta(0) <= now-observed <= timedelta(minutes=20):
        return False
    zones = [ZoneInfo("America/New_York"), ZoneInfo("America/Los_Angeles")]
    prop = property_zone(lead)
    if prop:
        zones.append(prop)
    return all(observed.astimezone(zone).date()==now.astimezone(zone).date() for zone in zones)


def fresh_proof(fetch, snapshot, candidate, now):
    lid, slug = candidate["lead"], candidate["step"]
    file = snapshot["files"].get(lid)
    if not eligible(file, slug):
        return
    profile = fetch("leo_lead_get", {"id":lid})
    if profile["lead_id"] != lid or profile["lead"].get("archived_at") or (profile["lead"].get("tc_checklist") or {}).get(slug) is not None:
        return
    cutoff = now - timedelta(days=DAYS)
    if candidate["kind"] == "Listing agent exchange":
        result = cma_proof(profile, reviewed_texts(fetch, lid, cutoff))
    else:
        is_note = candidate["kind"] == "Leo team note"
        if not is_note and candidate["kind"] != "Leo appointment":
            return
        notes = pages(fetch, "leo_notes_list", {"lead_id":lid, "updated_since":cutoff.isoformat(), "limit":100},"notes") if is_note else []
        notes = [r for r in notes if instant(r["createdAt"]) >= cutoff]
        visits = [] if is_note else pages(fetch, "leo_appointments_list", {"lead_id":lid,"from":now.isoformat(),"limit":100}, "appointments")
        result = tc_evidence({"files":{lid:file}}, {lid:notes}, visits, now).get(lid+":"+slug)
    if result and result["id"] == candidate["id"]:
        if result["kind"] != "Listing agent exchange":
            source = next(r for r in notes+visits if r["id"] == result["id"])
            result["evidence_at"] = source.get("createdAt")
        if contemporaneous(result.get("evidence_at"), now, profile["lead"]):
            return result


def run_browser(lid, slug, label):
    environment = {k:os.environ[k] for k in ("HOME","TMPDIR","LANG","PATH","FHB_CLOUD_SYSTEM","FHB_LEO_READ_KEY_FILE") if k in os.environ}
    result = subprocess.run(["/usr/local/bin/node", str(BROWSER), "complete", str(UUID(lid)), slug, label],
                            capture_output=True, text=True, timeout=300, check=False, env=environment)
    return result.returncode == 0 and result.stdout.strip() in {"Checked", "Already checked"}


def maintain(folder, fetch, snapshot, now, read, save):
    identity = json.loads(IDENTITY.read_text())
    service_id = str(UUID(identity["id"]))
    path = folder/"tc-write-receipts.json"
    ledger = read(path, {})
    cutoff = now - timedelta(days=DAYS)
    index_path = folder/"tc-message-index.json"
    index = read(index_path, {})
    open_files = {lid for lid,file in snapshot["files"].items() if eligible(file, CMA)}
    triggers = {k:v for k,v in index.get("triggers",{}).items() if v["lead"] in open_files and instant(v["at"]) >= cutoff}
    cursors = {k:v for k,v in index.get("cursors",{}).items() if k in open_files}
    for lid in sorted(open_files):
        since = max(cutoff, instant(cursors[lid])-timedelta(minutes=5)) if lid in cursors else cutoff
        rows = pages(fetch, "leo_messages_list", {"lead_id":lid, "direction":"outbound", "updated_since":since.isoformat(), "limit":200}, "messages")
        for row in rows:
            triggers.pop(row["id"],None)
            if (row.get("leadId") == lid and row.get("direction") == "outbound" and row.get("status") == "delivered"
                    and row.get("purpose") == "manual" and DECISION.fullmatch((row.get("body") or "").strip())
                    and instant(row["createdAt"]) >= cutoff):
                triggers[row["id"]] = {"lead":lid,"at":row["createdAt"]}
        cursors[lid] = now.isoformat()
    save(index_path, {"checked":now.isoformat(), "cursors":cursors, "triggers":triggers})
    candidates = dict(snapshot["supported_open_steps"])
    for source, trigger in triggers.items():
        lid = trigger["lead"]
        if eligible(snapshot["files"].get(lid), CMA):
            candidates.setdefault(lid+":"+CMA, {"lead":lid,"step":CMA,"id":source,"kind":"Listing agent exchange"})
    verified = held = 0
    # A prior attempt permanently reserves this deal/step, including after human undo.
    for key, rec in ledger.items():
        if rec["state"] != "Pending":
            continue
        mark = (fetch("leo_lead_get", {"id":rec["lead"]})["lead"].get("tc_checklist") or {}).get(rec["step"])
        if mark and mark.get("by") == service_id and instant(mark["at"]) >= instant(rec.get("submitted") or rec["attempted"])-timedelta(seconds=3):
            rec.update(state="Verified",native=mark)
            save(path, ledger)
    for event in snapshot.get("changes", []):
        key = event["lead"] + ":" + event["step"]
        if event["before"] and not event["after"] and event["step"] in SUPPORTED and key not in ledger:
            ledger[key] = {"state":"Reopened", "lead":event["lead"], "step":event["step"], "observed":event["at"]}
            save(path, ledger)
    for key, candidate in candidates.items():
        lid, slug = candidate["lead"], candidate["step"]
        prior = ledger.get(key)
        if prior and (prior["state"] != "Prepared" or now - instant(prior["attempted"]) < timedelta(minutes=15)):
            continue
        if not eligible(snapshot["files"].get(lid), slug):
            continue
        if any(e["lead"] == lid and e["step"] == slug and e["before"] and not e["after"] for e in snapshot.get("changes",[])):
            held += 1
            continue
        board = fetch("leo_reports_active_deals", {})
        live = tc_snapshot(board, {}, now)
        proof = fresh_proof(fetch, live, candidate, now)
        contract = next((r.get("contract_date") for r in board["deals"] if r["lead_id"] == lid), None)
        if proof and contract and proof.get("evidence_at") and proof["evidence_at"][:10] < contract[:10]:
            proof = None
        if not proof:
            held += 1
            continue
        authorized = [user for user in fetch("leo_users_list", {"status":"active"})["users"]
                      if user.get("email") == identity["email"] and user.get("user_id") == service_id
                      and user.get("name") == "FHB TC Automation" and user.get("access") == "user" and not user.get("roles")]
        if len(authorized) != 1:
            raise ValueError("Could not verify the dedicated non-admin teammate.")
        label = live["files"][lid]["steps"][slug]["label"]
        before = fetch("leo_lead_get", {"id":lid})["lead"].get("tc_checklist") or {}
        if before.get(slug) is not None:
            continue
        ledger[key] = {"state":"Prepared", **proof, "attempted":datetime.now(timezone.utc).isoformat(), "label":label}
        save(path, ledger)
        try:
            run_browser(lid, slug, label)
        except (OSError, subprocess.TimeoutExpired):
            pass
        ledger = read(path, {})
        if ledger[key]["state"] != "Pending":
            continue
        for delay in (0, 2, 5):
            time.sleep(delay)
            marks = fetch("leo_lead_get", {"id":lid})["lead"].get("tc_checklist") or {}
            mark = marks.get(slug)
            if mark and mark.get("by") == service_id and instant(mark["at"]) >= instant(ledger[key]["submitted"])-timedelta(seconds=3):
                ledger[key].update(state="Verified",native=mark,other_marks_preserved=all(marks.get(k)==v for k,v in before.items()))
                save(path, ledger)
                verified += 1
                break
    return {"checked":now.isoformat(),"verified_this_run":verified,"held_for_proof":held,
            "verified_total":sum(r["state"]=="Verified" for r in ledger.values()),"pending":sum(r["state"] in {"Prepared","Pending"} for r in ledger.values())}


def authorize_control(lid, slug, label):
    """Re-read evidence after sign-in and reserve the single UI click durably."""
    import fcntl
    from operations_dm import direct_reader, read, save
    lid = str(UUID(lid))
    if slug not in SUPPORTED:
        return False
    folder = Path(os.environ["FHB_CLOUD_SYSTEM"])/"runtime-state/cloud-jobs"
    path = folder/"tc-write-receipts.json"
    with (folder/"tc-submit.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        records = read(path, {})
        rec = records.get(lid+":"+slug)
        now = datetime.now(timezone.utc)
        if not rec or rec["state"] != "Prepared" or rec["label"] != label or now-instant(rec["attempted"])>timedelta(minutes=10):
            return False
        fetch = direct_reader(Path(os.environ["FHB_LEO_READ_KEY_FILE"]))
        board = fetch("leo_reports_active_deals", {})
        snapshot = tc_snapshot(board, {}, now)
        file = snapshot["files"].get(lid)
        if not eligible(file, slug) or file["steps"][slug]["label"] != label:
            return False
        proof = fresh_proof(fetch, snapshot, rec, now)
        if not proof or proof.get("sources") != rec.get("sources"):
            return False
        contract = next(r.get("contract_date") for r in board["deals"] if r["lead_id"] == lid)
        if contract and proof.get("evidence_at") and proof["evidence_at"][:10] < contract[:10]:
            return False
        rec.update(state="Pending",submitted=now.isoformat())
        save(path, records)
        return True


if __name__ == "__main__":
    if len(sys.argv) != 5 or sys.argv[1] != "authorize":
        sys.exit(2)
    sys.exit(0 if authorize_control(*sys.argv[2:]) else 1)
