"""Verify the restored training resource routes against source rows and the enrolled rep's view."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nucleus"))
from manage import issue
from verify_install import Session

TABLE_FIELDS = {
    "Document": ("title", "slug", "department", "status", "last_reviewed", "version"),
    "ChangeLog": ("action", "document_id", "document_title", "created_date"),
    "OnboardingAssignment": ("rep_id", "manager_id", "responsible_person", "task_id", "task_title", "resource_doc_id", "status", "feedback"),
}


def source_rows(db, folder, entity):
    path = folder / (entity + "_export.csv")
    rows = {r["id"]: r for (body,) in db.execute("select body from records where entity=?", (entity,))
            for r in (json.loads(body),)}
    with path.open(encoding="utf-8-sig", newline="") as source:
        original = {r["id"]: r for r in csv.DictReader(source)}
    if rows.keys() != original.keys():
        raise ValueError(f"The {entity} population differs from the accepted source export")
    for key, row in rows.items():
        for field in TABLE_FIELDS[entity]:
            value = row.get(field)
            normalized = "" if value is None else str(value)
            if normalized != original[key].get(field, ""):
                raise ValueError(f"The source {entity} field {field} has changed")
    return rows, hashlib.sha256(path.read_bytes()).hexdigest()


def study(system, production, origin, node):
    with sqlite3.connect((system / "nucleus.sqlite").resolve().as_uri() + "?mode=ro", uri=True) as db:
        prepared = {table: source_rows(db, production, table) for table in TABLE_FIELDS}
        users = {u["id"]: u for (raw,) in db.execute("select body from records where entity='User'") for u in (json.loads(raw),)}
    docs, logs, assignments = [prepared[t][0] for t in TABLE_FIELDS]
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    lib = system / "build-source/src/lib/bibleStructure.js"
    ui = system / "build-source/src/components/onboarding/TaskItem.jsx"
    route = re.search(r'assignment\.resource_doc_id === "([a-z0-9]+)" \? "/onboarding/rep-access"', ui.read_text())
    if not route or "TASK_TO_SECTION[assignment.task_id]" not in ui.read_text():
        raise ValueError("The installed training link rule requires a new reading")
    # Read the actual curriculum mapping used by the installed interface.
    js = "const m=await import(process.argv[1]);console.log(JSON.stringify(m.BIBLE_CHAPTERS));"
    chapters = json.loads(subprocess.check_output([node, "--input-type=module", "-e", js, lib.as_uri()], text=True))
    enrolled = {r["rep_id"] for r in assignments.values()}
    visible_by_user = {}
    for user in enrolled | {r["manager_id"] for r in assignments.values()}:
        session = Session(origin)
        session.call("/local/exchange", {"ticket": issue(system, users[user]["email"])})
        found = session.entity("Document", "list", "-updated_date", 500)
        if len(found) >= 500:
            raise ValueError("The visible resource lookup hit the interface's document limit")
        visible_by_user[user] = {r["id"]: r for r in found}
    by_task = {}
    by_slug = {r["slug"]: r for r in docs.values()}
    curriculum = []
    for ch in chapters:
        for s in ch.get("sections", []):
            if not s.get("docSlug"):
                continue
            slug = s["docSlug"]
            target = by_slug.get(slug)
            curriculum.append({"chapter": ch["slug"], "section": s["slug"], "doc": target and target["id"],
                               "contentPresent": bool(target and target.get("body")),
                               "visibleToAllEnrolled": all(target and target["id"] in rows for rows in (visible_by_user[key] for key in enrolled))})
            for task in s.get("taskIds", []):
                by_task[task] = target
    enrollments = []
    for record in assignments.values():
        source_id = record.get("resource_doc_id")
        original = docs.get(source_id)
        target = original
        if not source_id:
            destination = "No procedure link"
        elif source_id == route[1]:
            destination = "Replacement access playbook"
        elif record["task_id"] in by_task:
            destination = "Training guide chapter"
            target = by_task[record["task_id"]]
        else:
            destination = "Procedure page"
        documented_retirement = record["status"] == "Blocked" and (record.get("feedback") or "").strip().startswith("Retired:")
        who = record["responsible_person"]
        if who not in ("rep", "manager"):
            raise ValueError("Unknown assignment role requires a distinct access check")
        owner = record["rep_id"] if who == "rep" else record["manager_id"]
        enrollments.append({"id": record["id"], "task": record["task_id"], "status": record["status"],
                            "storedDocument": source_id, "storedStatus": original and original["status"],
                            "destination": destination, "actualDocument": target and target["id"],
                            "responsible": who, "visible": bool(target and target["id"] in visible_by_user[record["rep_id"]]),
                            "ownerCanReadDocument": bool(target and target["id"] in visible_by_user[owner]),
                            "retiredInFeedback": documented_retirement})
    log_review = [dict(document=r["document_id"], title=r["document_title"], at=r["created_date"])
                  for r in logs.values() if r["action"] == "reviewed"]
    guidance_path = ROOT / "sources/sop-passage-review.json"
    rules = json.loads(guidance_path.read_text())
    if any(docs[r["id"]]["status"] != r["status"] for r in rules):
        raise ValueError("A current guidance row refers to an obsolete source publication state")
    return {"schema": 1, "read": at, "sourceHashes": {e: v[1] for e, v in prepared.items()},
            "documents": [{k: r.get(k) for k in ("id", "title", "department", "status", "last_reviewed")} for r in docs.values()],
            "reviewEvents": log_review, "assignmentCount": len(assignments), "assignments": enrollments,
            "guide": curriculum, "chapterCount": len(chapters), "eligibleRepsChecked": len(enrolled),
            "guideSha": hashlib.sha256(lib.read_bytes()).hexdigest(), "ruleSha": hashlib.sha256(guidance_path.read_bytes()).hexdigest(),
            "rules": [{"id": r["id"], "status": r["status"], "kind": r["interpretation"],
                       "flag": r["flag"], "lines": r["lines"]} for r in rules]}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("system", type=Path)
    ap.add_argument("production_tables", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--node", default="node")
    ap.add_argument("--origin", default="http://127.0.0.1:5797", choices=("http://127.0.0.1:5797",))
    a = ap.parse_args()
    os.umask(0o077)
    if a.output.exists():
        ap.error("Use a new evidence file")
    result = study(a.system, a.production_tables, a.origin, a.node)
    with a.output.open("x") as file:
        json.dump(result, file, ensure_ascii=False, separators=(",", ":"))
    print(len(result["documents"]), "source procedures and", len(result["assignments"]), "existing assignment routes checked")
