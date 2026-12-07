"""Reconcile the portfolio against authorized Slack evidence after the business day."""
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta, timezone
import fcntl
import gzip
import json
import os
from pathlib import Path
import re
import sys

from daily_evidence import PACIFIC, atomic, reader_for_host, sha_file
from portfolio_seed import BASELINE_SHA256

WORKFLOW = "FHBOCIPortfolio1"
CUTOFF = time(20, 30)
BASELINE = "https://docs.google.com/spreadsheets/d/1Q9r7dmtnLEHtXMiz18c9RYEUlitUfJg1/edit"


def business_date(instant):
    if instant.tzinfo is None:
        raise ValueError("Missing clock timezone")
    local = instant.astimezone(PACIFIC)
    if local.time() < CUTOFF:
        local -= timedelta(days=1)
    return local.date().isoformat()


def prepare_candidate(profile, candidate):
    from portfolio_writer import prepare
    # Event_at identifies the dated source statement for this blank-field fill.
    times = [s["at"] for s in candidate["sources"]]
    if not times:
        raise ValueError("Undated candidate")
    return prepare(profile, {**candidate, "event_at": max(times)})


def assess(cloud, read, slack, when, source, *, evaluate=None, apply=None, recheck=None, prepare=None, recover=None):
    from portfolio_slack_fields import evaluate as default_evaluate
    from portfolio_writer import apply_candidate, recover_pending
    from portfolio_sources import refresh_thread, allowed_channels
    evaluate = evaluate or (lambda profile, rows, at: default_evaluate(profile, rows, at, allowed_channels=allowed_channels(slack)))
    apply = apply or apply_candidate
    recheck = recheck or refresh_thread
    prepare = prepare or prepare_candidate
    coverage = source["coverage"]
    ids = source["lead_ids"]
    if (coverage.get("complete") is not True or not ids or len(ids) != len(set(ids))
            or coverage["leads"] != len(ids)):
        raise ValueError("Incomplete portfolio coverage")
    threads = defaultdict(list)
    id_set = set(ids)
    for thread in source["threads"]:
        if thread["lead_id"] not in id_set:
            raise ValueError("Thread outside verified census")
        threads[thread["lead_id"]].append(thread)
    report = {"coverage":coverage, "lead_ids":ids, "baseline":BASELINE, "original_threads":[], "changes":[],
              "offers":[], "holds":list(source["holds"])}
    report["recovered_writes"] = (recover or recover_pending)(cloud, read, when)
    if (any(r["status"] == "unverified" for r in report["recovered_writes"])
            or (cloud/"portfolio-writes/review-required.json").exists()):
        return report, "Needs verification"
    for lid, originals in threads.items():
        def reassess(get, now, candidate):
            profile = get("leo_lead_get", {"id":lid})
            current = [recheck(get, slack, t, profile) for t in originals]
            fresh = evaluate(profile, current, now)
            matches = [c for c in fresh["candidates"] if c["field"] == candidate["field"]]
            return prepare(profile, matches[0]) if len(matches) == 1 else None

        profile = read("leo_lead_get", {"id":lid})
        result = evaluate(profile, originals, when)
        # Slack messages can be edited or deleted. Retain the version used to
        # interpret field values, including the surrounding conversation.
        if result["candidates"] or result["offers"] or result["holds"]:
            report["original_threads"].extend(originals)
        report["offers"].extend(result["offers"])
        report["holds"].extend(result["holds"])
        for candidate in result["candidates"]:
            if candidate["lead_id"] != lid or candidate["field"] in {"last_offer","offer_amount","offer_amount_at"}:
                raise ValueError("Unexpected candidate from evidence reader")
            try:
                current = prepare(profile, candidate)
            except ValueError:
                # A valid source can describe a value outside an enrolled native editor.
                report["holds"].append({**candidate, "reason":"Unsupported writer identity, value or source format"})
                continue
            outcome = apply(cloud, read, when, current, reassess)
            report["changes"].append({**candidate, **outcome})
            if outcome["status"] == "unverified":
                # A submission with an unconfirmed outcome must be reconciled first.
                return report, "Needs verification"
    # A read failure before submission can retry with fresh evidence on the next clock.
    if any(row["status"] == "retry" for row in report["changes"]):
        return report, "Retry needed"
    return report, "Completed"


