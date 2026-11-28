"""Retain individually verified source files from an authorized Drive download without storing access links."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from knowledge import atomic
from migrate_assets import sha


def retain(entry, root):
    file_id = entry["id"]
    extension = entry["extension"]
    if not re.fullmatch(r"[A-Za-z0-9_-]+",file_id) or extension not in (".md",".docx",".pdf"):
        raise ValueError("Unexpected source file identity or format")
    url = urlsplit(entry["url"])
    if url.scheme!="https" or url.username or url.password or not (url.hostname or "").endswith(".oaiusercontent.com"):
        raise ValueError("Expected a user-scoped connector download")
    dest = root/"files"/file_id
    dest.mkdir(mode=0o700,parents=True,exist_ok=True)
    checksum = hashlib.sha256()
    size = 0
    with tempfile.NamedTemporaryFile(dir=dest,delete=False) as out:
        scratch = Path(out.name)
        try:
            with urlopen(Request(entry["url"]),timeout=90) as remote:
                for part in iter(lambda:remote.read(1024*1024),b""):
                    checksum.update(part)
                    size+=len(part)
                    out.write(part)
            if size!=entry["bytes"]:
                raise ValueError("Retained file size differs from its source")
        except Exception:
            scratch.unlink(missing_ok=True)
            raise ValueError("Download or size check failed for "+file_id) from None
    digest=checksum.hexdigest()
    target=dest/(digest+extension)
    try:
        if target.exists():
            if sha(target)!=digest:
                raise ValueError("Previously saved content differs from its checksum")
        else:
            os.link(scratch,target)
    finally:
        scratch.unlink(missing_ok=True)
    metadata={k:entry[k] for k in ("id","title","category","parent","modified","mime","extension","bytes")}
    if entry.get("record_id"):
        metadata["record_id"]=entry["record_id"]
    return {**metadata,"sha256":digest,"path":str(target.relative_to(root))}


def capture(root, entries):
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    ids=[r["id"] for r in entries]
    if len(ids)!=len(set(ids)) or not entries:
        raise ValueError("Expected distinct source identities")
    with ThreadPoolExecutor(max_workers=5) as executor:
        fetched = list(executor.map(lambda e:retain(e,root),entries))
    captured=datetime.now(timezone.utc).isoformat()
    manifest=root/"current.json"
    with (root/".archive.lock").open("a") as flag:
        fcntl.flock(flag,fcntl.LOCK_EX)
        previous={r["id"]:r for r in json.loads(manifest.read_text())["files"]} if manifest.is_file() else {}
        initial=dict(previous)
        for result in fetched:
            old=previous.get(result["id"])
            if old and result["modified"]<old["modified"]:
                raise ValueError("A newer source revision is already retained")
            previous[result["id"]]=result
        if initial!=previous:
            files=[previous[k] for k in sorted(previous)]
            index=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
            payload=json.dumps({"captured":captured,"files":files},sort_keys=True,indent=2)+"\n"
            dated=root/"revisions"/(index+".json")
            if not dated.exists():
                atomic(dated,payload)
            atomic(manifest,payload)
    return {"retained":len(fetched),"total":len(previous),"bytes":sum(r["bytes"] for r in fetched)}


if __name__=="__main__":
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("archive",type=Path)
    args=ap.parse_args()
    # One JSON line lets a private pipe deliver short-lived links without putting them into process arguments.
    print("Ready for source files.",flush=True)
    print(json.dumps(capture(args.archive.resolve(),json.loads(sys.stdin.readline())),sort_keys=True))
