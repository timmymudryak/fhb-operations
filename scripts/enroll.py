"""Start tracking a replacement computer after verifying its restored vault and workflow contents."""
import argparse
import fcntl
import json
from pathlib import Path
import subprocess
import sys

from capture import digest, git, source, verify_destination, write
from layout import ROOT, STUDIO
from verify import inspect_text


def validate_restored(cfg):
    live = source(cfg)
    # Read the saved library independently so a missing restored definition or note shows up.
    tracked = git("ls-files", "-z", "--", "vault", "n8n", "deployment/workflows.json").stdout
    expected = set(filter(None, tracked.split("\0"))) | set(live)
    different = []
    for name in sorted(expected):
        path = ROOT / name
        contents = live.get(name)
        if contents is None or not path.is_file() or contents != path.read_text():
            different.append(name)
        if contents is not None:
            inspect_text(name, contents)
    if different:
        raise ValueError("Resolve differences before enrolling this Mac:\n" + "\n".join(different))
    return {name: digest(value) for name, value in live.items()}


def enroll(system):
    system = system.resolve()
    cfg = {k: Path(v).resolve() for k, v in json.loads((system / "machine.json").read_text()).items()}
    if cfg["repository"] != ROOT or cfg.get("source_studio") != ROOT / STUDIO or cfg["runtime"] != system / "runtime-state":
        raise ValueError("Use the repository and machine configuration from the same restored system.")
    state = cfg["runtime"] / "github"
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (state / "capture.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (state / "baseline.json").exists():
            raise ValueError("This installation already has a capture baseline.")
        if git("branch", "--show-current").stdout.strip() != "main" or git("status", "--porcelain").stdout:
            raise ValueError("Use a clean main checkout before enrolling a new writer.")
        verify_destination()
        git("fetch", "--quiet", "origin", "main")
        if git("rev-parse", "HEAD").stdout != git("rev-parse", "origin/main").stdout:
            raise ValueError("The restored checkout must match the current GitHub main branch.")
        baseline = validate_restored(cfg)
        write(state / "baseline.json", json.dumps(baseline, indent=2) + "\n")
    print(f"New writer enrolled. Verified {len(baseline)} sources.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--system", type=Path, required=True)
    try:
        enroll(parser.parse_args().system)
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
