"""Read all Leo profiles, retaining role references and field coverage for a private inventory."""
import argparse
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import sys
import time
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "outputs/FHB Operations Studio/engine"))
from leo_reader import ProfileNotFound, ReadRateLimit, reader
from paths import atomic

MONEY = ("asking_price", "offer_amount", "arv", "mao", "novation_mao", "rehab_costs", "payoff_amount",
         "contract_price", "buyer_price", "buyer_emd_amount", "assignment_fee", "projected_fee", "list_price")
ROLES = ("acquisitions", "dispositions", "transaction_coordinator", "underwriter")
TRACKING = ("utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_campaign_name",
            "utm_adcopy", "utm_adgroup", "utm_adgroup_id", "utm_ad", "utm_matchtype", "utm_device", "utm_bid",
            "utm_acct", "gclid", "wbraid", "gbraid", "fbclid", "fbp", "fbc")


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def present(value):
    return value is not None and value != "" and value != [] and value != {}


def phone_counts(rows, number, primary, sms):
    phones = [p for p in rows if present(p.get(number))]
    return {"count": len(phones), "primary": sum(p.get(primary) is True for p in phones),
            "smsCapable": sum(p.get(sms) is True for p in phones)}


def contact_profile(data, summary):
    c = data["contact"]
    if c["id"] != summary["id"]:
        raise ValueError("Contact ID changed during the read")
    return {"id": c["id"], "kind": summary["kind"], "detailKind": c.get("contactType"),
            "listPhone": bool(summary.get("phone")), "listEmail": bool(summary.get("email")),
            "email": bool(c.get("email")), "company": bool(c.get("company")),
            "notesPresent": bool(c.get("notes")), "savedFlags": len(c.get("dispoFlags") or []),
            "phones": phone_counts(c.get("phones") or [], "e164", "isPrimary", "smsCapable")}


def deal_profile(data, summary):
    r = data["lead"]
    if data["lead_id"] != summary["id"] or r["id"] != summary["id"]:
        raise ValueError("Deal identity differs across the list and its profile")
    marketing, source, owners = data.get("marketing") or {}, data.get("attribution") or {}, data.get("owners") or {}
    roles = {k: (owners.get(k) or {}).get("user_id") for k in ROLES}
    labels = {k: (marketing.get(k) or {}).get("name") for k in ("channel", "vendor", "source")}
    custom = {f["key"]: present(f.get("value")) for f in data.get("additional_details") or []}
    return {"id": r["id"], "board": (data.get("board") or {}).get("name"),
            "stage": (data.get("stage") or {}).get("name"), "archived": bool(r.get("archived_at")),
            "created": r.get("created_at"), "stageEntered": r.get("stage_entered_at"), "entryMethod": r.get("source"),
            "roles": roles, "managers": len(owners.get("managers") or []), "assistants": len(owners.get("vas") or []),
            "marketing": labels, "tracking": [k for k in TRACKING if present(source.get(k) or data.get(k))],
            "landing": any(present(source.get(k) or data.get(k)) for k in ("landing_page", "referrer", "page_url")),
            "moneyFields": [k for k in MONEY if present(r.get(k))], "offerDate": r.get("offer_amount_at"),
            "contractDate": r.get("contract_date"), "closingDate": r.get("closing_date"), "exit": r.get("offer_type"),
            "address": bool(r.get("property_line1")), "state": r.get("property_state"), "custom": custom,
            "email": bool(data.get("email")), "phone": phone_counts(data.get("phones") or [], "e164", "is_primary", "sms_capable"),
            "hasComps": bool(r.get("comps")), "hasChecklistValues": bool(r.get("tc_checklist"))}


def listing(fetch, kind, since=None):
    rows, cursors = {}, set()
    args = {"limit": 100}
    if kind == "leads":
        args["archived"] = "any"
    if since:
        args["updated_since"] = since
    pages = 0
    while True:
        result = fetch("leo_" + kind + "_list", args)
        pages += 1
        for row in result[kind]:
            UUID(row["id"])
            rows[row["id"]] = row
        cursor = result.get("next_cursor")
        if not cursor:
            return rows, pages
        if cursor in cursors:
            raise ValueError("Repeated inventory pagination cursor")
        cursors.add(cursor)
        args["cursor"] = cursor


def paced_reader(fetch, work):
    rate_file = work / "portfolio-read-window"
    def wait_for_slot():
        while True:
            with rate_file.open("a+") as clock:
                fcntl.flock(clock, fcntl.LOCK_EX)
                clock.seek(0)
                next_start = float(clock.read() or 0)
                delay = next_start - time.time()
                if delay <= 0:
                    clock.seek(0)
                    clock.truncate()
                    clock.write(str(time.time() + 1.3))
                    return
            time.sleep(delay)

    def get(name, args):
        for attempt in range(10):
            wait_for_slot()
            try:
                return fetch(name, args)
            except ReadRateLimit as exc:
                if attempt == 9:
                    raise
                with rate_file.open("a+") as clock:
                    fcntl.flock(clock, fcntl.LOCK_EX)
                    clock.seek(0)
                    after = max(float(clock.read() or 0), time.time() + max(1, exc.seconds) + 1)
                    clock.seek(0)
                    clock.truncate()
                    clock.write(str(after))
        raise RuntimeError("Leo remained unavailable")
    return get


