"""Install only the approved knowledge clock into FHB's existing n8n scheduler."""
from contextlib import closing, ExitStack
from datetime import datetime, timezone, timedelta
import fcntl
import json
import os
from pathlib import Path
import pwd
import sqlite3
import subprocess
import sys
import tempfile
from time import sleep
from urllib.request import urlopen

HOME=Path("/srv/fhb")
ROOT=HOME/"repo"
SCHED=HOME/"scheduler"
CLOUD=HOME/"system/runtime-state/cloud-jobs"
PLAN, = json.loads(Path(__file__).with_name("n8n-refresh.json").read_text())
ID="FHBOCIBrain00001"
STATE=Path("/var/lib/fhb-knowledge-clock")
RECEIPT=STATE/"prior.json"


def check(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def database():
    path=(SCHED/".n8n/database.sqlite").resolve(strict=True)
    return closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True))


def inspect(db):
    active=dict(db.execute("SELECT id,activeVersionId FROM workflow_entity WHERE active=1"))
    other=db.execute("SELECT 1 FROM workflow_entity WHERE name=? AND id<>?",(PLAN["name"],ID)).fetchone()
    check(not other, "Duplicate clock detected")
    row=db.execute("SELECT name,versionId,settings FROM workflow_entity WHERE id=?",(ID,)).fetchone()
    if not row:
        return active,None
    check(row[0]==PLAN["name"],"Clock ID belongs to a different workflow")
    history=db.execute("SELECT nodes,connections FROM workflow_history WHERE workflowId=? AND versionId=?",(ID,row[1])).fetchone()
    settings=json.loads(row[2] or "{}")
    exact=history and json.loads(history[0])==PLAN["nodes"] and json.loads(history[1])==PLAN["connections"]
    check(exact and all(settings.get(k)==v for k,v in PLAN["settings"].items()),"Different existing draft. Preserve it and review before upgrading.")
    return active,row[1]


def proof(db,now):
    active,version=inspect(db)
    check(version and active.get(ID)==version,"Not active with this published definition")
    row=db.execute("""SELECT e.id,e.status,e.workflowVersionId,e.stoppedAt,d.data
        FROM execution_entity e LEFT JOIN execution_data d ON d.executionId=e.id
        WHERE e.workflowId=? AND e.mode='trigger' AND e.stoppedAt IS NOT NULL
        ORDER BY e.id DESC LIMIT 1""",(ID,)).fetchone()
    check(row and row[1]=="success" and row[2]==version and row[4],"No successful latest scheduled execution of this release")
    stamp=datetime.fromisoformat(row[3].replace("Z","+00:00"))
    if not stamp.tzinfo:
        stamp=stamp.replace(tzinfo=timezone.utc)
    check(timedelta(0)<=now-stamp<=timedelta(minutes=21),"Latest scheduled execution is stale")
    tree=json.loads(row[4])
    def unpack(value):
        return tree[int(value)] if isinstance(value,str) and value.isdecimal() else value
    data=unpack(unpack(tree[0]["resultData"])["runData"])
    check(set(data)=={n["name"] for n in PLAN["nodes"]},"Missing native clock or refresh node")
    for name in data:
        runs=unpack(data[name])
        check(len(runs)==1 and not unpack(runs[0]).get("error"),"Failed or repeated node")
    output=unpack(unpack(unpack(data["Refresh approved sources"])[0])["data"])
    item=unpack(unpack(unpack(output["main"])[0])[0])
    counts=unpack(item["json"])
    check(counts.get("ok",True) is True, "Refresh failed")
    if "learning" in counts:
        counts=unpack(counts["learning"])
    check(type(counts.get("notes")) is int and counts["notes"]>0, "No indexed source count")
    summary={k:counts[k] for k in ("notes","events","verified_events","pending_events","procedures","conflicts","changed") if type(counts.get(k)) is int}
    return dict(id=ID,execution=row[0],version=version,completed_utc=stamp.astimezone(timezone.utc).isoformat(),counts=summary)


