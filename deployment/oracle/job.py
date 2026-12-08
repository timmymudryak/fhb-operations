"""Run the existing FHB jobs from an isolated n8n scheduler."""
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from restore import environment
from backup_mode import backup_mode


def run_job(action, force=False):
    os.umask(0o077)
    system = Path(os.environ["FHB_CLOUD_SYSTEM"]).resolve(strict=True)
    cfg = {k: Path(v) for k, v in json.loads((system / "machine.json").read_text()).items()}
    if cfg["runtime"] != system / "runtime-state" or cfg["repository"] != ROOT:
        raise ValueError("The installation and repository must match this host")
    state = cfg["runtime"] / "cloud-jobs"
    state.mkdir(mode=0o700, exist_ok=True)
    env = environment(cfg)
    # Child n8n CLI renders use the operating database, separate from the scheduler.
    for name in ("N8N_CUSTOM_EXTENSIONS", "N8N_ENCRYPTION_KEY", "N8N_RUNNERS_BROKER_PORT"):
        env.pop(name, None)
    # Source-level locks protect native report renders. The primary backup can
    # wait for GitHub without holding up the independent signed-deal schedule.
    mode = backup_mode(env) if action == "backup" else None
    primary = mode == "primary"
    if primary:
        env["FHB_CLOUD_MODE"] = mode
        env.setdefault("FHB_NUCLEUS_ORIGIN", "http://127.0.0.1:15797")
    job_lock = "primary-backup.lock" if primary else "execution.lock"
    with (state / job_lock).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        stamp = datetime.now(timezone.utc)
        with (state / (action + ".log")).open("a", encoding="utf-8") as log:
            print(stamp.isoformat(), action, file=log, flush=True)
            if action == "signed":
                env.pop("GH_TOKEN", None)
                env.pop("GITHUB_TOKEN", None)
                key = env.get("FHB_LEO_READ_KEY_FILE")
                if not key or not Path(key).is_file():
                    raise ValueError("A host-owned Leo read credential is required")
                subprocess.run([sys.executable, "-B", str(cfg["studio"] / "engine/signed_schedule.py"), *(["--now"] if force else [])],
                               env=env, stdout=log, stderr=log, check=True)
                record = json.loads((cfg["runtime"] / "operations/signed-desk/schedule-health.json").read_text())
                checked = datetime.fromisoformat(record["checked"])
                if checked < stamp or record["status"] not in {"Checked", "Scheduled"}:
                    raise RuntimeError("The scheduled Leo check did not complete")
                return {field: record.get(field) for field in
                        ("status", "checked", "lastCapture", "monitored", "awaitingReview", "draftIssue")}

            if action != "backup":
                raise ValueError("Unknown FHB job")
            if mode == "rehearsal":
                args = [sys.executable, "-B", str(Path(__file__).with_name("rehearse_backup.py"))]
            elif mode == "primary":
                args = [sys.executable, "-B", str(Path(__file__).with_name("primary_backup.py"))]
            else:
                raise ValueError("Unknown backup mode")
            subprocess.run(args, cwd=ROOT, env=env, stdout=log, stderr=log, check=True)
            return {"status": "Completed", "mode": mode, "started": stamp.isoformat()}


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in {"backup", "signed"}:
        sys.exit("Expected a fixed host operation")
    try:
        print(json.dumps(run_job(sys.argv[1])))
    except Exception as error:
        # Keep private messages and data from the n8n execution history.
        print(type(error).__name__, file=sys.stderr)
        sys.exit(1)
