"""Refresh the independent Nucleus training handoffs in n8n and Obsidian."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import uuid

from paths import EXCHANGE, STATE, vault
from run import lock, read_json, render, save_json, utc

DEFAULT = Path.home() / "Library/Application Support/FHB Nucleus"

# Project only the fields used by the workflow. Private coaching, quiz answers,
# sign-in details and recording URLs stay in Nucleus.
FIELDS = {
    "User": ("id", "full_name", "status_pending_deletion"),
    "RepOnboarding": ("id", "rep_id", "rep_name", "manager_id", "program_status", "current_stage",
                      "program_version", "legacy_onboarding", "is_sample"),
    "OnboardingAssignment": ("id", "rep_onboarding_id", "rep_id", "task_id", "task_title", "stage",
                             "responsible_person", "completion_type", "is_required", "prerequisite_task_ids",
                             "status", "order", "submitted_date", "program_version", "is_sample"),
    "QuizAttempt": ("rep_id", "task_id", "passed", "is_sample"),
    "ScriptSelection": ("script_doc_id", "approved_variant", "is_sample"),
}


def training_packet(system, batch, origin):
    curriculum = read_json(system / "server/training-program.json")
    if not curriculum["tasks"] or not curriculum["quizTaskIds"]:
        raise ValueError("The original curriculum or its knowledge-check rules are missing")
    receipt = read_json(system / "import-receipt.json")
    with sqlite3.connect((system / "nucleus.sqlite").as_uri() + "?mode=ro", uri=True) as db:
        db.execute("BEGIN")
        records = {}
        for entity, fields in FIELDS.items():
            rows = db.execute("SELECT body FROM records WHERE entity=? ORDER BY id", (entity,))
            records[entity] = [{key: record.get(key) for key in fields} for raw, in rows
                               if not (record := json.loads(raw)).get("is_sample")]
        placeholders = ",".join("?" for _ in FIELDS)
        change = db.execute("SELECT MAX(at) FROM changes WHERE entity IN (" + placeholders + ")", tuple(FIELDS)).fetchone()[0]
    return {"batch": batch, "prepared": utc(), "sourceImport": receipt["checked"], "lastEdit": change,
            "origin": origin.rstrip("/"), "program": curriculum, "records": records}


def refresh(system, origin):
    batch = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    data = training_packet(system.resolve(), batch, origin)
    save_json(EXCHANGE / "input/training.json", data)
    dest = vault() / "FHB Operations/Reports"
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    (EXCHANGE / "out").mkdir(mode=0o700, parents=True, exist_ok=True)
    report = render(["training"], batch, dest)
    save_json(STATE / "receipts" / (batch + ".json"), {"run": batch, "time": data["prepared"],
              "action": "training", "source": "Independent Nucleus", "source_import": data["sourceImport"],
              "reports": {"training": report["training"]}})
    return dest / "Training handoffs.md"


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--system", type=Path, default=Path(os.environ.get("FHB_NUCLEUS_SYSTEM", DEFAULT)))
    parser.add_argument("--origin", default=os.environ.get("FHB_NUCLEUS_ORIGIN", "http://127.0.0.1:5797"))
    args = parser.parse_args()
    with lock():
        print(refresh(args.system, args.origin))
