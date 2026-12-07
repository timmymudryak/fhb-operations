"""Validate and encrypt a completed private PPC handoff before transport to Oracle."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]

def sha(data):
    return hashlib.sha256(data).hexdigest()


def prepare(source, destination):
    destination.mkdir(exist_ok=True, mode=0o700)
    source_tar = source / "ppc-grading-checkpoint.tar.gz"
    manifest_file = source / "manifest.json"
    manifest = json.loads(manifest_file.read_bytes())
    entries = {row["path"]: row for row in manifest["files"]}
    if len(entries) != 37 or len(entries) != len(manifest["files"]):
        raise ValueError("Expected the 37 distinct reviewed source files")
    with tarfile.open(source_tar) as archive:
        names = archive.getnames()
        if len(names) != len(entries) or set(names) != entries.keys():
            raise ValueError("Archive membership differs from original manifest")
        for member in archive.getmembers():
            if not member.isfile() or member.name.startswith("/") or ".." in Path(member.name).parts:
                raise ValueError("Unexpected handoff member")
            content = archive.extractfile(member).read()
            row = entries[member.name]
            if len(content) != row["bytes"] or sha(content) != row["sha256"]:
                raise ValueError("Source checksum mismatch")
        def section(name):
            return json.load(archive.extractfile(name))
        initial = "outputs/ppc-grading-refresh-2026-12-07/"
        final = "outputs/ppc-exceptions-recheck-2026-12-07/"
        initial_at = section(initial + "verification.json")["verifiedAt"]
        final_at = section(final + "verification.json")["verifiedAt"]
        baseline = {}
        for row in section(initial + "lead-review.json"):
            baseline[row["ghlId"]] = {"lead":row["leoId"], "stage":row["to"], "inquiry":row["originalInquiry"],
                                      "unresolved":row["result"]=="exception_unchanged","through":initial_at}
        for row in section(final + "lead-review.json"):
            existing = baseline[row["ghlId"]]
            existing.update(lead=row["leoId"],stage=row["to"],unresolved=row["result"]=="reviewed_retained",through=final_at)
    if len(baseline)!=284 or sum(r["unresolved"] for r in baseline.values())!=23:
        raise ValueError("Baseline coverage differs from completed review")
    (destination/"baseline.json").write_text(json.dumps(baseline,separators=(",",":")))
    cipher = destination/"initial-checkpoint.tar.age"
    age = shutil.which("age") or str(Path.home()/".local/bin/age")
    with tempfile.TemporaryFile() as combined:
        with tarfile.open(fileobj=combined,mode="w") as raw:
            for path in (manifest_file,source_tar):
                buf=path.read_bytes()
                item=tarfile.TarInfo(path.name); item.size=len(buf); item.mode=0o600
                raw.addfile(item,io.BytesIO(buf))
        combined.seek(0)
        with cipher.open("xb") as out:
            subprocess.run([age,"-r",(ROOT/"recovery-recipient.txt").read_text().strip()],stdin=combined,stdout=out,check=True)
    receipt={"schema":1,"source_files":len(entries),"source_bytes":sum(x["bytes"] for x in entries.values()),
             "archive_sha256":sha(source_tar.read_bytes()),"original_manifest_sha256":sha(manifest_file.read_bytes()),
             "cipher_sha256":sha(cipher.read_bytes()),"baseline_sha256":sha((destination/"baseline.json").read_bytes())}
    (destination/"initial-receipt.json").write_text(json.dumps(receipt,sort_keys=True))
    for item in destination.iterdir():
        item.chmod(0o600)


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("source",type=Path); parser.add_argument("destination",type=Path)
    args=parser.parse_args()
    prepare(args.source,args.destination)
