"""Compare later complete Base44 exports with the original import and independently edited records."""
import argparse
from collections import Counter
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile

from audit_source import LINKS, MAPS, SENSITIVE_SETTING, source_files
from import_data import typed
from knowledge import atomic
from migrate_assets import sha


def canonical(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False)


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def moment(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not parsed.tzinfo:
        raise ValueError("The capture time needs its UTC offset")
    return parsed.astimezone(timezone.utc)


def read_rows(path, entity, schema):
    with path.open(encoding="utf-8-sig", newline="") as src:
        reader = csv.DictReader(src)
        if reader.fieldnames and ("id" not in reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames)):
            raise ValueError("Invalid export headings in " + entity)
        for row in reader:
            if not row.get("id") or None in row or None in row.values():
                raise ValueError("Incomplete row in " + entity)
            if entity == "AppSetting" and SENSITIVE_SETTING.search(row.get("key", "")):
                row["value"] = ""
            data = {k: typed(v, k, schema) for k, v in row.items()}
            yield row["id"], canonical(data)


def stage_table(work, original, incoming, entity, schema, expected, old_count):
    work.execute("DELETE FROM comparison")
    for label, file, count in (("baseline", original, old_count), ("incoming", incoming, expected)):
        total = 0
        for key, body in read_rows(file, entity, schema):
            if label == "baseline":
                work.execute("INSERT INTO comparison(id,baseline) VALUES(?,?)", (key,body))
            else:
                result = work.execute("""INSERT INTO comparison(id,incoming) VALUES(?,?)
                    ON CONFLICT(id) DO UPDATE SET incoming=excluded.incoming WHERE comparison.incoming IS NULL""", (key,body))
                if result.rowcount != 1:
                    raise ValueError("Repeated record identity in " + entity)
            total += 1
        if total != count:
            raise ValueError(f"{entity} {label} has {total} records, expected {count}")


def verify_dependencies(db, entity, changed, proposed, additions, system):
    """A child needs a current or already validated incoming parent and a recoverable media file."""
    for name, parent in LINKS.get(entity, {}).items():
        value = proposed.get(name)
        if name in changed and value and (parent,value) not in additions:
            if not db.execute("SELECT 1 FROM records WHERE entity=? AND id=?", (parent,value)).fetchone():
                return "Reference needs review", [name]
    if entity == "RecordedCall" and "file_uri" in changed:
        media = db.execute("SELECT disk_key,byte_count FROM media WHERE uri=?", (proposed.get("file_uri"),)).fetchone()
        if media:
            key, size = media
            f = system / "media" / key
            if Path(key).name == key and f.is_file() and not f.is_symlink() and f.stat().st_size == size:
                return None
        return "Recording needs recovery", ["file_uri"]
    return None


def compare_record(base, incoming, live, entity):
    if incoming is None:
        return "Source removal needs review", [], None
    if entity == "AppSetting" and any(r and (r.get("key") in MAPS or SENSITIVE_SETTING.search(str(r.get("key","")))) for r in (base,incoming)):
        return "Integration setting needs review", ["key","value"], None
    if entity == "RepOnboarding" and (base or {}).get("manager_id") != incoming.get("manager_id"):
        return "Manager access needs review", ["manager_id"], None
    if base is None:
        if live is None:
            return "Create", sorted(incoming), incoming
        if all(k in live and live[k] == v for k,v in incoming.items()):
            return "Already matches", [], None
        return "New identity overlaps a local record", [], None
    if live is None:
        return "Local removal needs review", [], None
    if set(incoming) != set(base):
        return "Export fields changed", sorted(set(incoming) ^ set(base)), None
    changes = sorted(k for k in base if base[k] != incoming[k])
    if not changes:
        return "Unchanged", [], None
    result = dict(live)
    conflicts = []
    for field in changes:
        if live.get(field) == incoming[field]:
            continue
        if field in live and live[field] == base[field]:
            result[field] = incoming[field]
        elif field == "updated_date":
            try:
                if moment(incoming[field]) > moment(live[field]):
                    result[field] = incoming[field]
            except (TypeError, ValueError, AttributeError):
                conflicts.append(field)
        else:
            conflicts.append(field)
    if conflicts:
        return "Both systems changed the same field", conflicts, None
    return ("Update", changes, result) if result != live else ("Already matches", changes, None)