@contextmanager
def inventory_reader(work):
    """Repeat an interrupted read on a fresh session. No business write is in this reader's allowlist."""
    with ExitStack() as sessions:
        fetch = None
        def request(name, args):
            nonlocal fetch
            for attempt in range(4):
                try:
                    if fetch is None:
                        fetch = sessions.enter_context(reader(portfolio=True))
                    return fetch(name, args)
                except (TimeoutError, BrokenPipeError, RuntimeError) as exc:
                    if isinstance(exc, (ReadRateLimit, ProfileNotFound)):
                        raise
                    transport = isinstance(exc, (TimeoutError, BrokenPipeError)) or str(exc).startswith("Local connector") or "local connector closed" in str(exc)
                    if not transport or attempt == 3:
                        raise
                    sessions.close()
                    fetch = None
                    time.sleep(min(8, 2 ** attempt))
        yield paced_reader(request, work)


def capture(kind, target, work, fetch):
    work.mkdir(exist_ok=True, parents=True, mode=0o700)
    ledger = work / (target.name + ".progress.jsonl")
    marker = work / (target.name + ".start.json")
    if marker.exists():
        identity = json.loads(marker.read_text())
        if identity["kind"] != kind or identity["target"] != str(target):
            raise ValueError("Progress belongs to a different inventory")
    else:
        identity = {"kind": kind, "target": str(target), "started": stamp()}
        atomic(marker, json.dumps(identity))
    cached = {}
    if ledger.is_file():
        with ledger.open("rb+") as restored:
            valid = 0
            for line in restored:
                if not line.endswith(b"\n"):
                    restored.truncate(valid)
                    break
                item = json.loads(line)
                cached[item["id"]] = item
                valid += len(line)

    profile = deal_profile if kind == "leads" else contact_profile
    read_name = "leo_lead_get" if kind == "leads" else "leo_contact_get"
    read_since = identity["started"]
    initial, first_pages = listing(fetch, kind)
    visits = 0
    def fill(rows, handle, force=False):
        nonlocal visits
        for key, summary in rows.items():
            if not force and key in cached and cached[key]["update"] == summary.get("updatedAt"):
                continue
            try:
                item = profile(fetch(read_name, {"id": key}), summary)
            except ProfileNotFound:
                if kind != "leads" or not summary.get("archivedAt"):
                    raise
                item = {"id": key, "archived": True, "board": summary.get("boardName"),
                        "stage": summary.get("stageName"), "status": "Archived profile unavailable"}
            item["update"] = summary.get("updatedAt")
            item["read"] = stamp()
            handle.write(json.dumps(item, separators=(",", ":")) + "\n")
            handle.flush()
            visits += 1
            cached[key] = item
            if visits % 250 == 0:
                os.fsync(handle.fileno())
                print(f"{kind}: {visits} individual profiles read", flush=True)

    with ledger.open("a") as out:
        fill(initial, out)
        final_start = stamp()
        final, final_pages = listing(fetch, kind)
        fill(final, out)
        present_ids = set(final)
        changed_counts = []
        for attempt in range(6):
            next_window = stamp()
            changed, _ = listing(fetch, kind, read_since)
            changed_counts.append(len(changed))
            for key in changed:
                present_ids.add(key)
            # A change to a detail or a linked profile can surface without a different list timestamp.
            fill(changed, out, force=True)
            if not changed:
                break
            read_since = next_window
        else:
            raise RuntimeError("Profiles continued changing during reconciliation. The saved progress can resume.")
        os.fsync(out.fileno())
    if present_ids - cached.keys():
        raise ValueError("The inventory is missing an individual profile")
    result = {"schema": 1, "kind": kind, "started": identity["started"], "ended": stamp(),
              "lastFullListStarted": final_start, "firstPages": first_pages, "lastPages": final_pages,
              "changedPerPass": changed_counts, "profiles": [cached[k] for k in sorted(present_ids)]}
    if target.exists():
        raise ValueError("Choose a new output for a fresh census")
    atomic(target, json.dumps(result, separators=(",", ":")) + "\n")
    print(f"{kind}: published {len(present_ids)} verified profiles", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("leads", "contacts"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--private-work", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    args.private_work.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (args.private_work / (args.output.name + ".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.output.exists():
            parser.error("Use a new output for each dated inventory")
        with reader(portfolio=True) as fetch:
            capture(args.kind, args.output.resolve(), args.private_work, paced_reader(fetch, args.private_work))


if __name__ == "__main__":
    main()
