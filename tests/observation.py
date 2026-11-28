"""Observe real GitHub backups and source integrity until an explicit end time."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from layout import ROOT,STATE,load_config

def check():
    cfg=load_config();dbfile=cfg["runtime"]/"n8n-data/.n8n/database.sqlite"
    with sqlite3.connect(dbfile.as_uri()+"?mode=ro",uri=True) as db:
        total=db.execute("select count(*) from workflow_entity").fetchone()[0]
    gh=shutil.which("gh") or str(Path.home()/".local/bin/gh")
    remote=json.loads(subprocess.check_output([gh,"api","repos/timmymudryak/fhb-operations/commits/main","--jq","{sha:.sha}"],text=True,timeout=45))
    head=subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"],text=True).strip()
    r={"workflows":total,"playbooks":len(list((cfg["vault"]/"FHB Operations/Playbooks").glob("*.md"))),
       "remote_commit":remote["sha"],"local_commit":head,"same_revision":remote["sha"]==head}
    latest=STATE/"last-check.json"
    if latest.is_file():r["last_backup_check"]=json.loads(latest.read_text())
    return r

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--until",required=True);ap.add_argument("--interval",default=600,type=int)
    opt=ap.parse_args();end=datetime.fromisoformat(opt.until).timestamp()
    if opt.interval<60 or end<=time.time():ap.error("Set a future end time and an interval of at least one minute")
    out=STATE/"observations";out.mkdir(mode=0o700,parents=True,exist_ok=True)
    start=datetime.now(timezone.utc);name=out/(start.strftime("%Y%m%dT%H%M%SZ")+".jsonl")
    print("Observation record:",name,flush=True)
    previous=None
    while True:
        now=time.time();rec={"checked":datetime.fromtimestamp(now,timezone.utc).isoformat(timespec="seconds")}
        if previous:rec["elapsed_since_previous_seconds"]=round(now-previous)
        try:rec.update(check())
        except (OSError,ValueError,subprocess.SubprocessError) as err:rec["error"]=type(err).__name__+": "+str(err)[:180]
        rec["finished"]=now>=end
        with name.open("a") as f:f.write(json.dumps(rec)+"\n");f.flush()
        if rec["finished"]:break
        previous=now
        time.sleep(max(0,min(now+opt.interval,end)-time.time()))
    print("Observation completed:",name,flush=True)
if __name__=="__main__":main()
