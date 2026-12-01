"""Seal a cloud checkpoint and wait for GitHub to restore that specific release."""
import json
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from backup import seal
from layout import load_config
from capture import write
from watch import saved_inputs_stamp

REPO = "timmymudryak/fhb-operations"


def gh(*args):
    return subprocess.check_output(["gh", *args], cwd=ROOT, text=True).strip()


def main():
    target = json.loads(gh("repo", "view", "--json", "nameWithOwner,visibility"))
    if target != {"nameWithOwner": REPO, "visibility": "PRIVATE"}:
        raise ValueError("Unexpected backup destination")
    cfg = load_config()
    receipt = cfg["runtime"] / "cloud-jobs/rehearsal.json"
    before = saved_inputs_stamp(cfg)
    prior = json.loads(receipt.read_text()) if receipt.exists() else {}
    if prior.get("inputs") == before and prior.get("verified"):
        print("Last restored rehearsal still matches inputs:", prior["tag"])
        return
    if prior.get("inputs") == before and prior.get("uploaded"):
        tag = prior["tag"]
    else:
        start = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        tag = "oracle-test-" + start + "-" + uuid.uuid4().hex[:8]
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "report-inputs.tar.gz.age"
            seal(out)
            if before != saved_inputs_stamp(cfg):
                raise RuntimeError("Inputs changed while sealing")
            gh("release", "create", tag, str(out), "--repo", REPO, "--prerelease", "--latest=false",
               "--target", "main", "--title", "Oracle recovery rehearsal", "--notes",
               "Encrypted host rehearsal. Kept separate from production checkpoints.")
        prior = {"tag": tag, "inputs": before, "uploaded": True}
        write(receipt, json.dumps(prior))
    print("Encrypted rehearsal release:", tag, flush=True)
    url = gh("workflow", "run", "recovery.yml", "--repo", REPO, "--ref", "main", "-f", "checkpoint=" + tag)
    run = re.fullmatch(r"https://github\.com/timmymudryak/fhb-operations/actions/runs/(\d+)", url)
    if not run:
        raise ValueError("GitHub did not return the exact restore run")
    print(url, flush=True)
    gh("run", "watch", run[1], "--repo", REPO, "--exit-status", "--interval", "8")
    write(receipt, json.dumps({**prior, "verified": True, "run": url}))


if __name__ == "__main__":
    main()
