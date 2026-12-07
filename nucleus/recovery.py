"""Create and restore independent, encrypted FHB Nucleus recovery packages."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile

from migrate_assets import sha


def executable(name):
    found = shutil.which(name) or Path.home() / ".local/bin" / name
    if not Path(found).is_file():
        raise ValueError(f"Install {name} before continuing")
    return str(found)


def db_check(db):
    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise ValueError("Nucleus database failed integrity check")
    counts = {entity: 0 for entity, in db.execute("SELECT entity FROM schemas")}
    counts.update(db.execute("SELECT entity,count(*) FROM records GROUP BY entity"))
    if set(counts) != {e for e, in db.execute("SELECT entity FROM imports")}:
        raise ValueError("Source inventory and database schemas differ")
    if not counts.get("User") or not counts.get("Document"):
        raise ValueError("Missing the joined roster or procedures")
    return counts


def private_copy(item, out):
    if item.is_symlink() or not item.is_file():
        raise ValueError("Expected a regular file: " + item.name)
    out.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    shutil.copyfile(item, out)
    out.chmod(0o600)


def files(folder):
    return sorted(f for f in folder.rglob("*") if f.is_file())


def stage_system(system, staged, reports, library=None):
    source = system / "nucleus.sqlite"
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as live, sqlite3.connect(staged / "nucleus.sqlite") as copy:
        live.backup(copy)
        # This copy is private scratch space. A failed pack discards it in full.
        # Avoid a second, database-sized WAL while scrubbing and compacting it.
        copy.execute("PRAGMA journal_mode=DELETE").fetchone()
        copy.execute("PRAGMA synchronous=OFF")
        copy.execute("PRAGMA secure_delete=ON")
        for table in ("sessions", "tickets"):
            copy.execute("DELETE FROM " + table)
        if copy.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='oauth_state'").fetchone():
            copy.execute("DELETE FROM oauth_state")
        copy.execute("""UPDATE records SET body=json_set(body,'$.value',null)
            WHERE entity='AppSetting' AND (lower(json_extract(body,'$.key')) LIKE '%secret%'
            OR lower(json_extract(body,'$.key')) LIKE '%token%' OR lower(json_extract(body,'$.key')) LIKE '%password%')""")
        copy.commit()
        copy.execute("VACUUM")
        summary = db_check(copy)
    for leaf in ("original-project.zip", "roster.json", "import-receipt.json", "manage.py"):
        private_copy(system / leaf, staged / leaf)
    for folder in ("dist", "handlers", "server", "maps"):
        if not (system / folder).is_dir():
            raise ValueError("Missing system component: " + folder)
        for item in files(system / folder):
            private_copy(item, staged / item.relative_to(system))
    for folder in ("source-archive", "audits"):
        if (system/folder).is_dir():
            for item in files(system/folder):
                private_copy(item,staged/item.relative_to(system))
    if reports:
        for item in reports.glob("*.md"):
            private_copy(item, staged / "reports" / item.name)
        owners=reports/"Signed deal owner decisions.json"
        if owners.is_file():private_copy(owners,staged/"reports"/owners.name)
    if library:
        for item in files(library):
            if item.suffix == ".md" or item.name == ".nucleus-sync.json":
                private_copy(item, staged / "library" / item.relative_to(library))
    return {"entities": summary, "functions": len(list((staged / "handlers").glob("*.mjs")))}


def stage_media(system, staged):
    with sqlite3.connect((system / "nucleus.sqlite").as_uri() + "?mode=ro", uri=True) as db:
        expected = {r[0] for r in db.execute("SELECT json_extract(body,'$.file_uri') FROM records WHERE entity='RecordedCall'")}
        found = set()
        index = []
        for uri, name, mime, key, size in db.execute("SELECT uri,filename,content_type,disk_key,byte_count FROM media ORDER BY uri"):
            if Path(key).name != key or not key:
                raise ValueError("Invalid disk key")
            item = system / "media" / key
            if not item.is_file() or item.stat().st_size != size:
                raise ValueError("A media file is missing")
            private_copy(item, staged / "media" / key)
            found.add(uri)
            index.append([uri, name, mime, key, size])
        if expected - found:
            raise ValueError(f"{len(expected - found)} source recordings still need recovery")
    (staged / "media-index.json").write_text(json.dumps(index))
    return {"recordings": len(expected), "files": len(index)}


def pack(system, kind, output, recipient, reports, library=None):
    if output.exists():
        raise ValueError("Choose a new package name")
    output.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        temp = Path(tmp)
        staged = temp / "contents"
        staged.mkdir()
        summary = stage_system(system, staged, reports, library) if kind == "system" else stage_media(system, staged)
        manifest = {"schema": 1, "kind": kind, "created": datetime.now(timezone.utc).isoformat(),
                    "summary": summary, "files": {str(f.relative_to(staged)): sha(f) for f in files(staged)}}
        (staged / "recovery-manifest.json").write_text(json.dumps(manifest, sort_keys=True))
        archive = temp / "package.tgz"
        with tarfile.open(archive, "w:gz", compresslevel=3) as tar:
            for f in files(staged):
                tar.add(f, arcname=str(f.relative_to(staged)), recursive=False)
        sealed = temp / "sealed.age"
        subprocess.run([executable("age"), "-r", recipient, "-o", sealed, archive], check=True)
        os.link(sealed, output)
    return {"kind": kind, "files": len(manifest["files"]), "sha256": sha(output), "bytes": output.stat().st_size}


def verify(folder):
    manifest = json.loads((folder / "recovery-manifest.json").read_text())
    actual = {str(f.relative_to(folder)): sha(f) for f in files(folder) if f != folder / "recovery-manifest.json"}
    if manifest["schema"] != 1 or manifest["files"] != actual:
        raise ValueError("Recovered files differ from the sealed manifest")
    if manifest["kind"] == "system":
        with sqlite3.connect((folder / "nucleus.sqlite").as_uri() + "?mode=ro", uri=True) as db:
            counts = db_check(db)
            if manifest["summary"]["entities"] not in (counts, {k: n for k, n in counts.items() if n}):
                raise ValueError("Recovered record counts differed")
            if any(db.execute("SELECT count(*) FROM " + t).fetchone()[0] for t in ("sessions", "tickets")):
                raise ValueError("Recovery package contains active sign-ins")
        if not (folder / "dist/index.html").is_file():
            raise ValueError("No operator interface")
    elif manifest["kind"] == "media":
        for _, _, _, key, size in json.loads((folder / "media-index.json").read_text()):
            path = folder / "media" / key
            if Path(key).name != key or path.stat().st_size != size:
                raise ValueError("Media index disagrees with package")
    else:
        raise ValueError("Unknown recovery package")
    return manifest


def restore(package, identity, destination):
    if destination.exists():
        raise ValueError("Restore to a new directory")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        temp = Path(tmp)
        archive = temp / "decrypted.tgz"
        subprocess.run([executable("age"), "-d", "-i", identity, "-o", archive, package], check=True)
        stage = temp / "checked"
        stage.mkdir(mode=0o700)
        with tarfile.open(archive, "r:gz") as tar:
            for entry in tar:
                name = Path(entry.name)
                if not entry.isfile() or name.is_absolute() or ".." in name.parts:
                    raise ValueError("Unexpected recovery entry")
                dest = stage / name
                dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with dest.open("xb") as out, tar.extractfile(entry) as source:
                    shutil.copyfileobj(source, out)
        manifest = verify(stage)
        stage.rename(destination)
    return {"kind": manifest["kind"], "verified_files": len(manifest["files"]), "summary": manifest["summary"]}

def attach_media(system, source):
    manifest = verify(source)
    if manifest["kind"] != "media":
        raise ValueError("Expected a verified media package")
    assets = system / "media"
    assets.mkdir(mode=0o700, exist_ok=True)
    entries = json.loads((source / "media-index.json").read_text())
    with sqlite3.connect(system / "nucleus.sqlite", timeout=30) as db:
        expected = {r[0]: r[1] for r in db.execute("""
          SELECT json_extract(body,'$.file_uri'),json_extract(body,'$.file_size')
          FROM records WHERE entity='RecordedCall'""")}
        coverage = {uri: size for uri, _, _, _, size in entries}
        if not all(coverage.get(uri) == size for uri, size in expected.items()):
            raise ValueError("The recordings do not match this system checkpoint")
        for uri, name, mime, key, size in entries:
            existing = db.execute("SELECT disk_key,byte_count FROM media WHERE uri=?", (uri,)).fetchone()
            if existing and existing != (key,size):
                raise ValueError("Existing recording differs from the source checkpoint")
            target = assets / key
            if target.exists():
                if sha(target) != manifest["files"]["media/" + key]:
                    raise ValueError("Existing audio file differs from the recovery copy")
            else:
                with tempfile.NamedTemporaryFile(dir=assets, delete=False) as temp, (source / "media" / key).open("rb") as src:
                    shutil.copyfileobj(src, temp)
                staged = Path(temp.name)
                if sha(staged) != manifest["files"]["media/" + key]:
                    staged.unlink()
                    raise ValueError("File changed during recovery")
                os.replace(staged, target)
            db.execute("INSERT OR IGNORE INTO media VALUES(?,?,?,?,?)", (uri,name,mime,key,size))
    return {"attached": len(entries), "bytes": sum(row[4] for row in entries)}


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    p = modes.add_parser("pack")
    p.add_argument("kind", choices=("system", "media"))
    for key in ("system", "output", "recipient"):
        p.add_argument(key, type=Path)
    p.add_argument("--reports", type=Path)
    p.add_argument("--library", type=Path)
    p = modes.add_parser("restore")
    for key in ("package", "identity", "destination"):
        p.add_argument(key, type=Path)
    p = modes.add_parser("attach-media")
    p.add_argument("system", type=Path)
    p.add_argument("source", type=Path)
    args = parser.parse_args()
    if args.action == "pack":
        result = pack(args.system.resolve(), args.kind, args.output.resolve(), args.recipient.read_text().strip(), args.reports, args.library)
    elif args.action == "restore":
        result = restore(args.package, args.identity, args.destination)
    else:
        result = attach_media(args.system, args.source)
    print(json.dumps(result, indent=2))
