"""Seal a cloud checkpoint and wait for GitHub to restore that specific release."""
import json
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from backup import seal
from layout import load_config
from capture import write
from watch import saved_inputs_stamp

REPO = "timmymudryak/fhb-operations"


def gh(*args):
    return subprocess.check_output(["gh", *args], cwd=ROOT, text=True, stderr=subprocess.PIPE).strip()

def restored(run_id):
    route = f"repos/{REPO}/actions/runs/{run_id}"
    deadline = time.monotonic() + 150
    while True:
        try:
            run = json.loads(gh("api", route))
        except subprocess.CalledProcessError as err:
            # Workflow dispatch can return an ID before the run is visible to the API.
            if "HTTP 404" not in (err.stderr or "") or time.monotonic() >= deadline:
                raise
            time.sleep(8)
            continue
        if (run["id"], run["path"], run["event"], run["head_branch"]) != (
            int(run_id), ".github/workflows/recovery.yml", "workflow_dispatch", "main"
        ):
            raise ValueError("Unexpected recovery run")
        if run["status"] == "completed":
            break
        if time.monotonic() >= deadline:
            raise TimeoutError("Restore is still waiting on GitHub")
        time.sleep(8)
    if run["conclusion"] != "success":
        return False
    jobs = json.loads(gh("api", route + "/jobs"))["jobs"]
    return any(job["name"] == "recover" and job["conclusion"] == "success" and
               any(step["name"] == "Verify every recovered input and report" and
                   step["conclusion"] == "success" for step in job["steps"]) for job in jobs)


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
    url = prior.get("run") or gh("workflow", "run", "recovery.yml", "--repo", REPO, "--ref", "main", "-f", "checkpoint=" + tag)
    run = re.fullmatch(r"https://github\.com/timmymudryak/fhb-operations/actions/runs/(\d+)", url)
    if not run:
        raise ValueError("GitHub did not return the exact restore run")
    prior["run"] = url
    write(receipt, json.dumps(prior))
    print(url, flush=True)
    if not restored(run[1]):
        del prior["run"]
        write(receipt, json.dumps(prior))
        raise RuntimeError("GitHub did not complete the encrypted restore verification")
    write(receipt, json.dumps({**prior, "verified": True}))


if __name__ == "__main__":
    main()
