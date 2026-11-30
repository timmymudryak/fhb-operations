"""Read the full Leo note register and retain the migration fields needed to interpret current boards."""
import argparse
import hashlib
import json
import os
from pathlib import Path

from portfolio_census import inventory_reader, stamp
from paths import atomic

FIELDS = {"Id": "originalId", "Seller Id": "sellerId", "Sub-Pipeline": "pipeline", "Group": "group",
          "Created Type": "entry", "Action Assignee": "assignee", "Action Status": "actionStatus",
          "Action Event": "event", "Date of Last Touch": "touch", "Lost Date": "lostDate",
          "Date Qualified": "qualified", "Date of 1st Appointment": "appointment", "Touches": "touches",
          "Contacted Type": "contacted", "Resurfaced Count": "resurfaced"}


def project(note):
    body = note.get("body") or ""
    fields = {}
    marker = "[Previous CRM fields]"
    if marker in body:
        appendix = body.split(marker, 1)[1]
        for row in appendix.splitlines():
            label, separator, value = row.partition(":")
            if separator and label.strip() in FIELDS and value.strip():
                key = FIELDS[label.strip()]
                # Keep original identifiers and short structured source labels only.
                fields[key] = value.strip()[:220]
    return {"id": note["id"], "deal": note.get("leadId"), "kind": note.get("kind"),
            "created": note.get("createdAt"), "edited": note.get("editedAt"), "pinned": note.get("pinned"),
            "hash": hashlib.sha256(body.encode()).hexdigest(), "hasMarker": marker in body, "legacy": fields}


def pages(fetch, since=None):
    rows = {}
    cursors = set()
    params = {"limit": 40}
    if since:
        params["updated_since"] = since
    page_count = 0
    while True:
        try:
            batch = fetch("leo_notes_list", params)
        except json.JSONDecodeError:
            if params["limit"] == 1:
                raise
            params["limit"] = max(1, params["limit"] // 2)
            continue
        page_count += 1
        for note in batch["notes"]:
            row = project(note)
            if row["id"] in rows and rows[row["id"]] != row:
                raise RuntimeError("A note changed inside a page run; repeat the fixed check")
            rows[row["id"]] = row
        cursor = batch.get("next_cursor")
        if not cursor:
            return rows, page_count
        if cursor in cursors:
            raise ValueError("A note pagination cursor repeated")
        cursors.add(cursor)
        params["cursor"] = cursor


def capture(fetch):
    started = stamp()
    first, pages_first = pages(fetch)
    since = started
    counts = []
    stable = False
    # A second complete inventory detects removals, regardless of edit time.
    final, page_count = pages(fetch)
    for attempt in range(5):
        next_since = stamp()
        delta, _ = pages(fetch, since)
        counts.append(len(delta))
        final.update(delta)
        if not delta:
            stable = True
            break
        since = next_since
    if not stable:
        raise ValueError("The note inventory kept changing")
    return {"schema": 1, "started": started, "ended": stamp(), "firstPages": pages_first, "finalPages": page_count,
            "firstCount": len(first), "changedBetweenFullReads": len({k for k in first.keys() | final.keys() if first.get(k) != final.get(k)}),
            "finalChanges": counts, "rows": [final[k] for k in sorted(final)]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--private-work", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    if args.output.exists():
        parser.error("Use a new inventory output")
    args.private_work.mkdir(exist_ok=True, mode=0o700, parents=True)
    with inventory_reader(args.private_work) as call:
        result = capture(call)
    atomic(args.output, json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(len(result["rows"]), "source notes verified across two complete reads.")
