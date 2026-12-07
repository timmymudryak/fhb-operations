"""Journal and independently verify permitted Slack-supported, blank-only Leo edits on Oracle."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
import sys
from pathlib import Path
import hashlib
import json
import re
from uuid import UUID

from daily_evidence import atomic
from field_browser import browser, reader, retryable_presubmit, write_blank
from field_evidence import field_values, same_number
from field_provider import LIMITS as CONDITIONAL_FIELDS, eligible, identity
from portfolio_slack_fields import ALIASES as PRICE_ALIASES, CONDITIONS, REASONS
from verified_field_writer import activity, private_json, record_lock

# Offer amount has separate credit/timestamp effects; no offer operation exists here.
TEXT_LABELS = {"custom_fields.mortgage": "Mortgage", "custom_fields.property_condition": "Property condition",
               "custom_fields.reason_for_selling": "Reason for selling"}
VISIBLE_LABELS = {"asking_price": "Asking price", **TEXT_LABELS}
NATIVE_FIELDS = frozenset(CONDITIONAL_FIELDS) | VISIBLE_LABELS.keys()
REVIEW_ONLY = {"arv", "mao", "novation_mao", "rehab_costs"}
TS = re.compile(r"[0-9]{10}\.[0-9]{6}")
HASH = re.compile(r"[a-f0-9]{64}")


def prepare(profile, candidate):
    """Bind checked Slack references to this native record; stable across ordinary Leo reads."""
    lid, field, value = (candidate[k] for k in ("lead_id", "field", "value"))
    ident = identity(profile, lid)
    if field not in NATIVE_FIELDS | REVIEW_ONLY:
        raise ValueError("Field outside nightly portfolio scope")
    if field in TEXT_LABELS:
        terms = REASONS if field == "custom_fields.reason_for_selling" else CONDITIONS
        pattern = (r"Seller-reported mortgage balance of \$[\d,]+, reported \d{4}-\d{2}-\d{2}\." if field == "custom_fields.mortgage"
                   else r"Seller reported \d{4}-\d{2}-\d{2}: (?:" + terms + r")\.")
        valid = isinstance(value, str) and len(value) <= 160 and re.fullmatch(pattern, value, re.I)
    elif field in CONDITIONAL_FIELDS:
        valid = eligible(field, value)
    else:
        valid = type(value) in (int, float) and 0 < value <= 100000000 and Decimal(str(value)).as_tuple().exponent >= -2
    if not valid:
        raise ValueError("Value outside proven native field range")

    sources = sorted(candidate["sources"], key=lambda x: (x["channel"], x["ts"], x["thread_ts"]))
    if not sources:
        raise ValueError("Original Slack source missing")
    dates = []
    for src in sources:
        channel, ts, parent = (src[k] for k in ("channel", "ts", "thread_ts"))
        if (not re.fullmatch(r"[CDG][A-Z0-9]+", channel) or not TS.fullmatch(ts)
                or not TS.fullmatch(parent) or ts < parent or src.get("id") != ts
                or not src.get("author") or not HASH.fullmatch(src.get("sha256", ""))
                or not HASH.fullmatch(src.get("root_sha256", ""))
                or src.get("url") != f"https://fasthomebuyer.slack.com/archives/{channel}/p{ts.replace('.', '')}"):
            raise ValueError("Original Slack reference is incomplete")
        at = datetime.fromisoformat(src["at"].replace("Z", "+00:00"))
        expected = datetime.fromtimestamp(int(ts[:10]), timezone.utc).replace(microsecond=int(ts[11:]))
        if at != expected:
            raise ValueError("Original Slack date differs from message ID")
        dates.append(at)
    bound = {"lead_id": lid, "contact_id": ident[1], "address": ident[2], "unit": ident[4],
             "phone": ident[-2], "email": ident[-1], "field": field, "value": value,
             "sources": sources, "event_at": max(dates).astimezone(timezone.utc).isoformat()}
    bound["fingerprint"] = hashlib.sha256(json.dumps(
        bound, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    return bound


def cell(profile, field, value):
    native_key = field.removeprefix("custom_fields.")
    if field in TEXT_LABELS:
        rows = [r for r in profile.get("additional_details", []) if r.get("key") == native_key]
        if len(rows) != 1 or "value" not in rows[0]:
            return "unavailable"
    values = field_values(profile, native_key)
    if values is None:
        return "unavailable"
    lead = profile["lead"]
    for section in (lead, profile, profile.get("money") or {}, lead.get("property_edits") or {},
                    lead.get("property_facts") or {}):
        for key in (field, *PRICE_ALIASES.get(field, ())):
            values.append(section.get(key))
    occupied = [v for v in values if v is not None and v != ""]
    if not occupied:
        return "blank"
    if field in TEXT_LABELS:
        return "already_present" if values[0] == value and all(v == value for v in occupied) else "protected"
    if same_number(lead.get(field), value) and all(same_number(v, value) for v in occupied):
        return "already_present"
    return "protected"


def result(status, reason=None):
    return {"status": status, **({"reason": reason} if reason else {})}


def exclusions(cloud, lid, field):
    # A human may deliberately remove a previous import, or reopen a partially verified edit.
    if [lid, field] in private_json(cloud / "portfolio-write-history.json"):
        return "Previously filled during the portfolio review"
    old_history = cloud / "historical-field-receipts.json"
    enrollment = private_json(cloud / "field-writer-enrollment.json")
    if hashlib.sha256(old_history.read_bytes()).hexdigest() != enrollment["historical_receipts_sha256"]:
        raise ValueError("Historical Oracle field receipts changed")
    if [lid, field] in private_json(old_history):
        return "Previously filled during historical reconciliation"
    legacy = cloud / "field-writes"
    if (legacy / "review-required.json").exists():
        return "Existing Oracle writer paused after an unexpected readback"
    previous = legacy / (lid + "." + field + ".json")
    if previous.exists():
        prior = private_json(previous)
        if prior.get("status") != "No submission" or prior.get("submitted") is not False:
            return "Existing Oracle writer owns this field receipt"
    return None


def expected_changes(before, after, field):
    # Custom-field saves update both the underlying object and Leo's Additional Details view.
    key = field.removeprefix("custom_fields.")
    def rest(profile):
        lead = dict(profile["lead"])
        lead.pop("updated_at", None)
        if field in TEXT_LABELS:
            lead["custom_fields"] = {k:v for k,v in (lead.get("custom_fields") or {}).items() if k != key}
        else:
            lead.pop(field, None)
        details = [dict(row) for row in profile.get("additional_details", [])]
        if field in TEXT_LABELS:
            for row in details:
                if row.get("key") == key:
                    row.pop("value", None)
        return (lead, details, [profile.get(k) for k in ("contact", "attribution", "owners", "stage", "board",
                                                        "phones", "marketing", "money", "tags", "related_contacts")])
    return rest(before) == rest(after)


def browser_request(profile, c):
    ident = identity(profile, c["lead_id"])
    return {"lid": ident[0], "contact": ident[1], "address": ident[2], "street": ident[3], "unit": ident[4],
            "city": ident[5], "state": ident[6], "phone": ident[7], "field": c["field"],
            "label": VISIBLE_LABELS[c["field"]], "value": str(c["value"]), "portfolio_fingerprint": c["fingerprint"]}


def browser_guard(cloud, req, fetch, reprove):
    # Invoked after opening the correct editor, and again immediately before pressing Enter.
    field = req["field"]
    lid = str(UUID(req["lid"]))
    if lid != req["lid"] or field not in VISIBLE_LABELS:
        return False
    entry = private_json(cloud / "portfolio-writes" / (lid + "." + field + ".json"))
    if entry["status"] != "submitted":
        return False
    c = entry["candidate"]
    profile = fetch("leo_lead_get", {"id": lid})
    if (prepare(profile, c)["fingerprint"] != c["fingerprint"] or browser_request(profile, c) != req
            or cell(profile, field, c["value"]) != "blank"):
        return False
    if reprove:
        from portfolio_sources import fresh_parent, page_rows, check_binding, host_readers
        from portfolio_slack_fields import evaluate
        readers = host_readers(cloud)
        threads = []
        for channel, ts in sorted({(s["channel"], s["thread_ts"]) for s in c["sources"]}):
            if channel not in readers:
                return False
            slack = readers[channel]
            slack("auth.test", {})
            parent = fresh_parent(slack, ts, channel=channel)
            thread = {**c, "channel": channel, "thread_ts": ts, "root_text": parent["text"],
                      "messages": page_rows(slack, parent, channel=channel)}
            if not check_binding(thread, profile):
                return False
            threads.append(thread)
        candidates = evaluate(profile, threads, datetime.now(timezone.utc), allowed_channels=set(readers))["candidates"]
        return any(x["field"] == field and prepare(profile, x)["fingerprint"] == c["fingerprint"] for x in candidates)
    return True


def _finish(path, entry, fetch, now, *, activity_read=activity):
    c = entry["candidate"]
    live = fetch("leo_lead_get", {"id": c["lead_id"]})
    effects = activity_read(fetch, c["lead_id"], entry["cut"])
    before = entry["before"]
    untouched = expected_changes(before, live, c["field"])
    exact = (identity(live, c["lead_id"]) == identity(before, c["lead_id"])
             and cell(live, c["field"], c["value"]) == "already_present")
    status = "verified" if untouched and exact and effects == entry["before_activity"] else "unverified"
    entry.update(status=status, after=live, after_activity=effects, verified_at=now.isoformat())
    atomic(path, entry)
    if not untouched or effects != entry["before_activity"]:
        atomic(path.parent / "review-required.json",
               {"lead_id": c["lead_id"], "field": c["field"], "observed_at": now.isoformat()})
        return result("unverified", "Other record data or activity changed during the write")
    return result(status, None if status == "verified" else "Submission awaiting independent Leo readback")


def recover_pending(cloud, fetch, now, *, activity_read=activity):
    """Resolve a lost response even if the candidate has disappeared. This never writes to Leo."""
    outcomes = []
    directory = cloud / "portfolio-writes"
    with record_lock(cloud):
        for path in sorted(directory.glob("*.json")):
            if path.name == "review-required.json":
                continue
            entry = private_json(path)
            if entry["status"] in ("submitted", "unverified"):
                c = entry["candidate"]
                outcomes.append({"lead_id": c["lead_id"], "field": c["field"],
                                 **_finish(path, entry, fetch, now, activity_read=activity_read)})
    return outcomes


def apply_candidate(cloud, fetch, now, candidate, refresh, *, write=None, activity_read=activity):
    """Apply one prepared candidate. refresh rechecks the exact thread and returns the current candidate."""
    lid = str(UUID(candidate["lead_id"]))
    field = candidate["field"]
    if field not in NATIVE_FIELDS:
        return result("held", "No verified native blank-only control for this field")
    folder = cloud / "portfolio-writes"
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / (lid + "." + field + ".json")
    with record_lock(cloud):
        old = private_json(path) if path.exists() else {}
        if old.get("status") in ("submitted", "unverified"):
            return _finish(path, old, fetch, now, activity_read=activity_read)
        before = fetch("leo_lead_get", {"id": lid})
        if prepare(before, candidate)["fingerprint"] != candidate.get("fingerprint"):
            return result("held", "Native identity or source fingerprint changed")
        state = cell(before, field, candidate["value"])
        if state != "blank":
            return result(state if state != "unavailable" else "held", "Current native field " + state)
        if old.get("status") == "verified":
            return result("protected", "Previously verified field was subsequently cleared in Leo")
        if (folder / "review-required.json").exists():
            return result("held", "Unexpected prior side effect requires review")
        protected = exclusions(cloud, lid, field)
        if protected:
            return result("protected", protected)
        refreshed = refresh(fetch, now, candidate)
        if not refreshed or prepare(before, refreshed)["fingerprint"] != candidate["fingerprint"]:
            return result("held", "Fresh Slack evidence or deal matching changed")
        cut = (now - timedelta(minutes=15)).isoformat()
        baseline = activity_read(fetch, lid, cut)
        before = fetch("leo_lead_get", {"id": lid})
        if (prepare(before, candidate)["fingerprint"] != candidate["fingerprint"]
                or cell(before, field, candidate["value"]) != "blank"):
            return result("held", "Native field or identity changed immediately before submission")
        entry = {"status": "submitted", "cut": cut, "at": now.isoformat(), "before": before,
                 "before_activity": baseline, "candidate": candidate}
        atomic(path, entry)
        if write is None and field in VISIBLE_LABELS:
            req = browser_request(before, candidate)
            outcome = (browser(req, "write") if req["phone"] else
                       {"submitted": False, "state": "held", "reason": "Native service editor requires a current phone"})
        else:
            outcome = (write or write_blank)(lid, field, candidate["value"], before)
        if outcome.get("submitted") is False:
            reason = outcome.get("reason") or outcome.get("state")
            entry.update(status="no_submission", reason=reason)
            atomic(path, entry)
            if outcome.get("state") == "already_present":
                return result("already_present", "Native field was filled before submission")
            transient = retryable_presubmit(reason) or reason in {
                "native identity, version, contract or credential unavailable", "browser result unavailable"}
            return result("retry" if transient else "held", reason)
        return _finish(path, entry, fetch, now, activity_read=activity_read)


if __name__ == "__main__":
    if sys.argv[1:] not in (["guard"], ["guard-blank"]):
        sys.exit(2)
    cloud = Path(os.environ["FHB_CLOUD_SYSTEM"]) / "runtime-state/cloud-jobs"
    try:
        permitted = browser_guard(cloud, json.load(sys.stdin), reader(), sys.argv[1] == "guard")
    except Exception:
        permitted = False
    sys.exit(0 if permitted else 1)
