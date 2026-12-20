"""Native accelerated clock drill. Disposable CI only. No private data or live credentials."""
import os, subprocess, tempfile, time, sqlite3, json, threading
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
import refresh,learning_schedule as clock,raw
from psycopg.conninfo import make_conninfo
from storage import Brain

BASE=Path(__file__).resolve().parents[1]
def run(root):
    n8n=BASE/"runtime/node_modules/.bin/n8n"
    env=dict(HOME=str(root),PATH=os.environ["PATH"],GENERIC_TIMEZONE="America/Los_Angeles",
        N8N_LISTEN_ADDRESS="127.0.0.1",N8N_PORT="5893",N8N_RUNNERS_BROKER_PORT="5894",
        N8N_USER_FOLDER=str(root),N8N_DIAGNOSTICS_ENABLED="false",N8N_PERSONALIZATION_ENABLED="false",
        N8N_VERSION_NOTIFICATIONS_ENABLED="false",N8N_TEMPLATES_ENABLED="false")
    path=root/".n8n"/"database.sqlite"
    archive=root/'archive'
    for sub in ('raw','state','cases'):
        (archive/sub).mkdir(mode=0o700,parents=True)
    (root/'inbox').mkdir(mode=0o700)
    with closing(raw.Archive(archive/'raw')) as a:
        a.add('lead',{'id':'00000000-0000-4000-8000-000000000915','propertyLine1':'72 Synthetic Rd'},raw.iso())
    writer=Brain(make_conninfo(os.environ["BRAIN_TEST_DSN"],options="-c role=fhb_brain_writer"))
    plan=clock.PLAN
    tick=plan["nodes"][0]["parameters"]["rule"]["interval"][0]
    assert tick['expression']=="30 1,16,31,46 * * * *"
    tick["expression"]="*/12 * * * * *"  # only this copy, no change to checked-in schedule
    (root/'clock.json').write_text(json.dumps([plan]))
    def cli(*args):
        subprocess.run([str(n8n),*args],env=env,cwd=root,timeout=75,check=True)
    def read():
        return closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True))
    cli("import:workflow","--input="+str(root/'clock.json'))
    with read() as db:
        active,version=clock.inspect(db)
        assert not active and version
    cli("publish:workflow","--id="+clock.ID,"--versionId="+version)
    with read() as db:
        assert clock.inspect(db)[0]=={clock.ID:version}
    with refresh.Server(refresh.ADDR,refresh.Handler) as server:
        ids=[]
        def operation(execution):
            print('Received clock ID',execution,flush=True)
            out=refresh.run(writer,execution,vault=BASE/'vault',inbox=root/'inbox',archive=archive,catalog=root/'index.sqlite')
            ids.append(execution)
            return out
        server.operation=operation
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        service=subprocess.Popen([str(n8n),"start"],env=env,cwd=root)
        try:
            for _ in range(60):
                time.sleep(2)
                if service.poll() is not None:raise RuntimeError("stopped before clock")
                with read() as db:
                    done=db.execute("select id,status from execution_entity where workflowId=? and stoppedAt is not null order by id",(clock.ID,)).fetchall()
                    if len(done)>=1 and done[-1][1]!="success":
                        data=db.execute("select data from execution_data where executionId=?",(done[-1][0],)).fetchone()[0]
                        # Synthetic n8n sandbox only, allowlisted error indicators
                        print('Failure categories',[s for s in ('400','503','Blocked','ECONNREFUSED','SSRF','forbidden','timeout') if s in data])
                        raise RuntimeError('failed execution')
                    if len(done)<2:continue
                    receipt=clock.proof(db,datetime.now(timezone.utc))
                    assert receipt["counts"]["changed"]==0
                    assert len(ids)==len(set(ids)) and str(receipt["execution"])==ids[-1]
                    assert json.loads((archive/'state/refresh-receipt.json').read_bytes())['execution']==ids[-1]
                    print("Two native accelerated ticks, private receipt, PostgreSQL indexing and zero duplicate changes verified",receipt["counts"])
                    return
            raise RuntimeError("clock did not trigger twice")
        finally:
            service.terminate()
            try:service.wait(15)
            except subprocess.TimeoutExpired:
                service.kill();service.wait()
            server.shutdown()
if __name__=="__main__":
    if os.environ.get("GITHUB_ACTIONS")!="true" or os.environ.get("FHB_IDENTITY"):
        raise SystemExit("Isolated CI job only")
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as d:run(Path(d))
