"""Install just the portfolio workflow, or independently verify its actual n8n clock run."""
from datetime import timedelta
import fcntl
import gzip
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from daily_evidence import atomic, sha_file, stamp
from nightly_portfolio import WORKFLOW, business_date
from portfolio_seed import BASELINE_SHA256
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
SYSTEM = Path("/srv/fhb/system")
SCHEDULER = SYSTEM.parent / "scheduler"
ORACLE = ROOT / "deployment/oracle"
CLOUD = SYSTEM / "runtime-state/cloud-jobs"
PLAN = next(w for w in json.loads((ORACLE/"schedules.json").read_text()) if w["id"] == WORKFLOW)


def database():
    return sqlite3.connect((SCHEDULER/".n8n/database.sqlite").resolve(strict=True).as_uri()+"?mode=ro",uri=True)


def active(db):
    return dict(db.execute("select id,activeVersionId from workflow_entity where active=1"))


def version(db, column):
    if column not in {"versionId","activeVersionId"}:
        raise ValueError("Unexpected revision")
    row=db.execute("select h.versionId,h.nodes,h.connections,w.settings from workflow_entity w "
                   "join workflow_history h on h.workflowId=w.id and h.versionId=w."+column+" where w.id=?",
                   (WORKFLOW,)).fetchone()
    if row:
        settings=json.loads(row[3] or "{}")
        if (json.loads(row[1])==PLAN["nodes"] and json.loads(row[2])==PLAN["connections"]
                and all(settings.get(k)==v for k,v in PLAN["settings"].items())):
            return row[0]
    return None


def cli(*args):
    subprocess.run(["systemd-run","--quiet","--wait","--collect","--pipe","-p","User=fhb","-p","Group=fhb",
        "-p","UMask=0077","-p","WorkingDirectory="+str(ROOT),"-p","EnvironmentFile=/etc/fhb/n8n-host.env",
        "--setenv=N8N_USER_FOLDER="+str(SCHEDULER),"--setenv=N8N_CUSTOM_EXTENSIONS="+str(ORACLE),
        "--setenv=GENERIC_TIMEZONE=America/Los_Angeles","--setenv=N8N_LISTEN_ADDRESS=127.0.0.1",
        "--setenv=N8N_RUNNERS_BROKER_PORT=5691","--setenv=N8N_PORT=5692","--setenv=N8N_DIAGNOSTICS_ENABLED=false",
        "/usr/bin/env","node",str(ROOT/"runtime/node_modules/n8n/bin/n8n"),*args],check=True)


def install(seed_path):
    import pwd
    user=pwd.getpwnam("fhb")
    if sha_file(seed_path)!=BASELINE_SHA256:
        raise ValueError("Expected the verified December 3 exclusion file")
    target=CLOUD/"portfolio-write-history.json"
    if target.is_symlink() or (target.exists() and sha_file(target)!=sha_file(seed_path)):
        raise RuntimeError("Existing historical exclusions differ")
    if not target.exists():
        atomic(target,json.loads(seed_path.read_bytes()))
    os.chown(target,user.pw_uid,user.pw_gid);target.chmod(0o600)
    with database() as db:
        before=active(db)
        draft=version(db,"versionId")
    if not draft:
        exported=SCHEDULER/"nightly-portfolio-import.json"
        atomic(exported,[PLAN])
        os.chown(exported,user.pw_uid,user.pw_gid)
        cli("import:workflow","--input="+str(exported))
        with database() as db:
            draft=version(db,"versionId")
        if not draft:
            raise ValueError("Imported workflow differs from the approved clock")
    if before.get(WORKFLOW)!=draft:
        cli("publish:workflow","--id="+WORKFLOW,"--versionId="+draft)
        with (CLOUD/"operations-dm.lock").open("a") as a, (CLOUD/"execution.lock").open("a") as b:
            fcntl.flock(a,fcntl.LOCK_EX);fcntl.flock(b,fcntl.LOCK_EX)
            subprocess.run(["systemctl","restart","fhb-n8n"],check=True)
    with database() as db:
        after=active(db)
        if after!={**before,WORKFLOW:draft} or version(db,"activeVersionId")!=draft:
            raise RuntimeError("Scheduler publication or other active workflows changed")
    subprocess.run(["systemctl","is-active","--quiet","fhb-n8n"],check=True)
    print(json.dumps({"workflow":WORKFLOW,"version":draft,"active":True}))


def proof(db,folder,now):
    receipt=json.loads((folder/"last-complete.json").read_bytes())
    if receipt.get("business_date")!=business_date(now) or receipt.get("status")!="Completed":
        raise ValueError("Waiting for this business day's completed portfolio run")
    ver=version(db,"activeVersionId")
    if not ver or active(db).get(WORKFLOW)!=ver:
        raise ValueError("Nightly n8n clock is unpublished or differs from the reviewed version")
    rid=receipt["execution"]
    e=db.execute("select e.mode,e.status,e.workflowVersionId,e.startedAt,e.stoppedAt,d.data from execution_entity e "
                 "join execution_data d on d.executionId=e.id where e.workflowId=? and e.id=?",(WORKFLOW,rid)).fetchone()
    if not e or e[:3]!=("trigger","success",ver) or not e[4]:
        raise ValueError("Waiting for successful unattended execution of published workflow")
    tree=json.loads(e[5]);result=tree[int(tree[0]["resultData"])]
    names=set(tree[int(result["runData"])])
    clocks={n["name"] for n in PLAN["nodes"] if n["type"].endswith(".scheduleTrigger")}
    if len(clocks & names)!=1 or not stamp(e[3])-timedelta(seconds=2)<=stamp(receipt["started"])<=stamp(receipt["finished"])<=stamp(e[4])+timedelta(seconds=2):
        raise ValueError("Clock or receipt timing does not match")
    report=folder/(receipt["business_date"]+"."+rid+".json.gz")
    if report.name!=receipt["artifact"] or sha_file(report)!=receipt["sha256"]:
        raise ValueError("Portfolio report failed integrity check")
    with gzip.open(report,"rt",encoding="utf-8") as f:
        payload=json.load(f)
    if (payload["execution"]!=rid or payload["business_date"]!=receipt["business_date"]
            or payload["coverage"]["complete"] is not True or len(payload["lead_ids"])!=receipt["leads"]
            or len(payload["offers"])!=receipt["offer_observations"]):
        raise ValueError("Portfolio evidence or coverage differs from receipt")
    return {**receipt,"published_version":ver,"trigger":(clocks & names).pop()}


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:2]==["install"] and len(sys.argv)==3:
        install(Path(sys.argv[2]))
    elif sys.argv[1:]==["verify"]:
        with database() as conn:
            print(json.dumps(proof(conn,CLOUD/"nightly-portfolio",datetime.now(timezone.utc))))
    else:
        sys.exit("Expected install <verified seed file> or verify")
