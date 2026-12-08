"""Verify the individual private PPC source members during an independent restore."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile

def fingerprint(content):
    return hashlib.sha256(content).hexdigest()

def check(folder,age,key):
    receipt=json.loads((folder/"initial-receipt.json").read_text())
    with tempfile.TemporaryFile() as plain:
        subprocess.run([age,"-d","-i",key,folder/"initial-checkpoint.tar.age"],stdout=plain,check=True)
        plain.seek(0)
        with tarfile.open(fileobj=plain) as bundle:
            members=bundle.getmembers()
            if len(members)!=2 or {m.name for m in members}!={"manifest.json","ppc-grading-checkpoint.tar.gz"} or any(not m.isfile() or m.size>32_000_000 for m in members):
                raise ValueError("PPC recovery object has unexpected membership")
            manifest=bundle.extractfile("manifest.json").read(); raw=bundle.extractfile("ppc-grading-checkpoint.tar.gz").read()
    if fingerprint(manifest)!=receipt["original_manifest_sha256"] or fingerprint(raw)!=receipt["archive_sha256"]:
        raise ValueError("Recovered source archive or index checksum differs")
    entries=json.loads(manifest)["files"]; index={r["path"]:r for r in entries}
    with tarfile.open(fileobj=io.BytesIO(raw)) as inner:
        members=inner.getmembers()
        if (len(index)!=len(entries) or len(index)!=len(members) or len(index)!=37
            or {m.name for m in members}!=index.keys()):
            raise ValueError("Source membership differs")
        for m in members:
            if not m.isfile() or m.size!=index[m.name]["bytes"] or m.size>32_000_000 or fingerprint(inner.extractfile(m).read())!=index[m.name]["sha256"]:
                raise ValueError("Recovered PPC member differs")
    if sum(r["bytes"] for r in entries)!=receipt["source_bytes"]:
        raise ValueError("Recovered PPC source size differs")
    prior=folder/"ppc-prior.json"
    if prior.is_file():
        reviewed=json.loads(prior.read_bytes())
        if reviewed.get("archive")!=receipt["archive_sha256"] or len(reviewed["prior_unresolved"])!=23:
            raise ValueError("Historical decision index differs from the verified archive")
    return len(index)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for name in ("folder","age","identity","summary"):
        p.add_argument(name,type=Path)
    args=p.parse_args()
    if args.folder.exists():
        n=check(args.folder,args.age,args.identity)
        with args.summary.open("a") as out:
            print(f"Restored the encrypted PPC handoff and verified the individual checksums of all {n} source files.",file=out)
            h=args.folder/"health.json"
            if h.is_file():
                health=json.loads(h.read_bytes())
                if health.get("state") in {"access_blocked","failed"}:
                    print("PPC grading needs administrator attention. Open the authenticated Oracle owner view for details.",file=out)
                elif isinstance(health.get("new_or_changed"),int) and health["new_or_changed"]>0:
                    print(f"PPC grading has {health['new_or_changed']} new or changed unresolved cases. Open the authenticated Oracle owner view for details.",file=out)
