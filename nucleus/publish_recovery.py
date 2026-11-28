"""Publish a verified encrypted Nucleus system and its matching recordings to private FHB GitHub."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from migrate_assets import sha

REPO = "timmymudryak/fhb-operations"
TAG = re.compile(r"^nucleus-system-[0-9]{8}T[0-9]{6}Z$")


def command(*args):
    gh = shutil.which("gh") or str(Path.home()/".local/bin/gh")
    return subprocess.check_output([gh,*args],text=True,stderr=subprocess.PIPE).strip()


def encrypted(path):
    with path.open("rb") as source:
        if source.readline().strip()!=b"age-encryption.org/v1":
            raise ValueError("Publication requires an age-encrypted package")


def release_info(tag):
    gh = shutil.which("gh") or str(Path.home()/".local/bin/gh")
    reply = subprocess.run([gh,"release","view",tag,"--repo",REPO,"--json","assets,url,isDraft"],
                           text=True,capture_output=True)
    if reply.returncode == 0:
        return json.loads(reply.stdout)
    if "release not found" in reply.stderr.lower() or "http 404" in reply.stderr.lower():
        return None
    raise RuntimeError("GitHub could not confirm the recovery release")


def publish(system, audio, previous=None, tag=None):
    if json.loads(command("repo","view",REPO,"--json","nameWithOwner,visibility")) != {"nameWithOwner":REPO,"visibility":"PRIVATE"}:
        raise ValueError("The intended private repository is unavailable")
    encrypted(system)
    tag = tag or "nucleus-system-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if not TAG.fullmatch(tag):raise ValueError("Invalid checkpoint identifier")
    with tempfile.TemporaryDirectory(dir=system.parent) as tmp:
        directory=Path(tmp)
        sources={"nucleus-system.tar.gz.age":system}
        if audio:
            encrypted(audio)
            sources["nucleus-recordings.tar.gz.age"]=audio
            media_tag=tag
            media_hash=sha(audio)
        else:
            if not previous or not TAG.fullmatch(previous):raise ValueError("A previous verified media checkpoint is required")
            command("release","download",previous,"--repo",REPO,"--pattern","recovery-receipt.json","--dir",str(directory))
            old=json.loads((directory/"recovery-receipt.json").read_text())
            media_tag=old["media_release"]
            media_hash=old["assets"]["nucleus-recordings.tar.gz.age"]
            if not TAG.fullmatch(media_tag) or not re.fullmatch(r"[0-9a-f]{64}",media_hash):
                raise ValueError("Unrecognized media receipt")
            historical = release_info(media_tag)
            original = next((a for a in (historical or {}).get("assets", []) if a["name"]=="nucleus-recordings.tar.gz.age"), None)
            if not original or historical["isDraft"] or original.get("digest")!="sha256:"+media_hash:
                raise ValueError("The matching encrypted recording library could not be confirmed")
        for leaf,source in sources.items():
            try:os.link(source,directory/leaf)
            except OSError:shutil.copyfile(source,directory/leaf)
        receipt={"version":1,"media_release":media_tag,"assets":{"nucleus-system.tar.gz.age":sha(system),
                  "nucleus-recordings.tar.gz.age":media_hash}}
        (directory/"recovery-receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
        assets=[str(directory/name) for name in [*sources,"recovery-receipt.json"]]
        info=release_info(tag)
        if info is None:
            command("release","create",tag,"--repo",REPO,"--target","main","--draft","--latest=false",
                    "--title","Encrypted Nucleus system recovery",
                    "--notes","Independent system checkpoint with an encrypted recording library. The recovery receipt links both assets to their verification run.")
            info=release_info(tag)
        present={asset["name"] for asset in info["assets"]}
        missing=[name for name in assets if Path(name).name not in present]
        if missing:
            if not info["isDraft"]:
                raise ValueError("The published release has an incomplete asset set")
            command("release","upload",tag,*missing,"--repo",REPO)
            info=release_info(tag)
        remote={a["name"]:a for a in info["assets"]}
        for f in assets:
            path=Path(f); record=remote.get(path.name)
            if not record or record["size"]!=path.stat().st_size or record.get("digest")!="sha256:"+sha(path):
                raise ValueError("Uploaded encrypted asset could not be confirmed")
        if info["isDraft"]:
            command("release","edit",tag,"--repo",REPO,"--draft=false","--latest=false")
            info=release_info(tag)
        url=command("workflow","run","nucleus-recovery.yml","--repo",REPO,"--ref","main","-f","checkpoint="+tag)
        run=re.search(r"/actions/runs/([0-9]+)",url)
        if not run:raise ValueError("Could not identify the recovery verification run")
    return {"tag":tag,"url":info["url"],"media_release":media_tag,"verification":run[1]}


if __name__=="__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("system",type=Path)
    audio=parser.add_mutually_exclusive_group(required=True)
    audio.add_argument("--media",type=Path)
    audio.add_argument("--previous")
    parser.add_argument("--tag")
    args=parser.parse_args()
    print(json.dumps(publish(args.system,args.media,args.previous,args.tag),indent=2))
