"""Open the independent FHB Nucleus under the current user's protected installation."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
import webbrowser

DEFAULT=Path.home()/"Library/Application Support/FHB Nucleus"
OWNER="tim@fasthomesell.com"


def issue(system,email):
    with sqlite3.connect(system/"nucleus.sqlite", timeout=20) as db:
        rows=db.execute("SELECT id,body FROM records WHERE entity='User' AND lower(json_extract(body,'$.email'))=lower(?)",(email,)).fetchall()
        if len(rows)!=1 or json.loads(rows[0][1]).get("status_pending_deletion"):
            raise ValueError("No eligible joined account for this email.")
        token=secrets.token_urlsafe(32)
        db.execute("DELETE FROM tickets WHERE expires_at<=?",(int(time.time()),))
        db.execute("INSERT INTO tickets VALUES(?,?,?)",(hashlib.sha256(token.encode()).hexdigest(),rows[0][0],int(time.time())+300))
    return token


def serve(system,port,origin):
    health=origin+"/healthz"
    def ready():
        try:
            with urllib.request.urlopen(health,timeout=2) as f:
                return json.load(f).get("instance")==instance
        except (OSError,ValueError):
            return False
    identity=system/"instance.id"
    if not identity.exists():
        try:
            with identity.open("x") as f: f.write(secrets.token_hex(24))
        except FileExistsError:
            pass
    instance=identity.read_text().strip()
    if ready():return
    node=Path.home()/"Library/Application Support/FHB Tools/node/bin/node"
    if not node.exists():
        found=shutil.which("node")
        if not found:raise ValueError("Install Node 24 before opening Nucleus.")
        node=Path(found)
    env={**os.environ,"FHB_NUCLEUS_SYSTEM":str(system),"FHB_NUCLEUS_PORT":str(port),"FHB_NUCLEUS_ORIGIN":origin}
    state=Path(os.environ.get("FHB_MACHINE_CONFIG",Path.home()/"Library/Application Support/FHB GitHub/machine.json"))
    if system == DEFAULT.resolve() and state.is_file():
        machine=json.loads(state.read_text())
        env.setdefault("FHB_NUCLEUS_REPORTS",str(Path(machine["vault"])/"FHB Operations/Reports"))
        env.setdefault("FHB_NUCLEUS_SIGNED_ENGINE",str(Path(machine["studio"])/"engine"))
        env.setdefault("FHB_NUCLEUS_SIGNED_HEALTH",str(Path(machine["runtime"])/"operations/signed-desk/schedule-health.json"))
        for key,name in (("FHB_RUNTIME","runtime"),("FHB_EXCHANGE","exchange"),("FHB_VAULT","vault"),("FHB_FOUNDATION","foundation")):
            env.setdefault(key,machine[name])
    with (system/"server.log").open("a") as log:
        child=subprocess.Popen([str(node),str(system/"server/main.mjs")],cwd=system,env=env,stdout=log,stderr=log,start_new_session=True)
    for _ in range(50):
        if ready():return
        if child.poll() is not None:break
        time.sleep(.15)
    raise RuntimeError("Nucleus could not start on the selected port. Check server.log.")


def main():
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("action",choices=["serve","open","issue"]);ap.add_argument("--system",type=Path,default=DEFAULT);ap.add_argument("--email",default=OWNER);ap.add_argument("--port",type=int,default=5797)
    args=ap.parse_args();system=args.system.expanduser().resolve()
    if not (system/"nucleus.sqlite").is_file() or not (system/"dist/index.html").is_file():ap.error("Import the data and build the Nucleus interface first.")
    origin=os.environ.get("FHB_NUCLEUS_ORIGIN",f"http://127.0.0.1:{args.port}")
    if args.action in ("open","serve"):serve(system,args.port,origin)
    if args.action in ("open","issue"):
        token=issue(system,args.email)
        address=origin+"/#fhb_ticket="+token
        if args.action=="open":webbrowser.open(address)
        else:print(address)


if __name__=="__main__":main()
