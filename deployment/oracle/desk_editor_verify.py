"""Run on Oracle to verify the private editing desk without changing its saved workflows."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import select
import sqlite3
import subprocess
import sys
import tempfile
import time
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
    package = HOST / "repo/runtime/node_modules/n8n/package.json"
    version = settings.get("versionCli") or json.loads(package.read_text())["version"]
    return {"ready":True,"editor_html":True,"n8n_version":version,
            "native_owner_signup":settings.get("userManagement",{}).get("showSetupOnFirstLoad")}


USE_MARK = Path("/run/fhb-desk-editor-use/last-use")
IDLE_SECONDS = 10 * 60


def record_use():
    USE_MARK.write_text(str(time.monotonic()))


def editor_is_idle():
    # Count the loopback client side as well, so short requests remain visible
    # through normal TCP connection teardown after a browser closes its connection.
    port = f"{5783:04X}"
    for source in (Path("/proc/net/tcp"), Path("/proc/net/tcp6")):
        if not source.exists():
            continue
        for row in source.read_text().splitlines()[1:]:
            _, local, remote, state, *_ = row.split()
            if state not in {"0A", "07"} and port in (local.rsplit(":", 1)[1], remote.rsplit(":", 1)[1]):
                record_use()
                return False
    try:
        previous = float(USE_MARK.read_text())
    except (FileNotFoundError, ValueError):
        record_use()
        return False
    return time.monotonic() - previous >= IDLE_SECONDS


def wait_native():
    # Let systemd finish starting only when the native UI and database are ready.
    until = time.monotonic() + 15 * 60
    url = "http://127.0.0.1:5783/healthz/readiness"
    while time.monotonic() < until:
        try:
            with urlopen(url, timeout=4) as response:
                if response.status == 200 and json.load(response).get("status") == "ok":
                    record_use()
                    return {"private_backend_ready":True}
        except (OSError, ValueError):
            pass
        time.sleep(3)
    raise TimeoutError("The Oracle editor did not become ready during its cold-start window")


def native_roundtrip():
    # Run only on a disposable SQLite clone, under the isolated editor account.
    if pwd.getpwuid(os.geteuid()).pw_name!="fhb-editor":
        raise PermissionError("Run the native save exercise as the isolated editor")
    with tempfile.TemporaryDirectory(dir="/var/lib/fhb-editor") as temporary:
        outer=Path(temporary);private=outer/".n8n";private.mkdir(mode=0o700)
        baseline=capture(DATA/"database.sqlite",private/"database.sqlite")
        # This manual-only verification workflow has no credentials. n8n issues
        # a disposable local key when opening the copied database.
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


def cli_render():
    # Mount a disposable output over the production output directory in the test
    # unit. Only render into that scratch mount, using a clone of the real database.
    if pwd.getpwuid(os.geteuid()).pw_name != "fhb":
        raise PermissionError("Use the original CLI account")
    exchange = HOST / "system/exchange"
    output = exchange / "out"
    shadow = Path(os.environ["FHB_PROOF_OUT"])
    if (not shadow.is_relative_to(Path("/run")) or not output.samefile(shadow)
            or shadow.stat().st_uid != os.geteuid() or any(output.iterdir())):
        raise ValueError("An empty private output mount is required")
    info = Path("/proc/self/mountinfo").read_text().splitlines()
    if not any(row.split()[4] == str(output) for row in info):
        raise ValueError("The real report output must be shadowed")
    batch = json.loads((exchange / "input/health.json").read_bytes())["batch"]
    machine = HOST / "system"
    cfg = {key: Path(value) for key, value in json.loads((machine / "machine.json").read_bytes()).items()}
    sys.path.insert(0, str(HOST / "repo/scripts"))
    from restore import installation_variables

    with tempfile.TemporaryDirectory(dir=shadow) as temporary:
        home = Path(temporary) / "n8n-data/.n8n"
        home.mkdir(mode=0o700, parents=True)
        capture(DATA / "database.sqlite", home / "database.sqlite")
        with (DATA / "config").open() as original:
            if not json.load(original).get("encryptionKey"):
                raise ValueError("The existing CLI could not load its native settings")
        # Use the installed production renderer, including its Oracle timeout and
        # ephemeral broker. The cloned runtime and the mounted output are private.
        os.environ.update(installation_variables(cfg), FHB_CLOUD_SYSTEM=str(machine),
                          FHB_RUNTIME=temporary, PATH="/usr/local/bin:/usr/bin:/bin")
        sys.path.insert(0, str(Path(cfg["studio"]) / "engine"))
        from run import n8n
        started = time.monotonic()
        n8n("execute", "--id=FHBHealth0000001")
        seconds = round(time.monotonic() - started, 1)
        report = (output / "health.md").read_text()
        if not report.startswith("<!-- fhb-generated "+batch+" -->\n") or "# Source coverage and freshness\n" not in report:
            raise ValueError("The report failed its native batch or title check")
    return {"native_cli_render":True,"batch_verified":True,"business_records_written":0,
            "elapsed_seconds":seconds}


def wal_rollover():
    # Recreate the actual ACLs on a small disposable database. Force the editor
    # to create new WAL files and verify the normal CLI can write and back up.
    if os.geteuid() != 0:
        raise PermissionError("Use the service manager for the two-account rollover test")
    producer = pwd.getpwnam("fhb")
    editor = pwd.getpwnam("fhb-editor")

    def run_as(account, script, folder, wait=True):
        command = ["/usr/bin/python3", "-I", "-c", script]
        options = {"user":account.pw_uid, "group":account.pw_gid, "extra_groups":[],
                   "cwd":folder, "umask":0o077, "text":True}
        if wait:
            return subprocess.run(command, check=True, capture_output=True, **options)
        return subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, **options)

    def clone_acl(source, target):
        acl = subprocess.check_output(["getfacl", "-cp", str(source)])
        subprocess.run(["setfacl", "--set-file=-", str(target)], input=acl, check=True)

    with tempfile.TemporaryDirectory(dir="/run") as temporary:
        folder = Path(temporary)
        os.chown(folder, producer.pw_uid, producer.pw_gid)
        clone_acl(DATA, folder)
        run_as(producer, "import sqlite3; c=sqlite3.connect('probe.sqlite'); "
               "c.execute('PRAGMA journal_mode=WAL'); c.execute('CREATE TABLE proof(n)'); c.close()", folder)
        db = folder / "probe.sqlite"
        clone_acl(DATA / "database.sqlite", db)
        writer = run_as(editor, "import sqlite3,sys; c=sqlite3.connect('probe.sqlite'); "
                        "c.execute('INSERT INTO proof VALUES(1)'); c.commit(); "
                        "print('ready',flush=True); sys.stdin.readline(); c.close()", folder, wait=False)
        try:
            if not select.select([writer.stdout], [], [], 10)[0] or writer.stdout.readline().strip() != "ready":
                raise ValueError("The editor could not open the recreated database")
            if any((folder / ("probe.sqlite-"+suffix)).stat().st_uid != editor.pw_uid for suffix in ("wal","shm")):
                raise ValueError("The editor did not create the new SQLite sidecars")
            run_as(producer, "import sqlite3; c=sqlite3.connect('probe.sqlite'); "
                   "c.execute('INSERT INTO proof VALUES(2)'); c.commit(); b=sqlite3.connect(':memory:'); "
                   "c.backup(b); assert b.execute('SELECT sum(n) FROM proof').fetchone()==(3,); "
                   "assert c.execute('PRAGMA wal_checkpoint(PASSIVE)').fetchone()[0]==0; c.close()", folder)
        finally:
            writer.communicate(input="close\n", timeout=15)
        if writer.returncode:
            raise ValueError("The native editor could not close the recreated database")
    return {"editor_created_new_wal_and_shm":True, "fhb_write_backup_and_checkpoint":True}


def verify_backup_read():
    if pwd.getpwuid(os.geteuid()).pw_name!="fhb":
        raise PermissionError("Run the database backup check as the real backup account")
    with tempfile.TemporaryDirectory() as folder:
        return capture(DATA/"database.sqlite",Path(folder)/"backup.sqlite")


if __name__=="__main__":
    os.umask(0o077)
    if sys.argv[1] == "idle":
        sys.exit(0 if editor_is_idle() else 1)
    if sys.argv[1]=="snapshot":
        with connect(DATA/"database.sqlite") as db:result={"editor":view(db),"scheduler":active_scheduler()}
    elif sys.argv[1]=="backup-read":result=verify_backup_read()
    elif sys.argv[1]=="native-roundtrip":result=native_roundtrip()
    elif sys.argv[1]=="cli-render":result=cli_render()
    elif sys.argv[1]=="wal-rollover":result=wal_rollover()
    elif sys.argv[1]=="health":result=health()
    elif sys.argv[1]=="wait-native":result=wait_native()
    else:raise ValueError("Unexpected editor verification mode")
    print(json.dumps(result))
