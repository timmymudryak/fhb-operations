"""Run the n8n signed desk when a business checkpoint comes due on the authorized host."""
import argparse
from datetime import datetime,time,timedelta,timezone
import json
import os
from subprocess import TimeoutExpired
from zoneinfo import ZoneInfo

from case_drafting import publish
from run import lock,read_json,save_json
from signed_desk import WORK,refresh,reviewed,timestamp

PACIFIC=ZoneInfo("America/Los_Angeles")
HEALTH=WORK/"schedule-health.json"

def due_time(now,last_check,decisions):
    captured=timestamp(last_check["captured_at"]) if last_check.get("captured_at") else None
    if not captured:return now,"First signed-deal capture"
    day=now.astimezone(PACIFIC).date()
    slots=[datetime.combine(day+timedelta(days=n),time(hour),tzinfo=PACIFIC).astimezone(timezone.utc)
           for n in (-1,0,1) for hour in (8,14)]
    latest=max(t for t in slots if t<=now)
    candidates=[(latest if latest>captured else min(t for t in slots if t>now),"Regular signed-deal check")]
    for row in decisions.values():
        if row.get("monitoring")=="released" or not row.get("review_after"):continue
        at=timestamp(row["review_after"])
        if at>captured:candidates.append((at,"Dated deal checkpoint"))
    for item in last_check.get("needs_review",[]):
        if not item.get("source_complete"):candidates.append((captured+timedelta(minutes=15),"Retry an incomplete Leo read"))
        elif decisions.get(item["lead_id"],{}).get("priority")=="immediate":
            candidates.append((captured+timedelta(minutes=30),"Recheck an immediate unresolved file"))
    return min(candidates)

def report(now,last,status,at,reason,**extra):
    return {"status":status,"checked":now.isoformat(),"lastCapture":last.get("captured_at"),
            "verified":last.get("verified"),"monitored":last.get("checked"),"awaitingReview":len(last.get("needs_review",[])),
            "nextCheck":at.isoformat(),"reason":reason,**extra}

def tick(force=False):
    now=datetime.now(timezone.utc)
    def latest():return read_json(WORK/"last-check.json") if (WORK/"last-check.json").is_file() else {}
    with lock():
        last=latest();at,reason=due_time(now,last,reviewed())
        prior=read_json(HEALTH) if HEALTH.is_file() else {}
        retry=prior.get("retryAfter")
        if not force and retry and timestamp(retry)>now and prior.get("lastCapture")==last.get("captured_at"):
            return prior
        if not force and at>now:
            status=report(now,last,"Scheduled",at,reason)
        else:
            try:
                last=refresh()
                issue=None
                try:publish()
                except (RuntimeError,OSError,ValueError):issue="The draft note needs a separate refresh."
                now=datetime.now(timezone.utc)
                at,reason=due_time(now,last,reviewed())
                status=report(now,last,"Checked",at,reason)
                if issue:status["draftIssue"]=issue
            except (RuntimeError,OSError,ValueError,TimeoutError,TimeoutExpired,KeyError):
                retry=now+timedelta(minutes=5)
                status=report(now,last,"Read failed",retry,"Retry the authorized Leo check",retryAfter=retry.isoformat())
        save_json(HEALTH,status)
        return status

if __name__=="__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--now",action="store_true")
    args=parser.parse_args()
    try:out=tick(args.now)
    except RuntimeError as e:
        if "Another FHB refresh" not in str(e):raise
        out={"status":"Another check is running"}
    print(json.dumps(out))
