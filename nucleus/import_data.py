"""Install the production exports into a new private Nucleus database, preserving original IDs."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
from zipfile import ZipFile

csv.field_size_limit(sys.maxsize)


def typed(value, column, schema):
    if column == "is_sample":
        return value.strip().lower() in ("true", "1", "yes")
    kind = schema.get("properties", {}).get(column, {}).get("type")
    if not value:
        return None
    if kind in ("array", "object"):
        try:
            return json.loads(value)
        except ValueError:
            if kind == "array":
                return [part.strip() for part in value.split(",") if part.strip()]
            raise ValueError("Unrecognized object field in " + schema["name"] + "." + column)
    if kind in ("integer","number"):
        number = float(value)
        return int(number) if number.is_integer() else number
    if kind == "boolean":
        if value.lower() not in ("true", "false", "0", "1"):
            raise ValueError("Unrecognized boolean in " + column)
        return value.lower() in ("true", "1")
    return value


def extract_project(archive, dest):
    with ZipFile(archive) as project:
        for item in project.infolist():
            name = Path(item.filename)
            if name.is_absolute() or ".." in name.parts or item.external_attr >> 28 == 10:
                raise ValueError("Unexpected archive member")
            if item.is_dir():
                continue
            output = dest / name
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(project.read(item))


def install(archive, exports, roster, inventory, target):
    if target.exists():
        raise ValueError("Import requires a new database. Existing records are preserved.")
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    expect = json.loads(inventory.read_text())
    accounts = json.loads(roster.read_text())
    summary = {}
    with tempfile.TemporaryDirectory(dir=target.parent) as td, ZipFile(archive) as project:
        stage = Path(td) / "nucleus.sqlite"
        with sqlite3.connect(stage) as db:
            db.executescript("""
              CREATE TABLE records(entity TEXT NOT NULL,id TEXT NOT NULL,body TEXT NOT NULL CHECK(json_valid(body)),PRIMARY KEY(entity,id));
              CREATE TABLE imports(entity TEXT PRIMARY KEY,record_count INTEGER NOT NULL,source_sha256 TEXT);
              CREATE TABLE schemas(entity TEXT PRIMARY KEY,body TEXT NOT NULL);
              CREATE TABLE sessions(digest TEXT PRIMARY KEY,user_id TEXT NOT NULL,expires_at INTEGER NOT NULL);
              CREATE TABLE tickets(digest TEXT PRIMARY KEY,user_id TEXT NOT NULL,expires_at INTEGER NOT NULL);
              CREATE TABLE changes(sequence INTEGER PRIMARY KEY,at TEXT NOT NULL,actor TEXT NOT NULL,entity TEXT NOT NULL,record_id TEXT NOT NULL,action TEXT NOT NULL);
              CREATE TABLE media(uri TEXT PRIMARY KEY, filename TEXT, content_type TEXT, disk_key TEXT, byte_count INTEGER);
              CREATE TABLE integrations(name TEXT PRIMARY KEY, state TEXT NOT NULL, last_success TEXT, details TEXT);
            """)
            schemas = {Path(p).stem:json.loads(project.read(p)) for p in project.namelist() if p.startswith("base44/entities/") and p.endswith(".jsonc")}
            if set(expect) != set(schemas) - {"User"}:
                raise ValueError("The production table list differs from the project schemas")
            for name, schema in schemas.items():
                db.execute("INSERT INTO schemas VALUES(?,?)", (name, json.dumps(schema)))
                if name == "User":
                    records = accounts["joined"]
                    if len(records) != accounts["expected_joined"]:
                        raise ValueError("Roster count differs from the source")
                    for record in records:
                        db.execute("INSERT INTO records VALUES(?,?,?)", (name, record["id"], json.dumps(record)))
                    db.execute("INSERT INTO imports VALUES(?,?,?)", (name, len(records), hashlib.sha256(roster.read_bytes()).hexdigest()))
                    continue
                files = sorted(exports.glob(name + "_export*.csv"), key=lambda f:f.stat().st_mtime_ns, reverse=True)
                if not files:
                    raise ValueError("Missing export for " + name)
                path = files[0]
                n = 0
                with path.open(encoding="utf-8-sig", newline="") as f:
                    for r in csv.DictReader(f):
                        if not r.get("id") or None in r:
                            raise ValueError("Unidentified or malformed row in " + name)
                        row = {k:typed(v,k,schema) for k,v in r.items()}
                        if name == "AppSetting" and re.search("secret|token|password|api.?key", str(row["key"]), re.I):
                            row["value"] = None
                        db.execute("INSERT INTO records VALUES(?,?,?)", (name, row["id"], json.dumps(row, ensure_ascii=False, separators=(",",":"))))
                        n += 1
                if n != expect[name]:
                    raise ValueError(f"{name}: expected {expect[name]} rows, found {n}")
                summary[name] = n
                db.execute("INSERT INTO imports VALUES(?,?,?)",(name,n,hashlib.sha256(path.read_bytes()).hexdigest()))
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Database integrity check failed")
            db.execute("CREATE INDEX record_created ON records(entity,json_extract(body,'$.created_date'))")
            db.execute("CREATE INDEX record_day ON records(entity,json_extract(body,'$.date'))")
            db.execute("CREATE INDEX record_lead ON records(entity,json_extract(body,'$.lead_id'))")
            db.execute("CREATE INDEX record_doc ON records(entity,json_extract(body,'$.document_id'))")
            db.execute("CREATE INDEX record_rep ON records(entity,json_extract(body,'$.rep_id'))")
        os.link(stage, target)
        target.chmod(0o600)
    return {"checked":datetime.now(timezone.utc).isoformat(), "tables":summary, "joined":len(accounts["joined"]), "invitation_profiles":len(accounts["invitations"]), "rows":sum(summary.values())}


if __name__ == "__main__":
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    for key in ("archive","exports","roster","inventory","target"):
        ap.add_argument("--"+key, type=Path, required=True)
    args=ap.parse_args()
    print(json.dumps(install(**vars(args)), indent=2))
