"""Refresh the independent Nucleus training handoffs in n8n and Obsidian."""
import argparse
from datetime import date, datetime, timedelta, timezone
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


def audit_packet(system, batch):
    candidates=sorted((system/"audits").glob("import-fields-*.json"),key=lambda p:p.stat().st_mtime_ns)
    if not candidates:raise ValueError("Run the Nucleus import field audit before publishing its report")
    audit=read_json(candidates[-1])
    lineage=read_json(system/"source-archive/lineage.json")
    packet = {"batch":batch,"prepared":utc(),"sourceImport":read_json(system/"import-receipt.json")["checked"],
            "imported":read_json(system/"import-receipt.json")["checked"],"summary":audit["summary"],
            "checked":audit["checked"],"driveAt":lineage["drive"]["exported_at"],"lineageAt":lineage["checked"],
            "driveRows":sum(x["matched_rows"] for x in lineage["drive"]["tables"].values()),
            "trainingFiles":len(lineage["training"]["files"]),
            "relationships":[{k:r[k] for k in ("entity","field","parent","unmatched","references")}
                             for r in audit["reference_coverage"] if r["unmatched"]],
            "tables":[{"name":name,**{k:row[k] for k in ("export_rows","independent_rows","missing_count","rows_with_field_differences")}}
                      for name,row in sorted(audit["tables"].items())]}
    with sqlite3.connect((system/"nucleus.sqlite").as_uri()+"?mode=ro",uri=True) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='source_sync_runs'").fetchone():
            capture=db.execute("SELECT captured,snapshot FROM source_sync_runs ORDER BY captured DESC LIMIT 1").fetchone()
            if capture:
                captured,snapshot=capture
                packet["production"]={"captured":captured}
                proof=system/"audits"/("production-check-"+snapshot+".json")
                if proof.is_file():
                    verified=read_json(proof)
                    if (verified["captured_at"],verified["snapshot"])!=(captured,snapshot):
                        raise ValueError("Source export and production verification receipt differ")
                    packet["production"].update(checked=verified["checked"],changes=verified["changes"],ads=verified.get("ads"),
                        summary={k:verified["summary"][k] for k in ("tables","source_rows","fields",
                                "missing_rows","additional_rows","different_rows")})
    full_exports=[read_json(p) for p in (system/"audits").glob("drive-library-*.json")]
    if full_exports:
        full=max(full_exports,key=lambda r:r["exported_at"])
        packet.update(driveAt=full["exported_at"],driveRows=sum(t["matched_rows"] for t in full["tables"].values()),
                      driveUnlinked=full.get("unlinked_snippets"))
    for name,fields in (("drive-procedures",("checked","files","counts","extras","driveSnapshot")),
                        ("formatted-procedures",("checked","files","title_matches","embedded_files","all_spans_present","spans","matched"))):
        saved=sorted((system/"audits").glob(name+"-*.json"),key=lambda f:f.stat().st_mtime_ns)
        if saved:
            report=read_json(saved[-1])
            packet[name]={field:report[field] for field in fields}
    with sqlite3.connect((system/"nucleus.sqlite").as_uri()+"?mode=ro",uri=True) as db:
        db.execute("BEGIN")
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "ads_inbox" in tables:
            queue=dict(db.execute("SELECT status,count(*) FROM ads_inbox GROUP BY status"))
            last=db.execute("SELECT max(completed_at) FROM ads_inbox WHERE status='completed'").fetchone()[0]
            attention=[dict(receipt=r[0],state=r[1],attempts=r[2],received=r[3]) for r in db.execute(
                "SELECT id,status,attempts,received_at FROM ads_inbox WHERE status!='completed' ORDER BY received_at LIMIT 20")]
            delivery={"queue":queue,"lastCompleted":last,"attention":attention}
            if "ads_daily_coverage" in tables:
                current=db.execute("SELECT day,result FROM ads_daily_coverage ORDER BY day DESC LIMIT 1").fetchone()
                if current:
                    delivery["latest"]={"day":current[0],"performance":current[1]}
            if "ads_delivery_parts" in tables:
                delivery["partialDays"]=db.execute("""SELECT count(*) FROM
                    (SELECT run_id FROM ads_delivery_parts GROUP BY run_id HAVING count(*)<max(total))""").fetchone()[0]
            packet["adsDelivery"]=delivery
        if "geo_snapshot_receipts" in tables:
            date_field="json_extract(body,'$.date')"
            latest=db.execute("SELECT max("+date_field+") FROM records WHERE entity='LocationMetric'").fetchone()[0]
            if latest:
                end=date.fromisoformat(latest)
                periods=[]
                for days in (7,30,90):
                    start=(end-timedelta(days=days-1)).isoformat()
                    counts=dict(db.execute("SELECT entity,count(*) FROM records WHERE entity IN ('LocationMetric','LocationConversion','TargetingChange') AND "+date_field+" BETWEEN ? AND ? GROUP BY entity",(start,latest)))
                    periods.append({"days":days,"from":start,"performance":counts.get("LocationMetric",0),
                                    "conversions":counts.get("LocationConversion",0),"changes":counts.get("TargetingChange",0)})
                packet["geoPeriods"]={"through":latest,"periods":periods}
    proof=system/"audits/ads-sender-20261129.json"
    if proof.is_file():
        source=read_json(proof)
        packet["adsSourceScript"]={key:source[key] for key in ("observedOn","sourceSchedule","lastRunLabel","sourceResult")}
    return packet


def refresh(system, origin, mode="training"):
    batch = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    data = training_packet(system.resolve(), batch, origin) if mode=="training" else audit_packet(system.resolve(),batch)
    if mode=="sourceaudit" and "geoPeriods" in data:
        data["geoPeriods"]["url"]=origin.rstrip("/")+"/locations"
    save_json(EXCHANGE / "input" / (mode+".json"), data)
    dest = vault() / "FHB Operations/Reports"
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    (EXCHANGE / "out").mkdir(mode=0o700, parents=True, exist_ok=True)
    report = render([mode], batch, dest)
    save_json(STATE / "receipts" / (batch + ".json"), {"run": batch, "time": data["prepared"],
              "action": mode, "source": "Independent Nucleus", "source_import": data["sourceImport"],
              "reports": {mode: report[mode]}})
    from flows import FLOWS
    return dest / (FLOWS[mode][2]+".md")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--system", type=Path, default=Path(os.environ.get("FHB_NUCLEUS_SYSTEM", DEFAULT)))
    parser.add_argument("--origin", default=os.environ.get("FHB_NUCLEUS_ORIGIN", "http://127.0.0.1:5797"))
    parser.add_argument("--report",choices=("training","sourceaudit"),default="training")
    args = parser.parse_args()
    with lock():
        print(refresh(args.system, args.origin,args.report))
