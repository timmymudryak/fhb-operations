"""Run on Oracle to verify the private editing desk without changing its saved workflows."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import sqlite3
import subprocess
import sys
import tempfile
from urllib.request import urlopen

HOST = Path("/srv/fhb")
DATA = HOST / "system/runtime-state/n8n-data/.n8n"
SCHEDULER = HOST / "scheduler/.n8n/database.sqlite"
NODE = "/usr/local/bin/node"
CLI = str(HOST / "repo/runtime/node_modules/n8n/bin/n8n")
FIELDS = "id,name,nodes,connections,settings,active,versionId,activeVersionId"


def digest(rows):
    return hashlib.sha256(json.dumps(rows, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def connect(path):
    return sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)


def view(db):
    definitions = db.execute("SELECT "+FIELDS+" FROM workflow_entity ORDER BY id").fetchall()
    return {"workflow_count":len(definitions),"active_count":sum(row[5] for row in definitions),
            "workflow_definitions_sha256":digest(definitions),
            "credentials":db.execute("SELECT count(*) FROM credentials_entity").fetchone()[0],
            "owner_configured":db.execute("SELECT value FROM settings WHERE key='userManagement.isInstanceOwnerSetUp'").fetchone()[0]=="true",
            "configured_users":db.execute("SELECT count(*) FROM user WHERE email IS NOT NULL AND password IS NOT NULL").fetchone()[0]}


def capture(source,target):
    with connect(source) as live, sqlite3.connect(target) as restored:
        live.backup(restored)
        if restored.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:
            raise ValueError("Restored database failed integrity check")
        return view(restored)


def active_scheduler():
    with connect(SCHEDULER) as db:
        rows=db.execute("SELECT id,activeVersionId FROM workflow_entity WHERE active=1 ORDER BY id").fetchall()
    return {"active_workflows":len(rows),"active_versions_sha256":digest(rows)}


def api(path):
    with urlopen("http://127.0.0.1:5783"+path,timeout=5) as response:
        if response.status!=200:
            raise ValueError("Editing desk unavailable")
        return response.read(2*1024*1024)


def health():
    readiness=json.loads(api("/healthz/readiness"))
    settings=json.loads(api("/rest/settings"))["data"]
    if readiness.get("status")!="ok" or b"<html" not in api("/").lower():
        raise ValueError("Editing desk not ready")
    return {"ready":True,"editor_html":True,"n8n_version":settings.get("versionCli"),
            "native_owner_signup":settings.get("userManagement",{}).get("showSetupOnFirstLoad")}


def native_roundtrip():
    # Run only on a disposable SQLite clone, under the isolated editor account.
    if pwd.getpwuid(os.geteuid()).pw_name!="fhb-editor":
        raise PermissionError("Run the native save exercise as the isolated editor")
    with tempfile.TemporaryDirectory(dir="/var/lib/fhb-editor") as temporary:
        outer=Path(temporary);private=outer/".n8n";private.mkdir(mode=0o700)
        baseline=capture(DATA/"database.sqlite",private/"database.sqlite")
        src=(DATA/"config").read_bytes()
        (private/"config").write_bytes(src)
        del src
        probe="FhbDeskDraftProof"
        with connect(private/"database.sqlite") as db:
            if db.execute("SELECT count(*) FROM workflow_entity WHERE id=?",(probe,)).fetchone()[0]:
                raise ValueError("Disposable test identity already exists")
        draft={"id":probe,"name":"Disposable draft recovery check","nodes":[
            {"parameters":{},"id":"f6c2c31c-6064-4df3-aed5-86b5e6c1aabe","name":"Manual trigger",
             "type":"n8n-nodes-base.manualTrigger","typeVersion":1,"position":[0,0]}],"connections":{},
             "settings":{"executionOrder":"v1"},"active":False}
        target=outer/"probe.json";target.write_text(json.dumps([draft]))
        env={"PATH":"/usr/local/bin:/usr/bin:/bin","HOME":temporary,"N8N_USER_FOLDER":temporary,
             "N8N_DIAGNOSTICS_ENABLED":"false","N8N_VERSION_NOTIFICATIONS_ENABLED":"false",
             "NODE_OPTIONS":"--max-old-space-size=288"}
        imported=subprocess.run([NODE,CLI,"import:workflow","--input="+str(target)],cwd=temporary,env=env,
                                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=300)
        if imported.returncode:
            raise RuntimeError("Disposable native import failed with exit "+str(imported.returncode))
        rebuilt=outer/"restored.sqlite"
        snapshot=capture(private/"database.sqlite",rebuilt)
        with connect(rebuilt) as db:
            name,nodes,active=db.execute("SELECT name,nodes,active FROM workflow_entity WHERE id=?",(probe,)).fetchone()
            if (name!=draft["name"] or json.loads(nodes)!=draft["nodes"] or active or
                    snapshot["workflow_count"]!=baseline["workflow_count"]+1 or snapshot["active_count"]!=0):
                raise ValueError("Recovered draft differs")
            recovered=db.execute("SELECT "+FIELDS+" FROM workflow_entity WHERE id<>? ORDER BY id",(probe,)).fetchall()
            if digest(recovered)!=baseline["workflow_definitions_sha256"]:
                raise ValueError("Native import changed existing draft definitions")
        return {"native_draft_saved":True,"restored_draft_verified":True,"original_drafts_identical":True,
                "live_records_written":0}


def verify_backup_read():
    if pwd.getpwuid(os.geteuid()).pw_name!="fhb":
        raise PermissionError("Run the database backup check as the real backup account")
    with tempfile.TemporaryDirectory() as folder:
        return capture(DATA/"database.sqlite",Path(folder)/"backup.sqlite")


if __name__=="__main__":
    os.umask(0o077)
    if sys.argv[1]=="snapshot":
        with connect(DATA/"database.sqlite") as db:result={"editor":view(db),"scheduler":active_scheduler()}
    elif sys.argv[1]=="backup-read":result=verify_backup_read()
    elif sys.argv[1]=="native-roundtrip":result=native_roundtrip()
    elif sys.argv[1]=="health":result=health()
    else:raise ValueError("Unexpected editor verification mode")
    print(json.dumps(result))
