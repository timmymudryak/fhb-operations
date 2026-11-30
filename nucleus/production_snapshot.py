"""Retain the source files behind an accepted production import and verify them after recovery."""
import argparse
from collections import Counter
import csv
import json
import os
from pathlib import Path
import sqlite3

from audit_source import compare, source_files
from knowledge import atomic
from lineage import write_export_bundle
from migrate_assets import sha
from reconcile_exports import fingerprint


def ads_delivery(folder):
    path = folder / "AppSetting_export.csv"
    if not path.exists():
        return None
    with path.open(encoding="utf-8-sig",newline="") as file:
        raw = next((r["value"] for r in csv.DictReader(file) if r["key"] == "ads_ingest_status"), None)
    if not raw:
        return None
    try:
        report = json.loads(raw)
    except (TypeError, ValueError):
        return {"state":"Unreadable receipt"}
    if not isinstance(report,dict) or not isinstance(report.get("queries"),dict):
        return {"state":"Incomplete receipt"}
    queries = {}
    for name in ("countyPerformance","countyConversions","targeting","conversionActions","geoTargets","changeEvents"):
        item = report["queries"].get(name)
        item = item if isinstance(item,dict) else {}
        ok = item.get("ok")
        rows = item.get("rows")
        queries[name] = {"ok":ok if type(ok) is bool else None,
                         "rows":rows if type(rows) is int and rows >= 0 else None}
        # Keep account details and upstream error text out of the operating report.
        if name == "changeEvents" and ok is False and "change_event.change_date_time" in str(item.get("error","")):
            queries[name]["reason"] = "Google Ads rejected the change-event date range."
    return {"state":"Recorded","report_date":report.get("reportDate"),"received":report.get("receivedAt"),
            "last_data_date":report.get("lastDataDate"),"queries":queries}


def accepted(system):
    db_path = (system / "nucleus.sqlite").as_uri() + "?mode=ro"
    with sqlite3.connect(db_path, uri=True) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='source_sync_runs'").fetchone():
            return None
        row = db.execute("""SELECT r.captured, r.snapshot, p.receipt FROM source_sync_runs r
            LEFT JOIN source_sync_receipts p ON p.snapshot=r.snapshot
            ORDER BY r.captured DESC, p.rowid DESC LIMIT 1""").fetchone()
    if not row:
        return None
    if not row[2]:
        raise ValueError("The accepted source capture has no reconciliation receipt")
    receipt = json.loads(row[2])
    if not receipt["applied"] or (receipt["captured_at"], receipt["snapshot"]) != row[:2]:
        raise ValueError("The accepted source capture disagrees with its receipt")
    return receipt


def verify(system, exports=None):
    receipt = accepted(system)
    if receipt is None:
        if exports is not None:
            raise ValueError("Reconcile and accept the production export before retaining it")
        return None
    counts = {name: record["source_rows"] for name, record in receipt["tables"].items()}
    archive = system / "source-archive" / ("production-" + receipt["snapshot"] + ".zip")

    def check_identity(hashes):
        if fingerprint([receipt["captured_at"], counts, hashes]) != receipt["snapshot"]:
            raise ValueError("These exports differ from the accepted production capture")

    if exports is not None:
        hashes = {e: sha(exports / (e + "_export.csv")) for e in counts}
        check_identity(hashes)
        write_export_bundle(exports, archive, hashes)

    with source_files(archive) as (folder, register):
        if set(register) != {name + "_export.csv" for name in counts}:
            raise ValueError("The production archive has a different table inventory")
        check_identity({e: register[e + "_export.csv"]["original"] for e in counts})
        current = compare(system, folder)
        ads = ads_delivery(folder)
    if counts != {e: row["export_rows"] for e, row in current["tables"].items()}:
        raise ValueError("The archived export row counts differ from the production census")
    changes = {}
    for action in receipt["actions"]:
        changes.setdefault(action["entity"], Counter())[action["action"]] += 1
    return {"checked": current["checked"], "captured_at": receipt["captured_at"],
            "snapshot": receipt["snapshot"], "plan": receipt["plan"], "archive_sha256": sha(archive),
            "summary": current["summary"], "changes": changes, "tables": current["tables"], "ads":ads}


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--system", required=True, type=Path)
    parser.add_argument("--exports", type=Path, help="Retain the exact files used in the accepted reconciliation")
    args = parser.parse_args()
    system = args.system.resolve()
    result = verify(system, args.exports)
    if result is None:
        parser.error("No later production capture has been accepted on this installation")
    name = "production-check-" + result["snapshot"] + ".json"
    atomic(system / "audits" / name, json.dumps(result, sort_keys=True, indent=2) + "\n")
    print(json.dumps({k: result["summary"][k] for k in
                      ("tables", "source_rows", "fields", "missing_rows", "additional_rows", "different_rows")}))