def saved_during_day(cloud, day):
    """Include verified saves from earlier attempts finishing the same business day."""
    saved = []
    for path in sorted((cloud/"portfolio-writes").glob("*.json")):
        if path.name == "review-required.json":
            continue
        row = json.loads(path.read_bytes())
        if row.get("status") != "verified" or business_date(datetime.fromisoformat(row["at"])) != day:
            continue
        candidate = row["candidate"]
        saved.append({k:candidate[k] for k in ("lead_id","field","value","event_at","sources")})
    return saved


def run(cloud, execution, now, read, slack, *, collect=None, reconcile=assess):
    from portfolio_sources import collect as default_collect
    if not re.fullmatch(r"[1-9][0-9]*", execution):
        raise ValueError("Expected a scheduler execution ID")
    day = business_date(now)
    folder = cloud / "nightly-portfolio"
    folder.mkdir(mode=0o700, exist_ok=True, parents=True)
    with (folder / "run.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"status":"Already running","business_date":day}
        marker = folder / "last-complete.json"
        if marker.exists():
            saved = json.loads(marker.read_text())
            if saved["business_date"] > day:
                raise ValueError("Completion date is ahead of the server clock")
            if saved["business_date"] == day:
                artifact = folder / saved["artifact"]
                if (not re.fullmatch(re.escape(day)+r"\.[1-9][0-9]*\.json\.gz",saved["artifact"])
                        or artifact.is_symlink() or sha_file(artifact) != saved["sha256"]):
                    raise ValueError("Nightly report failed integrity check")
                return {"status":"Already checked","business_date":day}
        health = folder / "health.json"
        status = {"workflow":WORKFLOW, "execution":execution, "business_date":day, "started":now.isoformat()}
        atomic(health, {**status, "status":"Running"})
        try:
            # Never refill a Dec 3 value that staff subsequently cleared.
            seed = cloud / "portfolio-write-history.json"
            if not seed.is_file() or seed.is_symlink():
                raise ValueError("Missing historical write exclusions")
            if sha_file(seed) != BASELINE_SHA256:
                raise ValueError("Historical write exclusions failed integrity check")
            incoming = (collect or default_collect)(read, slack, folder / "sources", now=now, business_date=day)
            report, outcome = reconcile(cloud, read, slack, now, incoming)
            report["verified_saves"] = saved_during_day(cloud,day)
            name = day + "." + execution + ".json.gz"
            report.update(status, status=outcome, finished=datetime.now(timezone.utc).isoformat())
            artifact = folder / name
            atomic(artifact,report,compressed=True)
            with gzip.open(artifact,"rt",encoding="utf-8") as saved:
                if json.load(saved) != report:
                    raise RuntimeError("Nightly report readback failed")
            status.update(status=outcome,artifact=name,sha256=sha_file(artifact),finished=report["finished"],
                          leads=report["coverage"]["leads"],matched=report["coverage"]["matched_leads"],
                          holds=len(report["holds"]),verified_saves=len(report["verified_saves"]),offer_observations=len(report["offers"]),
                          fields=dict(Counter(row["status"] for row in report["changes"])))
            if outcome == "Completed":
                atomic(marker,status)
            atomic(health,status)
            return status
        except Exception as error:
            status.update(status="Incomplete", error=type(error).__name__, finished=datetime.now(timezone.utc).isoformat())
            atomic(health,status)
            atomic(folder / (day+"."+execution+".error.json"),status)
            raise


def main(argv):
    if len(argv) != 2 or argv[0] != "trigger":
        raise ValueError("Expected an Oracle n8n clock trigger")
    os.umask(0o077)
    cloud = Path(os.environ["FHB_CLOUD_SYSTEM"]).resolve(strict=True) / "runtime-state/cloud-jobs"
    from portfolio_sources import host_readers
    slack = host_readers(cloud)
    result = run(cloud,argv[1],datetime.now(timezone.utc),reader_for_host(),slack)
    print(json.dumps(result))
    return int(result["status"] not in {"Completed","Already checked","Already running"})


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as error:
        print("Nightly portfolio check failed ("+type(error).__name__+")",file=sys.stderr)
        sys.exit(1)
