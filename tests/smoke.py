"""Recover a fresh system and execute a fictional onboarding workflow and a handoff with native n8n."""
import json
import os
from pathlib import Path
import sqlite3
import socket
import subprocess
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from layout import ROOT
from restore import restore,environment
from enroll import validate_restored
with tempfile.TemporaryDirectory() as tmp:
    dest=Path(tmp)
    cfg=restore(dest,os.environ.get("FHB_N8N_BINARY",ROOT/"runtime/node_modules/.bin/n8n"),False)
    env=environment(cfg)
    with socket.socket() as broker:
        broker.bind(("127.0.0.1",0))
        env["N8N_RUNNERS_BROKER_PORT"]=str(broker.getsockname()[1])
    with sqlite3.connect((cfg["runtime"]/"n8n-data/.n8n/database.sqlite").as_uri()+"?mode=ro",uri=True) as db:
        count=db.execute("select count(*) from workflow_entity where active=0").fetchone()[0]
    assert count==len(list((ROOT/"n8n").glob("*.json"))),count
    deployment=json.loads((ROOT/"deployment/workflows.json").read_text())
    if all(not (w["active"] or w["archived"] or w["credential_bindings"] or w["published_definition"]) for w in deployment):
        assert validate_restored(cfg)
        note=cfg["vault"]/"FHB Home.md"
        original=note.read_text()
        note.write_text(original+"\nUnreviewed local edit\n")
        try:
            validate_restored(cfg)
        except ValueError as e:
            assert "FHB Home.md" in str(e)
        else:
            raise AssertionError("A changed recovery vault was accepted as an exact match")
        note.write_text(original)
    fake={"batch":"test","prepared":"2026-01-01T12:00:00Z","intake":[{"owner":"Sample trainer","action":"Confirm practice","evidence":"Sample internal note","due":"2026-01-03","status":"open","decision":"Cris","link":"Sample file"}]}
    (cfg["exchange"]/"input/handoffs.json").write_text(json.dumps(fake))
    for wid in ("FHBOnboarding001","FHBHandoff000001"):
        subprocess.run([str(cfg["binary"]),"execute","--id="+wid],capture_output=True,check=True,env=env)
    report=(cfg["exchange"]/"out/handoffs.md").read_text()
    assert "Cris decision · 1" in report and "Confirm practice" in report and "fhb-generated test" in report
    print("Fresh n8n import, onboarding execution and Cris handoff passed.")
    from signed_operation_drill import exercise
    exercise(cfg,env)
