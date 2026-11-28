"""Bind recovered call files and geography assets to the original Nucleus records."""
import argparse
from collections import defaultdict
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
from urllib.parse import urlsplit
from urllib.request import urlopen


MAPS = {
    "geo_cities_url": "cities.csv",
    "geo_counties_hr_url": "counties.json",
    "geo_topology_url": "topology.json",
}
FORMATS = {"mp3": "audio/mpeg", "m4a": "audio/mp4", "wav": "audio/wav"}


def records(db, entity):
    return [json.loads(row[0]) for row in db.execute("SELECT body FROM records WHERE entity=?", (entity,))]


def sha(path):
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1048576), b""):
            digest.update(chunk)
    return digest.hexdigest()


def part_name(title, number, extension):
    safe = re.sub(r"[^a-zA-Z0-9\s-]", "", title or "recording").strip().lower()
    safe = re.sub(r"\s+", "-", safe)[:80]
    return f"{safe}-part-{number}.{extension}"


def calls(db, system, downloads):
    leads = {r["id"]: r for r in records(db, "RecordedCallLead")}
    parts = defaultdict(list)
    for row in records(db, "RecordedCall"):
        parts[row["lead_id"]].append(row)
    complete, missing, total = 0, [], 0
    folder = system / "media"
    folder.mkdir(mode=0o700, exist_ok=True)
    for parent, group in parts.items():
        if parent not in leads:
            raise ValueError("Recording with missing parent")
        for number, part in enumerate(sorted(group, key=lambda r: r.get("part_order") or 0), 1):
            size = int(part["file_size"])
            name = part_name(leads[parent]["title"], number, part["file_format"])
            uri = part["file_uri"]
            current = db.execute("SELECT disk_key FROM media WHERE uri=?", (uri,)).fetchone()
            if current and (folder / current[0]).is_file() and (folder / current[0]).stat().st_size == size and sha(folder / current[0]) == current[0]:
                complete += 1
                total += size
                continue
            file = downloads / name
            candidates = [file, *downloads.glob(file.stem + " (*)" + file.suffix)]
            original = part.get("file_name")
            if original and Path(original).name == original:
                candidates.append(system / "source-audio" / original)
            found = next((p for p in candidates if p.is_file() and p.stat().st_size == size), None)
            if found is None:
                missing.append(name)
                continue
            key = sha(found)
            dest = folder / key
            if not dest.exists():
                with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp, found.open("rb") as source:
                    shutil.copyfileobj(source, tmp)
                staged = Path(tmp.name)
                if sha(staged) != key:
                    staged.unlink()
                    raise ValueError("Recording changed during copy")
                os.replace(staged, dest)
            if sha(dest) != key:
                raise ValueError("Recovered recording hash mismatch")
            db.execute("INSERT OR REPLACE INTO media VALUES(?,?,?,?,?)",
                       (uri, name, FORMATS[part["file_format"]], key, size))
            complete += 1
            total += size
    return {"groups": len(parts), "verified": complete, "bytes": total, "missing": missing}


def maps(db, system):
    assets = system / "maps"
    assets.mkdir(mode=0o700, exist_ok=True)
    receipt = {}
    settings = {row["key"]: row for row in records(db, "AppSetting")}
    for key, name in MAPS.items():
        row = settings[key]
        href = row["value"]
        output = assets / name
        if not output.exists():
            url = urlsplit(href)
            if url.scheme != "https" or url.hostname != "base44.app" or "/files/mp/public/" not in url.path or url.query:
                raise ValueError("Expected a public production map export")
            with tempfile.NamedTemporaryFile(dir=assets, delete=False) as f, urlopen(href, timeout=90) as res:
                shutil.copyfileobj(res, f)
            staged = Path(f.name)
            try:
                if name == "cities.csv":
                    with staged.open(newline="", encoding="utf-8-sig") as data:
                        reader = csv.DictReader(data)
                        if not {"STATE_CODE", "CITY", "LATITUDE", "LONGITUDE"}.issubset(reader.fieldnames or []) or not next(reader, None):
                            raise ValueError("Unrecognized cities export")
                else:
                    raw = staged.read_bytes()
                    try:
                        content = json.loads(raw)
                    except UnicodeDecodeError:
                        # The production county layer uses Latin-1 for Spanish place names.
                        content = json.loads(raw.decode("latin-1"))
                        staged.write_text(json.dumps(content, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
                    if not content.get("objects" if name == "topology.json" else "features"):
                        raise ValueError("Empty map export")
                os.replace(staged, output)
            finally:
                staged.unlink(missing_ok=True)
        receipt[name] = {"bytes": output.stat().st_size, "sha256": sha(output)}
        row["value"] = "/geography/" + name
        db.execute("UPDATE records SET body=? WHERE entity='AppSetting' AND id=?", (json.dumps(row), row["id"]))
    (assets / "manifest.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


if __name__ == "__main__":
    os.umask(0o077)
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=["calls", "maps"])
    ap.add_argument("--system", type=Path, required=True)
    ap.add_argument("--downloads", type=Path, default=Path.home() / "Downloads")
    args = ap.parse_args()
    with sqlite3.connect(args.system / "nucleus.sqlite", timeout=60) as db:
        result = maps(db, args.system) if args.action == "maps" else calls(db, args.system, args.downloads)
    print(json.dumps(result, indent=2))
