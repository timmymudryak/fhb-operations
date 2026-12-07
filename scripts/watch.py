"""Publish changes from this Mac and seal changed report inputs to a private release."""
import datetime
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import traceback
from layout import ROOT, STATE, load_config
from capture import write

def saved_inputs_stamp(cfg):
    paths=[cfg["foundation"]/"FHB.sqlite",cfg["foundation"]/"Verification.json",cfg["runtime"]/"operations/sources/leo.json"]
    for artifact in (cfg["foundation"]/"evidence/signed-source-links.json",
                     cfg["vault"]/"FHB Operations/Reports/Signed deal owner decisions.json"):
        if artifact.is_file():
            paths.append(artifact)
    for directory,pattern in [(cfg["exchange"]/"input","*.json"),(cfg["vault"]/"FHB Operations/Reports","**/*.md"),(cfg["vault"]/"FHB Operations/Inbox","**/*.md"),(cfg["foundation"]/"captures","*/finance.json"),(cfg["foundation"]/"evidence","**/scope.json"),(cfg["foundation"]/"evidence/signed-deal-reviews","*.json"),(cfg["foundation"]/"evidence/signed-next-actions","*.json"),(cfg["foundation"]/"evidence/task-reviews","*.json"),(cfg["foundation"]/"evidence/operations-task-updates","*.json"),(cfg["foundation"]/"evidence/business-inventory","*.json"),(cfg["foundation"]/"evidence/business-inventory","*-evidence.zip")]:
        paths.extend(directory.glob(pattern))
    return [[str(p),p.stat().st_mtime_ns,p.stat().st_size] for p in sorted(paths)]

def checkpoint(cfg):
    gh=shutil.which("gh") or str(Path.home()/".local/bin/gh")
    cp=STATE/"checkpoints";cp.mkdir(mode=0o700,parents=True,exist_ok=True)
    stamp=saved_inputs_stamp(cfg)
    memo=cp/"tracked-inputs.json"
    if memo.exists() and json.loads(memo.read_text())==stamp:return
    from backup import seal
    ctx=subprocess.check_output([gh,"repo","view","--json","nameWithOwner,visibility"],cwd=ROOT,text=True)
    remote=json.loads(ctx)
    if remote!={"nameWithOwner":"timmymudryak/fhb-operations","visibility":"PRIVATE"}:
        raise ValueError("Checkpoint destination must be the private FHB repository")
    with tempfile.TemporaryDirectory(dir=cp) as tmp:
        encrypted=Path(tmp)/"report-inputs.tar.gz.age"
        before=saved_inputs_stamp(cfg);seal(encrypted)
        if before!=saved_inputs_stamp(cfg):raise ValueError("Inputs changed during the backup; capture will retry.")
        tag="checkpoint-"+datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        subprocess.run([gh,"release","create",tag,str(encrypted),"--target","main","--title","Encrypted operations recovery checkpoint","--notes","Changed report inputs and saved reports. See the recovery verification run for integrity checks."],cwd=ROOT,check=True)
        subprocess.run([gh,"workflow","run","recovery.yml","-f","checkpoint="+tag],check=True,cwd=ROOT)
        write(cp/"latest-tag",tag+"\n")
        write(memo,json.dumps(before))

def main():
    STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (STATE/"watch.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        errors=[]
        try:subprocess.run([sys.executable,"-B",str(ROOT/"scripts/capture.py")],cwd=ROOT,check=True)
        except (OSError,ValueError,subprocess.SubprocessError) as e:errors.append(str(e))
        cfg=load_config()
        if "nucleus" in cfg:
            try:
                subprocess.run([sys.executable,"-B",str(ROOT/"nucleus/maintenance.py"),"--system",str(cfg["nucleus"])],cwd=ROOT,check=True)
            except (OSError,ValueError,subprocess.SubprocessError) as e:errors.append(str(e))
        try:checkpoint(cfg)
        except (OSError,ValueError,subprocess.SubprocessError) as e:errors.append(str(e))
        now=datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        write(STATE/"last-check.json",json.dumps({"checked":now,"status":"attention" if errors else "ok","errors":errors},indent=2))
        if errors:raise RuntimeError(" | ".join(errors))
if __name__=="__main__":main()
