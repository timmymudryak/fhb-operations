"""Restore the private Nucleus and its original recordings to a new computer."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from migrate_assets import sha
from publish_recovery import REPO, TAG, command
from recovery import attach_media, restore

SYSTEM = "nucleus-system.tar.gz.age"
AUDIO = "nucleus-recordings.tar.gz.age"


def verified_assets(folder, digests):
    if set(digests) != {SYSTEM, AUDIO}:
        raise ValueError("The recovery receipt must list both encrypted packages")
    for filename, expected in digests.items():
        if not re.fullmatch("[0-9a-f]{64}", expected) or sha(folder / filename) != expected:
            raise ValueError("The encrypted package differs from the receipt: " + filename)


def direct_download(tag, dest):
    for filename in ("recovery-receipt.json", SYSTEM):
        command("release", "download", tag, "--repo", REPO, "--pattern", filename, "--dir", str(dest))
    receipt = json.loads((dest / "recovery-receipt.json").read_text())
    if receipt.get("version") != 1 or not TAG.fullmatch(receipt.get("media_release", "")):
        raise ValueError("GitHub returned an unrecognized private recovery receipt")
    command("release", "download", receipt["media_release"], "--repo", REPO, "--pattern", AUDIO, "--dir", str(dest))
    verified_assets(dest, receipt["assets"])


def new_recipient(tag, dest, keygen):
    key = dest / "one-time-identity"
    subprocess.run([keygen, "-o", key], capture_output=True, check=True)
    public = subprocess.check_output([keygen, "-y", key], text=True).strip()
    response = command("workflow", "run", "nucleus-recovery.yml", "--repo", REPO, "--ref", "main",
                       "-f", "checkpoint=" + tag, "-f", "recipient=" + public)
    run = re.search(r"/actions/runs/([0-9]+)", response)
    if not run:
        raise ValueError("GitHub did not return the requested recovery run")
    run_id = run[1]
    print(f"Verifying the private checkpoint in GitHub run {run_id}", flush=True)
    command("run", "watch", run_id, "--repo", REPO, "--exit-status", "--interval", "5")
    command("run", "download", run_id, "--repo", REPO, "-n", "recovered-nucleus", "--dir", str(dest))
    pairs = [line.split() for line in (dest / "SHA256SUMS").read_text().splitlines() if line.strip()]
    if len(pairs) != 2 or any(len(pair) != 2 for pair in pairs):
        raise ValueError("GitHub returned an incomplete recipient receipt")
    verified_assets(dest, {name: digest for digest, name in pairs})
    return key


def recover(tag, destination, existing=None):
    if not TAG.fullmatch(tag):
        raise ValueError("Use the tag from the private Nucleus release")
    if destination.exists() or destination.is_symlink():
        raise ValueError("Choose a new destination directory")
    if json.loads(command("repo", "view", REPO, "--json", "nameWithOwner,visibility")) != {"nameWithOwner": REPO, "visibility": "PRIVATE"}:
        raise ValueError("The intended private repository is unavailable")
    if existing is not None and not existing.is_file():
        raise ValueError("The supplied recovery identity file is unavailable")
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".fhb-recover-", dir=destination.parent) as tmp:
        scratch = Path(tmp)
        configured = Path.home() / ".local/bin"
        if all((configured / name).is_file() for name in ("age", "age-keygen")):
            os.environ["PATH"] = str(configured) + os.pathsep + os.environ.get("PATH", "")
        if not shutil.which("age") or (not existing and not shutil.which("age-keygen")):
            sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
            from install_age import install
            bindir = install(scratch / "tools")
            os.environ["PATH"] = str(bindir) + os.pathsep + os.environ.get("PATH", "")
        if existing:
            direct_download(tag, scratch)
            identity = existing
        else:
            identity = new_recipient(tag, scratch, shutil.which("age-keygen"))
        system, media = scratch / "system", scratch / "media"
        if restore(scratch / SYSTEM, identity, system)["kind"] != "system":
            raise ValueError("The release did not contain the independent system")
        if restore(scratch / AUDIO, identity, media)["kind"] != "media":
            raise ValueError("The release did not contain the media library")
        attached = attach_media(system, media)
        # Publish the complete install in one rename. Concurrent restores using the
        # same destination observe it only after both packages have been verified.
        parent = os.open(destination.parent, os.O_RDONLY)
        try:
            fcntl.flock(parent, fcntl.LOCK_EX)
            if destination.exists() or destination.is_symlink():
                raise ValueError("Another installation already occupies the destination")
            system.rename(destination)
        finally:
            os.close(parent)
    return attached


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--to", type=Path, required=True)
    parser.add_argument("--identity-file", type=Path)
    args = parser.parse_args()
    result = recover(args.tag, args.to.expanduser().absolute(), args.identity_file)
    print(f"Restored the system and attached {result['attached']} recording references to {args.to}.")
