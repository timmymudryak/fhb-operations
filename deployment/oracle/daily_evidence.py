"""Run the two read-only field scans once per Pacific date on the private n8n host."""
import argparse
from contextlib import contextmanager
from datetime import datetime, time, timedelta, timezone
import fcntl
import gzip
import hashlib
import importlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import tempfile
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "outputs/FHB Operations Studio/engine"))
from leo_http import ROUTES, direct_reader

WORKFLOW = "FHBOCIEvidence01"
PACIFIC = ZoneInfo("America/Los_Angeles")
DAILY_TIME = time(5, 38)
SOURCES = {"acquisitions": "field_evidence", "transactions": "transaction_evidence"}
READS = frozenset(name for name in ROUTES if name.endswith(("_get", "_list")) or name == "leo_reports_active_deals")
ALLOWED_MODES = {"trigger", "manual", "cli"}

def utc_now():
    return datetime.now(timezone.utc)

def native_workflow():
    schedules = json.loads(Path(__file__).with_name("schedules.json").read_text())
    return next(w for w in schedules if w["id"] == WORKFLOW)

def sha_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()

def scan_generation():
    """Fingerprint installed evidence code only, including optional-rule availability."""
    oracle=Path(__file__).resolve().parent
    inputs={name:oracle/name for name in ("daily_evidence.py","field_evidence.py","transaction_evidence.py",
                                         "original_evidence.py","underwriting_slack.py","cris_handoffs.py")}
    inputs["leo_http.py"]=ROOT/"outputs/FHB Operations Studio/engine/leo_http.py"
    manifest={name:sha_file(p) if p.is_file() else None for name,p in inputs.items()}
    return hashlib.sha256(json.dumps(manifest,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def atomic(path, value, *, compressed=False):
    """Publish an owner-only file after flushing it. A killed worker cannot truncate a receipt."""
    handle, tempname = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(handle,"wb") as raw:
            if compressed:
                with gzip.GzipFile(fileobj=raw,mode="wb",mtime=0,compresslevel=3) as dest:
                    with io.TextIOWrapper(dest,encoding="utf-8") as writer:
                        json.dump(value,writer,ensure_ascii=False,separators=(",",":"),allow_nan=False)
            else:
                raw.write(json.dumps(value,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf-8"))
            raw.flush()
            os.fsync(raw.fileno())
        os.replace(tempname,path)
        directory = os.open(path.parent,os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(tempname).unlink(missing_ok=True)

@contextmanager
def publication(cloud):
    # Five-minute TC and showing work uses this exact lock. Potentially slow
    # Leo reads happen outside it; the only writer here publishes private state.
    with (cloud/"operations-dm.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        yield

def prior_report(folder, name, entry):
    if not entry:
        return {}
    expected = entry["date"]+"."+entry["execution"]+"."+name+".json.gz"
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.\d+\.(acquisitions|transactions)\.json\.gz",expected) or entry["artifact"] != expected:
        raise ValueError("Invalid evidence receipt path")
    path = folder/expected
    if sha_file(path) != entry["sha256"]:
        raise ValueError("Saved field evidence did not pass its checksum")
    with gzip.open(path,"rt",encoding="utf-8") as f:
        return json.load(f)

def validate_result(result):
    if (not isinstance(result,dict) or not isinstance(result.get("candidates"),list)
            or not isinstance(result.get("holds"),list) or not isinstance(result.get("coverage"),dict)
            or type(result["coverage"].get("complete")) is not bool):
        raise ValueError("Scanner returned an invalid evidence receipt")

def reader_for_host():
    reader = None
    def fetch(name, params):
        nonlocal reader
        if name not in READS:
            raise ValueError("Daily evidence permits only known Leo reads")
        if reader is None:
            reader = direct_reader(Path(os.environ["FHB_LEO_READ_KEY_FILE"]))
        return reader(name,params)
    return fetch

def scan_module(name, fetch, now, previous):
    return importlib.import_module(SOURCES[name]).scan(fetch,now,previous)

def refresh_slack(cloud):
    if not (cloud/"underwriting-slack/index.json").is_file():
        return {"status":"No retained Slack index"}
    try:
        from underwriting_slack import sync
        result=sync()
        safe={"status":result["status"]}
        if not isinstance(safe["status"],str) or len(safe["status"])>100:
            raise ValueError("Unexpected Slack coverage status")
        for key in ("threads","refreshed","unchanged","excluded","unmatched_parents"):
            if key in result:
                if type(result[key]) is not int or result[key]<0:
                    raise ValueError("Unexpected Slack coverage count")
                safe[key]=result[key]
        if result.get("captured_at"):
            stamp(result["captured_at"])
            safe["captured_at"]=result["captured_at"]
        return safe
    except Exception as error:
        out={"status":"Slack read incomplete","error":type(error).__name__}
        delay=getattr(error,"seconds",None)
        if type(delay) is int and 0<delay<=7*86400:out["retry_after"]=delay
        return out

def slack_revision(cloud):
    path=cloud/"underwriting-slack/index.json"
    if not path.exists():
        return None
    index=json.loads(path.read_bytes())
    # Root association, content and exclusion matter to acquisitions. Clock
    # markers and rotation progress alone do not require rereading Leo.
    rows=[(ts,r.get("sha256"),r.get("excluded")) for ts,r in sorted(index.get("threads",{}).items())]
    return hashlib.sha256(json.dumps([index.get("by_lead",{}),rows],sort_keys=True).encode()).hexdigest()

def slack_complete(status):
    return status in {"Current matched threads","Current today","Historical archive only","No retained Slack index"}

def run(cloud, mode, execution, fetch, *, scan=scan_module, clock=utc_now):
    if mode not in ALLOWED_MODES or not re.fullmatch(r"[1-9]\d*",execution):
        raise ValueError("Unexpected n8n execution identity")
    if mode != "trigger":
        return {"status":"Awaiting scheduled trigger","workflow":WORKFLOW,"writes":0}
    cloud.mkdir(mode=0o700,parents=True,exist_ok=True)
    folder=cloud/"daily-evidence"
    folder.mkdir(mode=0o700,exist_ok=True)
    with (folder/"scan.lock").open("a") as singleton:
        try:
            fcntl.flock(singleton,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            return {"status":"Already running","workflow":WORKFLOW,"writes":0}
        start=clock()
        local=start.astimezone(PACIFIC)
        day=local.date().isoformat()
        state_path=folder/"state.json"
        health_path=folder/"health.json"
        state=json.loads(state_path.read_text()) if state_path.exists() else {"sources":{}}
        generation=scan_generation()
        completed=state.get("last_complete") or {}
        if completed.get("date") == day and completed.get("generation") == generation:
            return {"status":"Already checked today","date":day,"completed_execution":completed["execution"],"writes":0}
        if completed and local.time() < DAILY_TIME and state.get("attempt_date") != day:
            return {"status":"Scheduled","date":day,"writes":0}
        if (state.get("attempt_date") == day and state.get("attempt_generation") == generation
                and state.get("retry_at") and start < datetime.fromisoformat(state["retry_at"])):
            return {"status":"Retry scheduled","date":day,"retry_at":state["retry_at"],"writes":0}
        if any(folder.glob(day+"."+execution+".*")):
            raise ValueError("A past execution owns these immutable evidence receipts")
        receipt={"generation":generation,"workflow":WORKFLOW,"execution":execution,"mode":mode,"date":day,"started_at":start.isoformat(),
                 "status":"Running","writes":0,"sources":{}}
        with publication(cloud):
            receipt["protected_at"]=clock().isoformat()
            atomic(health_path,receipt)
        receipt["slack"]=refresh_slack(cloud)
        all_complete=slack_complete(receipt["slack"]["status"])
        try:
            slack_digest=slack_revision(cloud)
        except (OSError,TypeError,ValueError,KeyError):
            slack_digest=None
            receipt["slack"]={"status":"Slack read incomplete","error":"InvalidArchiveIndex"}
            all_complete=False
        for name in SOURCES:
            source_start=clock()
            latest=state["sources"].get(name,{})
            summary={"started_at":source_start.isoformat()}
            try:
                same_sources=name!="acquisitions" or latest.get("slack_revision")==slack_digest
                if latest.get("date")==day and latest.get("generation")==generation and same_sources:
                    prior_report(folder,name,latest)
                    summary.update(latest,status="Previously verified today")
                else:
                    previous=prior_report(folder,name,latest)
                    result=scan(name,fetch,source_start,previous)
                    validate_result(result)
                    artifact=day+"."+execution+"."+name+".json.gz"
                    path=folder/artifact
                    atomic(path,result,compressed=True)
                    digest=sha_file(path)
                    record={"generation":generation,"date":day,"execution":execution,"artifact":artifact,"sha256":digest,
                            "candidates":len(result["candidates"]),"holds":len(result["holds"]),
                            "read_complete":result["coverage"]["complete"]}
                    if name=="acquisitions":
                        record["slack_revision"]=slack_digest
                    check=prior_report(folder,name,record)
                    if check != result:
                        raise RuntimeError("Private evidence readback differs")
                    del check,result,previous
                    summary.update(record,status="Verified" if record["read_complete"] else "Partial coverage")
                    if record["read_complete"]:
                        if scan_generation()!=generation:
                            raise RuntimeError("Evidence rules changed during this scan")
                        with publication(cloud):
                            record["protected_at"]=clock().isoformat()
                            summary["protected_at"]=record["protected_at"]
                            state["sources"][name]=record
                            state.update(attempt_date=day,attempt_generation=generation)
                            atomic(state_path,state)
                    else:
                        all_complete=False
            except Exception as error:
                # Exceptions can contain seller names, source content and keys.
                # n8n gets only the module and error class; private receipts
                # from earlier good runs remain the source of the next cursor.
                summary.update(status="Failed",error=type(error).__name__)
                all_complete=False
            receipt["sources"][name]={**summary,"finished_at":clock().isoformat()}
        if scan_generation()!=generation:
            all_complete=False
            receipt["generation_changed"]=True
        finish=clock()
        receipt.update(status="Completed" if all_complete else "Incomplete",finished_at=finish.isoformat())
        retry_seconds=max(15*60,receipt["slack"].get("retry_after",0))
        state.update(attempt_date=day,attempt_generation=generation,retry_at=None if all_complete else (finish+timedelta(seconds=retry_seconds)).isoformat())
        with publication(cloud):
            receipt["verified_at"]=clock().isoformat()
            audit_file=day+"."+execution+".receipt.json"
            atomic(folder/audit_file,receipt)
            if json.loads((folder/audit_file).read_text()) != receipt:
                raise RuntimeError("Daily evidence receipt did not pass readback")
            if all_complete:
                state["last_complete"]={"generation":generation,"date":day,"execution":execution,"receipt":audit_file}
            atomic(state_path,state)
            atomic(health_path,receipt)
        return {**{k:receipt[k] for k in ("workflow","execution","date","status","started_at","finished_at","writes","slack")},
                "sources":{k:{f:v[f] for f in ("status","candidates","holds","error") if f in v}
                           for k,v in receipt["sources"].items()}}

def workflow_matches(nodes,connections,settings):
    spec=native_workflow()
    def essential(rows):
        return sorted((r["name"],r["type"],r["typeVersion"],json.dumps(r["parameters"],sort_keys=True)) for r in rows)
    return (essential(nodes)==essential(spec["nodes"]) and connections==spec["connections"] and
            settings.get("timezone")==spec["settings"]["timezone"])

def draft_version(system):
    """Return only the n8n version whose draft graph matches this checkout."""
    database=system.parent/"scheduler/.n8n/database.sqlite"
    with sqlite3.connect(database.resolve().as_uri()+"?mode=ro",uri=True) as db:
        row=db.execute("SELECT w.versionId,w.nodes,w.connections,w.settings,h.nodes,h.connections FROM workflow_entity w "
                       "JOIN workflow_history h ON h.workflowId=w.id AND h.versionId=w.versionId WHERE w.id=?",(WORKFLOW,)).fetchone()
    if not row or not row[0]:
        raise ValueError("No matching imported workflow draft")
    settings=json.loads(row[3] or "{}")
    if not all(workflow_matches(json.loads(row[n]),json.loads(row[n+1]),settings) for n in (1,4)):
        raise ValueError("Imported workflow draft does not match this checkout")
    return row[0]

def retained_scan(folder):
    state=json.loads((folder/"state.json").read_text())
    complete=state["last_complete"]
    execution=complete["execution"]
    if not re.fullmatch(r"[1-9]\d*",execution) or complete["receipt"] != complete["date"]+"."+execution+".receipt.json":
        raise ValueError("Invalid daily scheduler receipt")
    audit=json.loads((folder/complete["receipt"]).read_text())
    if (audit["status"]!="Completed" or audit["workflow"]!=WORKFLOW or audit["execution"]!=execution or
            audit["mode"]!="trigger" or audit["date"]!=complete["date"] or audit["writes"]!=0 or set(audit["sources"])!=set(SOURCES)):
        raise ValueError("The daily scan has no verified unattended receipt")
    if not slack_complete(audit.get("slack",{}).get("status")):
        raise ValueError("Slack coverage is incomplete")
    if audit.get("generation")!=scan_generation() or complete.get("generation")!=audit["generation"]:
        raise ValueError("The installed evidence rules have not completed a scheduled scan")
    totals={}
    for name,ref in audit["sources"].items():
        if ref.get("generation")!=audit["generation"] or ref["date"]!=audit["date"] or ref.get("status") not in {"Verified","Previously verified today"} or not ref.get("read_complete"):
            raise ValueError("A source was incomplete")
        loaded=prior_report(folder,name,ref)
        validate_result(loaded)
        if (loaded["coverage"]["complete"] is not True or ref["candidates"]!=len(loaded["candidates"]) or ref["holds"]!=len(loaded["holds"])):
            raise ValueError("Evidence counts do not match the retained file")
        totals[name]={"candidates":ref["candidates"],"holds":ref["holds"]}
        del loaded
    return audit,totals

def enrolled_module(cloud, fetch, now, execution):
    from verified_field_writer import run_enrolled
    return run_enrolled(cloud,fetch,now,execution)

def run_writer(cloud, scan_result, fetch, execution, *, clock=utc_now, worker=enrolled_module):
    if scan_result["status"] not in {"Completed","Already checked today"}:
        return None
    enrollment=cloud/"field-writer-enrollment.json"
    try:
        info=enrollment.lstat()
    except FileNotFoundError:
        return None
    folder=cloud/"daily-evidence"
    receipt={"execution":execution,"date":scan_result["date"],"started_at":clock().isoformat()}
    try:
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise PermissionError("Field writer enrollment is not private")
        audit,_=retained_scan(folder)
        now=clock()
        if audit["date"]!=scan_result["date"] or audit["date"]!=now.astimezone(PACIFIC).date().isoformat():
            raise ValueError("Writer requires today's fully verified scan")
        receipt["scan_execution"]=audit["execution"]
        value=worker(cloud,fetch,now,execution)
        if value.get("status") not in {"Completed","Failed","Incomplete"}:
            raise ValueError("Unexpected field writer result")
        counts={k:value.get(k) for k in ("pending","verified","held")}
        counts["noop"]=value.get("noop",value.get("no-op"))
        if any(type(v) is not int or v<0 for v in counts.values()):
            raise ValueError("Unexpected field writer counts")
        receipt.update(status=value["status"],**counts)
    except Exception as error:
        receipt.update(status="Failed",error=type(error).__name__)
    with publication(cloud):
        receipt["finished_at"]=clock().isoformat()
        atomic(folder/(scan_result["date"]+"."+execution+".writer.json"),receipt)
        atomic(folder/"writer-health.json",receipt)
    return receipt

def triggered_execution(db, execution, version):
    row=db.execute("SELECT e.status,e.mode,e.startedAt,e.stoppedAt,e.workflowVersionId,d.data FROM execution_entity e "
                   "JOIN execution_data d ON d.executionId=e.id WHERE e.workflowId=? AND e.id=?",
                   (WORKFLOW,execution)).fetchone()
    if not row or row[1]!="trigger" or not all(row[2:4]) or row[4]!=version:
        raise ValueError("n8n has not retained the matching scheduled execution")
    # n8n 2.49.8 stores the execution as a flatted array of object references.
    tree=json.loads(row[5])
    result=tree[int(tree[0]["resultData"])]
    names=set(tree[int(result["runData"])])
    timers={n["name"] for n in native_workflow()["nodes"] if n["type"]=="n8n-nodes-base.scheduleTrigger"}
    used=timers & names
    if len(used)!=1:
        raise ValueError("No unique clock trigger in the saved execution")
    return row[:4],used.pop()

def stamp(s):
    parsed=datetime.fromisoformat(s.replace("Z","+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

def verify(system, *, clock=utc_now):
    """Pair timer-mode execution data with the retained, verified native-source artifacts."""
    folder=system/"runtime-state/cloud-jobs/daily-evidence"
    audit,totals=retained_scan(folder)
    now=clock().astimezone(PACIFIC)
    due=now.date() if now.time()>=DAILY_TIME else now.date()-timedelta(days=1)
    if not due.isoformat() <= audit["date"] <= now.date().isoformat():
        raise ValueError("Most recent completed scan is no longer current")
    fn=system.parent/"scheduler/.n8n/database.sqlite"
    with sqlite3.connect(fn.resolve().as_uri()+"?mode=ro",uri=True) as db:
        row=db.execute("SELECT w.active,w.activeVersionId,h.nodes,h.connections,w.settings FROM workflow_entity w "
                       "JOIN workflow_history h ON h.workflowId=w.id AND h.versionId=w.activeVersionId WHERE w.id=?",(WORKFLOW,)).fetchone()
        if not row or not row[0] or not row[1] or not workflow_matches(json.loads(row[2]),json.loads(row[3]),json.loads(row[4] or "{}")):
            raise ValueError("Published daily workflow differs from the expected timers")
        result,timer=triggered_execution(db,audit["execution"],row[1])
        if not (stamp(result[2])-timedelta(seconds=2) <= stamp(audit["started_at"]) <= stamp(audit["verified_at"]) <= stamp(result[3])+timedelta(seconds=2)):
            raise ValueError("The scan and scheduler timestamps disagree")
        successful=audit["execution"]
        if result[0]!="success":
            writer=json.loads((folder/"writer-health.json").read_text())
            if writer.get("status")!="Completed" or writer.get("scan_execution")!=audit["execution"]:
                raise ValueError("The scheduled scan's remaining step has not succeeded")
            later,_=triggered_execution(db,writer["execution"],row[1])
            if later[0]!="success":
                raise ValueError("n8n has not recorded a successful writer retry")
            successful=writer["execution"]
    writer_state=None
    if (folder.parent/"field-writer-enrollment.json").exists():
        writer_file=folder/"writer-health.json"
        writer=json.loads(writer_file.read_text()) if writer_file.is_file() else {}
        writer_state={k:writer[k] for k in ("status","execution","pending","verified","noop","held","error") if k in writer}
        if writer.get("scan_execution")!=audit["execution"]:
            writer_state={"status":"Awaiting verified completion"}
    return {"workflow":WORKFLOW,"published_version":row[1],"scan_execution":audit["execution"],"scan_n8n_status":result[0],"writer":writer_state,
            "successful_execution":successful,"mode":"trigger","trigger_node":timer,"generation":audit["generation"],"date":audit["date"],
            "started_at":audit["started_at"],"verified_at":audit["verified_at"],"slack":audit.get("slack"),"daily_time":"05:38 America/Los_Angeles",
            "sources":totals,"scan_writes":0}

def main():
    parser=argparse.ArgumentParser()
    actions=parser.add_mutually_exclusive_group()
    actions.add_argument("--export-workflow",action="store_true")
    actions.add_argument("--verify-schedule",action="store_true")
    actions.add_argument("--draft-version",action="store_true")
    parser.add_argument("mode",nargs="?")
    parser.add_argument("execution",nargs="?")
    args=parser.parse_args()
    os.umask(0o077)
    if args.export_workflow:
        print(json.dumps([native_workflow()]))
        return 0
    system=Path(os.environ["FHB_CLOUD_SYSTEM"]).resolve(strict=True)
    if args.draft_version:
        print(draft_version(system))
        return 0
    if args.verify_schedule:
        proof=verify(system)
        print(json.dumps(proof))
        return int(proof["writer"] is not None and proof["writer"].get("status")!="Completed")
    cloud=system/"runtime-state/cloud-jobs"
    reader=reader_for_host()
    try:
        result=run(cloud,args.mode,args.execution or "",reader)
    except Exception as error:
        if args.mode!="trigger" or not re.fullmatch(r"[1-9]\d*",args.execution or ""):
            raise
        folder=cloud/"daily-evidence"
        folder.mkdir(mode=0o700,parents=True,exist_ok=True)
        failed={"workflow":WORKFLOW,"execution":args.execution,"status":"Failed","error":type(error).__name__,
                "finished_at":utc_now().isoformat(),"writes":0}
        with publication(cloud):
            atomic(folder/(args.execution+".preflight.json"),failed)
            atomic(folder/"health.json",failed)
        print(json.dumps(failed))
        return 1
    writer=run_writer(cloud,result,reader,args.execution)
    if writer is not None:
        result["writer"]=writer
    print(json.dumps(result))
    return int(result["status"]=="Incomplete" or (writer is not None and writer["status"]!="Completed"))

if __name__=="__main__":
    try:
        sys.exit(main())
    except Exception as error:
        print("Daily evidence failed: "+type(error).__name__,file=sys.stderr)
        sys.exit(1)
