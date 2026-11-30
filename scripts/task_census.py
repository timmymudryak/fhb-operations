"""Reconcile the existing task register to Leo's separate open and completed lists."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path

from portfolio_census import inventory_reader, stamp
from paths import atomic


def listing(fetch, status):
    result, seen = {}, set()
    args = {"status": status, "limit": 80}
    while True:
        try:
            page = fetch("leo_tasks_list", args)
        except json.JSONDecodeError:
            if args["limit"] <= 1:
                raise
            args["limit"] = max(1, args["limit"] // 2)
            continue
        for r in page["tasks"]:
            if r["id"] in result:
                raise RuntimeError("A task appeared twice in the same list")
            result[r["id"]] = r
        token = page.get("next_cursor")
        if not token:
            return result
        if token in seen:
            raise ValueError("Repeated task cursor")
        args["cursor"] = token
        seen.add(token)


def capture(fetch):
    started = stamp()
    for attempt in range(3):
        combined = listing(fetch, "any")
        opened = listing(fetch, "open")
        finished = listing(fetch, "done")
        ended = stamp()
        if opened.keys() & finished.keys() or (opened | finished) != combined:
            continue
        if any(r.get("completed_at") for r in opened.values()) or not all(r.get("completed_at") for r in finished.values()):
            raise ValueError("The native task status disagrees with its completion field")
        return {"schema": 1, "started": started, "ended": ended, "passes": attempt + 1,
                "openCount": len(opened), "doneCount": len(finished), "rows": [combined[k] for k in sorted(combined)]}
    raise ValueError("The task lists changed during reconciliation")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("output", type=Path)
    ap.add_argument("--private-work", type=Path, required=True)
    a = ap.parse_args()
    os.umask(0o077)
    if a.output.exists():
        ap.error("Provide a fresh task inventory filename")
    with inventory_reader(a.private_work) as fetch:
        packet = capture(fetch)
    atomic(a.output, json.dumps(packet, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(packet["openCount"], "open and", packet["doneCount"], "completed tasks reconciled to the full source list.")