def synchronize(system, exports, counts, captured, apply=None):
    captured = moment(captured).isoformat()
    baseline_zip = system / "source-archive/original-business-exports.zip"
    live_file = system / "nucleus.sqlite"
    mode = "rw" if apply else "ro"
    with source_files(baseline_zip) as (originals, register), tempfile.TemporaryDirectory() as tmp, \
            sqlite3.connect(Path(tmp) / "compare.sqlite") as work, \
            sqlite3.connect(live_file.as_uri() + "?mode=" + mode, uri=True, timeout=45) as db:
        db.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
        tables = {name:(int(n),source) for name,n,source in db.execute("SELECT * FROM imports WHERE entity!='User'")}
        leaves = {e+"_export.csv" for e in tables}
        if set(counts) != set(tables) or any(type(v) is not int or v<0 for v in counts.values()):
            raise ValueError("A separate source count is required for every business table")
        if {p.name for p in exports.glob("*_export*.csv")} != leaves or set(register) != leaves:
            raise ValueError("The source files do not match the complete table inventory")
        schemas = {k:json.loads(v) for k,v in db.execute("SELECT entity,body FROM schemas")}
        existing_tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        has_history = "source_sync_rows" in existing_tables
        hashes = {e:sha(exports / (e+"_export.csv")) for e in tables}
        snapshot = fingerprint([captured,counts,hashes])
        if moment(captured) > datetime.now(timezone.utc) + timedelta(minutes=5):
            raise ValueError("The source capture time is in the future")
        if moment(captured) < moment(json.loads((system/"import-receipt.json").read_text())["checked"]):
            raise ValueError("The export predates the initial production import")
        if has_history:
            last = db.execute("SELECT captured,snapshot FROM source_sync_runs ORDER BY captured DESC LIMIT 1").fetchone()
            if last and (captured < last[0] or (captured == last[0] and snapshot != last[1])):
                raise ValueError("The selected export predates or conflicts with the last accepted source capture")
            if apply and "source_sync_receipts" in existing_tables:
                saved = db.execute("SELECT receipt FROM source_sync_receipts WHERE plan=? AND snapshot=?", (apply,snapshot)).fetchone()
                if saved:
                    return {**json.loads(saved[0]), "already_applied":True}
        work.execute("CREATE TABLE comparison(id TEXT PRIMARY KEY,baseline TEXT,incoming TEXT)")
        actions, counts_by_table, additions = [], {}, set()
        changes_to_save = []
        # Parents appear first for newly arriving documents, call groups and onboarding paths.
        parent_order = ("Document","RecordedCallLead","RepOnboarding","RecordedCall","OnboardingAssignment")
        order = [e for e in parent_order if e in tables] + sorted(set(tables)-set(parent_order))
        for entity in order:
            old_count, old_hash = tables[entity]
            name = entity+"_export.csv"
            if register[name]["original"] != old_hash:
                raise ValueError("The original export no longer matches the initial import for " + entity)
            overlays = dict(db.execute("SELECT id,source_body FROM source_sync_rows WHERE entity=?", (entity,))) if has_history else {}
            if hashes[entity] in {old_hash,register[name]["archived"]} and not overlays:
                if counts[entity] != old_count:
                    raise ValueError("Verified file and observed table count differ for " + entity)
                counts_by_table[entity] = {"source_rows": old_count, "unchanged_source": old_count}
                continue
            incoming_file = exports / name
            stage_table(work, originals/name, incoming_file, entity, schemas[entity], counts[entity], old_count)
            for key, previous in overlays.items():
                work.execute("""INSERT INTO comparison(id,baseline) VALUES(?,?) ON CONFLICT(id)
                    DO UPDATE SET baseline=excluded.baseline""", (key,previous))
            candidates = 0
            for key,before,after in work.execute("SELECT id,baseline,incoming FROM comparison WHERE baseline IS NOT incoming ORDER BY id"):
                candidates += int(after is not None)
                found = db.execute("SELECT body FROM records WHERE entity=? AND id=?", (entity,key)).fetchone()
                live = json.loads(found[0]) if found else None
                incoming = json.loads(after) if after else None
                base = json.loads(before) if before else None
                action, fields, proposed = compare_record(base, incoming, live, entity)
                if action in ("Create","Update"):
                    blocked = verify_dependencies(db,entity,fields,proposed,additions,system)
                    if blocked:
                        action,fields = blocked
                        proposed = None
                    elif action == "Create":
                        additions.add((entity,key))
                evidence = {"entity":entity,"id":key,"action":action,"fields":fields}
                actions.append((evidence,fingerprint(live),fingerprint(incoming)))
                if action in ("Create","Update","Already matches"):
                    changes_to_save.append((entity,key,action,proposed,after))
            counts_by_table[entity] = {"source_rows": counts[entity], "unchanged_source": counts[entity]-candidates}
        if hashes != {e:sha(exports / (e+"_export.csv")) for e in tables}:
            raise ValueError("A source file changed during reconciliation")
        plan = fingerprint([snapshot, actions])
        counted = dict(Counter(a["action"] for a,_,_ in actions))
        result = {"plan":plan,"captured_at":captured,"snapshot":snapshot,"applied":bool(apply),
                  "source_rows":sum(counts.values()),"action_counts":counted,"tables":counts_by_table,
                  "actions":[a for a,_,_ in actions]}
        if apply is not None:
            if apply != plan:
                raise ValueError("The reviewed plan changed. Review the current plan before applying it")
            db.execute("CREATE TABLE IF NOT EXISTS source_sync_rows(entity TEXT,id TEXT,source_body TEXT NOT NULL,PRIMARY KEY(entity,id))")
            db.execute("CREATE TABLE IF NOT EXISTS source_sync_runs(captured TEXT PRIMARY KEY,snapshot TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS source_sync_receipts(plan TEXT PRIMARY KEY,snapshot TEXT NOT NULL,receipt TEXT NOT NULL)")
            now = datetime.now(timezone.utc).isoformat()
            for entity,key,action,proposed,after in changes_to_save:
                if action == "Create":
                    db.execute("INSERT INTO records VALUES(?,?,?)", (entity,key,canonical(proposed)))
                if action == "Update":
                    db.execute("UPDATE records SET body=? WHERE entity=? AND id=?", (canonical(proposed),entity,key))
                if proposed is not None:
                    db.execute("INSERT INTO changes(at,actor,entity,record_id,action) VALUES(?,?,?,?,?)",
                               (now,"base44-final-sync",entity,key,action+" from verified source "+snapshot[:12]))
                db.execute("INSERT OR REPLACE INTO source_sync_rows VALUES(?,?,?)", (entity,key,after))
            db.execute("INSERT OR IGNORE INTO source_sync_runs VALUES(?,?)", (captured,snapshot))
            db.execute("INSERT INTO source_sync_receipts VALUES(?,?,?)", (plan,snapshot,canonical(result)))
        return result


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("system","exports","counts","receipt"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--captured-at", required=True)
    parser.add_argument("--apply-plan", help="Apply eligible changes matching the selected plan digest")
    args = parser.parse_args()
    result = synchronize(args.system.resolve(),args.exports.resolve(),json.loads(args.counts.read_text()),
                         args.captured_at,args.apply_plan)
    atomic(args.receipt, json.dumps(result, sort_keys=True, indent=2)+"\n")
    print(json.dumps({k:result[k] for k in ("plan","source_rows","applied","action_counts")}))
