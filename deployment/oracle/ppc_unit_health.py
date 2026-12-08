"""Independent read-only observation of the production PPC nightly service and its timer."""
from datetime import datetime, time, timedelta, timezone
import os
import subprocess
from zoneinfo import ZoneInfo

SERVICE="fhb-ppc-nightly.service"
TIMER="fhb-ppc-nightly.timer"
PACIFIC=ZoneInfo("America/Los_Angeles")
FIELDS=("Id","LoadState","ActiveState","Result","ExecMainCode","ExecMainStatus","ExecMainStartTimestamp",
        "ExecMainExitTimestamp","StateChangeTimestamp","LastTriggerUSec","UnitFileState")
GRACE=timedelta(minutes=10)
MAX_RUN=timedelta(hours=4,minutes=10)  # deployed TimeoutStartSec=4h, plus poll/manager latency


def read_units():
    result=subprocess.run(["/usr/bin/systemctl","show","--no-pager","--property="+",".join(FIELDS),SERVICE,TIMER],
                          capture_output=True,text=True,timeout=10,
                          env={**os.environ,"TZ":"UTC","LC_ALL":"C","SYSTEMD_COLORS":"0"})
    units={}
    for block in result.stdout.strip().split("\n\n"):
        record=dict(line.split("=",1) for line in block.splitlines() if "=" in line)
        if record.get("Id") in (SERVICE,TIMER):
            units[record["Id"]]=record
    if set(units)!={SERVICE,TIMER} or any(not v.get("LoadState") for v in units.values()):
        raise RuntimeError("Oracle could not read the PPC nightly systemd units")
    return units


def system_stamp(value):
    if not value or value=="n/a":return 0
    # systemctl presents wall time in the explicitly requested English/UTC environment.
    return int(datetime.strptime(value,"%a %Y-%m-%d %H:%M:%S %Z").replace(tzinfo=timezone.utc).timestamp())


def health_stamp(health):
    value=health.get("last_seen") or health.get("started")
    if not value:return 0
    try:
        stamp=datetime.fromisoformat(value.replace("Z","+00:00"))
        return int(stamp.timestamp()) if stamp.tzinfo is not None else 0
    except (ValueError,AttributeError):
        return 0


def due_by(now):
    moment=datetime.fromtimestamp(now,timezone.utc)
    local=moment.astimezone(PACIFIC)
    target=datetime.combine(local.date(),time(21),PACIFIC)
    if moment<target+GRACE:
        target=datetime.combine(local.date()-timedelta(days=1),time(21),PACIFIC)
    return int(target.timestamp())


def unit_condition(units, health, now):
    """Return an actual unreported failure, a good completion, or a quiet in-flight observation."""
    svc,timer=units[SERVICE],units[TIMER]
    start=system_stamp(svc.get("ExecMainStartTimestamp")); end=system_stamp(svc.get("ExecMainExitTimestamp"))
    trigger=system_stamp(timer.get("LastTriggerUSec"))
    change=system_stamp(svc.get("StateChangeTimestamp"))
    running=svc.get("ActiveState") in {"activating","active","reloading","deactivating"}
    health_time=health_stamp(health)
    due=due_by(now)
    def failure(reason,at):
        return {"state":"failed","reason":reason,"at":int(at) or int(now)}
    if running:
        if start and now-start>MAX_RUN.total_seconds():
            return failure("The nightly PPC service is still running beyond its four-hour time limit",start)
        return {"state":"running"}
    result=svc.get("Result")
    bad=svc.get("ActiveState")=="failed" or result not in (None,"","success")
    handled=health.get("state") in {"failed","access_blocked"}
    # A dated application failure for THIS invocation describes the cause better.
    if bad:
        if handled and start and start<=health_time<=(end or now)+2:
            return {"state":"application_failure","at":health_time}
        reasons={"timeout":"Oracle timed out the nightly PPC service",
                 "signal":"A system signal terminated the nightly PPC service",
                 "core-dump":"The nightly PPC process crashed",
                 "oom-kill":"Oracle terminated the nightly PPC service for insufficient memory",
                 "exit-code":"The nightly PPC service exited unsuccessfully before it saved a failure report"}
        return failure(reasons.get(result,"The nightly PPC service failed before it saved a failure report"),end or change or start)
    # Use the later start only when the process actually completed normally.
    success=bool(end and end>=start and str(svc.get("ExecMainCode"))=="1" and str(svc.get("ExecMainStatus"))=="0")
    # systemd may forget the previous process across reboots. A durable, dated
    # application completion still covers that night unless a newer invocation failed.
    if health.get("state")=="completed" and health_time>=due and health_time>=start-2:
        return {"state":"completed","at":max(health_time,end if success else 0)}
    if handled and health_time>=due:
        return {"state":"application_failure","at":health_time}
    if timer.get("LoadState")!="loaded" or timer.get("ActiveState")!="active" or trigger<due:
        return failure("The scheduled 9 p.m. Pacific PPC check did not run; Oracle has no completed check for that night",due)
    if svc.get("LoadState")!="loaded" or start<due:
        return failure("The nightly PPC timer fired, but Oracle did not start its grading service",due)
    return failure("The nightly PPC service did not save a completed check for that night",end or start or due)