def cli(*args):
    subprocess.run(["systemd-run","--quiet","--wait","--collect","--pipe",
        "-p","User=fhb","-p","Group=fhb","-p","UMask=0077","-p","WorkingDirectory="+str(ROOT),
        "-p","EnvironmentFile=/etc/fhb/n8n-host.env","--setenv=N8N_USER_FOLDER="+str(SCHED),
        "--setenv=N8N_CUSTOM_EXTENSIONS="+str(ROOT/"deployment/oracle"),
        "--setenv=GENERIC_TIMEZONE=America/Los_Angeles","--setenv=N8N_LISTEN_ADDRESS=127.0.0.1",
        "--setenv=N8N_RUNNERS_BROKER_PORT=5691","--setenv=N8N_PORT=5692","--setenv=N8N_DIAGNOSTICS_ENABLED=false",
        "/usr/bin/env","node",str(ROOT/"runtime/node_modules/n8n/bin/n8n"),*args],check=True,stdout=subprocess.DEVNULL)


def ready():
    try:
        with urlopen("http://127.0.0.1:5678/healthz/readiness",timeout=2) as r:
            return r.status==200 and json.load(r).get("status")=="ok"
    except Exception:
        return False


def restart():
    subprocess.run(["systemctl","restart","fhb-n8n"],check=True)
    for _ in range(90):
        if ready():
            return
        sleep(2)
    raise RuntimeError("Scheduler readiness check failed")


def import_once():
    owner=pwd.getpwnam("fhb")
    fd,name=tempfile.mkstemp(prefix="knowledge-",suffix=".json",dir=SCHED)
    try:
        with os.fdopen(fd,"w") as out:
            json.dump([PLAN],out);out.flush()
            os.fchown(out.fileno(),owner.pw_uid,owner.pw_gid)
        cli("import:workflow","--input="+name)
    finally:
        os.unlink(name)


def switch(target):
    if target:
        cli("publish:workflow","--id="+ID,"--versionId="+target)
    else:
        cli("unpublish:workflow","--id="+ID)


def idle():
    with database() as db:
        check(not db.execute("SELECT 1 FROM execution_entity WHERE status IN ('running','new') LIMIT 1").fetchone(),"Scheduler busy, retry in a quiet interval")
    with ExitStack() as locks:
        for name in ["operations-dm.lock","execution.lock","primary-backup.lock","nightly-portfolio/run.lock","daily-evidence/scan.lock"]:
            path=CLOUD/name
            if path.exists():
                f=locks.enter_context(open(path,"rb",opener=lambda p,flags:os.open(p,flags|os.O_NOFOLLOW)))
                fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        restart()


def change(rollback=False):
    check(os.geteuid()==0 and PLAN["id"]==ID and not PLAN["active"],"Use reviewed installer as root on Oracle")
    check(ready(), "Existing scheduler unavailable")
    with database() as db:
        prior,draft=inspect(db)
    if not rollback and not draft:
        import_once()
        with database() as db:
            current,draft=inspect(db)
        check(current==prior and draft,"Unexpected workflow or version after import")
    target=draft
    if rollback:
        receipt=json.loads(RECEIPT.read_text())
        check(receipt["version"]==draft and receipt["id"]==ID,"Rollback receipt mismatch")
        target=receipt["previous"]
    if target!=prior.get(ID):
        check(prior.get(ID) in (None,draft),"Separate published version must be reviewed first")
        if not rollback:
            RECEIPT.write_text(json.dumps({"id":ID,"previous":prior.get(ID),"version":draft}))
        expected={k:v for k,v in prior.items() if k!=ID}
        if target:
            expected[ID]=target
        restarted=False
        try:
            switch(target)
            with database() as db:
                check(inspect(db)[0]==expected,"Unexpected scheduler version change")
            idle()
            restarted=True
            with database() as db:
                check(inspect(db)[0]==expected,"Clock readback mismatch")
        except Exception:
            switch(prior.get(ID))
            if restarted or not ready():
                restart()
            with database() as db:
                check(inspect(db)[0]==prior,"Verify prior versions after rollback")
            raise
    return {"id":ID,"published_version":target,"scheduler_ready":ready(),"clock_proof":"verify separately"}


if __name__=="__main__":
    os.umask(0o077)
    if sys.argv[1:]==["verify"]:
        with database() as db:
            print(json.dumps(proof(db,datetime.now(timezone.utc))))
    elif sys.argv[1:] in (["install"],["rollback"]):
        STATE.mkdir(mode=0o700,exist_ok=True)
        with (STATE/"installer.lock").open("a") as f:
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            print(json.dumps(change(sys.argv[1]=="rollback")))
    else:
        sys.exit("install | verify | rollback")
