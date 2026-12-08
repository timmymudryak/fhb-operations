"""Summarize only the confirmed, currently unresolved project-credit outage for Tim."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
import json
import sqlite3


def material(folder):
    path=folder/"openai-budget.sqlite"
    if not path.is_file() or path.is_symlink() or path.stat().st_mode & 0o077:return None
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        if "rejection_details" not in tables:return None
        latest=0
        if "successful" in tables:
            for (saved,) in db.execute("SELECT review_json FROM successful"):
                stamp=json.loads(saved).get("provider_receipt",{}).get("observed_at")
                if stamp:latest=max(latest,datetime.fromisoformat(stamp.replace("Z","+00:00")).timestamp())
        for at,detail in db.execute("SELECT at,diagnostics FROM rejection_details WHERE at>? ORDER BY at",(latest,)):
            data=json.loads(detail)
            if data.get("error_category")=="credit_balance_exhausted":
                return {"first_seen":at,"reason":"OpenAI reports that the PPC project's API credit balance is exhausted. "
                        "Transcript grading is queued. Oracle continues its regular PPC checks and retries automatically"}
    return None
