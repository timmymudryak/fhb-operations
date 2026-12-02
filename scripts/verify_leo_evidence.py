"""Read an encrypted audit's recovered archive without executing or extracting its contents."""
import hashlib
import json
import sys
import tarfile
from pathlib import PurePosixPath


def verify(filename):
    files = {}
    manifest = None
    readback = None
    changes = None
    with tarfile.open(filename, "r|gz") as contents:
        for member in contents:
            path = PurePosixPath(member.name)
            if not member.isfile() or path.is_absolute() or ".." in path.parts or member.name in files:
                raise ValueError("Unexpected or repeated archive member")
            reader = contents.extractfile(member)
            if member.name in {"evidence-manifest.json", "final-leo-read.json", "verified-field-ledger.json"}:
                if member.size > 25_000_000:
                    raise ValueError("Invalid audit index size")
                data = reader.read()
                obj = json.loads(data)
                if member.name == "evidence-manifest.json":
                    manifest = obj
                elif member.name == "final-leo-read.json":
                    readback = obj["fields"]
                else:
                    changes = obj
                digest = hashlib.sha256(data)
            else:
                digest = hashlib.sha256()
                for chunk in iter(lambda: reader.read(1_048_576), b""):
                    digest.update(chunk)
            files[member.name] = digest.hexdigest()
    if manifest is None or not readback or not changes:
        raise ValueError("Missing evidence index or change receipts")
    files.pop("evidence-manifest.json")
    if files != manifest["sha256"]:
        raise ValueError("A recovered file is missing, different, or extra")
    verified = {(r["lead_id"], r["field"]) for r in readback if r["match"] is True}
    changed = {(r["lead_id"], r["field"]) for r in changes}
    if changed != verified or len(verified) != len(readback) or len(changed) != len(changes):
        raise ValueError("Independent Leo readback does not match every changed field")
    return len(files), len(verified)


if __name__ == "__main__":
    files, fields = verify(sys.argv[1])
    print(f"Verified {files:,} restored business files and {fields:,} independently checked Leo fields.")
