"""Mirror the owner's SOPs, refresh training and checkpoint material Nucleus changes."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from zoneinfo import ZoneInfo
from datetime import timedelta

from knowledge import atomic, sync
from migrate_assets import sha
from publish_recovery import REPO, TAG, command, publish
from recovery import pack

REPOSITORY = Path(__file__).resolve().parents[1]
DEFAULT = Path.home() / "Library/Application Support/FHB Nucleus"
KNOWLEDGE = ("Document", "ScriptSection", "Snippet", "ChangeLog")
TRAINING = ("User", "RepOnboarding", "OnboardingAssignment", "QuizAttempt", "ScriptSelection")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def read(path):
    return json.loads(path.read_text()) if path.is_file() else {}


def write(path, record):
    atomic(path, json.dumps(record, sort_keys=True, indent=2) + "\n")


def revision(system):
    def file_set(directory):
        return [(f.relative_to(directory).as_posix(), sha(f)) for f in sorted(directory.rglob("*")) if f.is_file()]

    with sqlite3.connect((system / "nucleus.sqlite").as_uri() + "?mode=ro", uri=True) as db:
        db.execute("BEGIN")
        seq = dict(db.execute("SELECT entity,MAX(sequence) FROM changes GROUP BY entity"))
        imports = list(db.execute("SELECT entity,source_sha256 FROM imports ORDER BY entity"))
        coverage = set(r[0] for r in db.execute("SELECT json_extract(body,'$.file_uri') FROM records WHERE entity='RecordedCall'"))
        index = list(db.execute("SELECT uri,filename,content_type,disk_key,byte_count FROM media ORDER BY uri"))
        if not coverage <= {row[0] for row in index}:
            raise ValueError("A referenced recording is absent from the media index")
        names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        extras = {}
        for table, query in (("invites", "SELECT * FROM invites ORDER BY email"),
                             ("drive_publish_state","SELECT book,status FROM drive_publish_state ORDER BY id"),
                             ("integrations", "SELECT * FROM integrations ORDER BY name"),
                             ("ads_inbox", "SELECT id,status,attempts,completed_at FROM ads_inbox ORDER BY id"),
                             ("source_sync_receipts", "SELECT plan,snapshot FROM source_sync_receipts ORDER BY plan")):
            if table in names:
                extras[table] = digest(list(db.execute(query)))
    media = {}
    for uri, name, mime, key, length in index:
        if Path(key).name != key or not key:
            raise ValueError("Invalid media inventory")
        if key in media: continue
        asset = system / "media" / key
        if not asset.is_file() or asset.is_symlink() or asset.stat().st_size != length:
            raise ValueError("A referenced recording is unavailable")
        media[key] = sha(asset)
    source_files = {folder: digest(file_set(system / folder)) for folder in ("dist","server","handlers","maps","source-archive","audits")}
    source_files.update({leaf: sha(system / leaf) for leaf in ("original-project.zip","roster.json","import-receipt.json","manage.py")})
    def subset(entities):
        return digest([[(e,h) for e,h in imports if e in entities], {e:seq.get(e) for e in entities}])
    return {"system":digest([imports, seq, extras, source_files]), "media":digest([index, media]),
            "records":digest([imports,seq]), "ads":extras.get("ads_inbox"),
            "knowledge":subset(KNOWLEDGE), "training":digest([subset(TRAINING), source_files["server"]])}


def check_run(pending, pending_file, stage, current_revision):
    run_id = str(pending["verification"])
    try:
        run = json.loads(command("run", "view", run_id, "--repo", REPO, "--json", "status,conclusion,url,attempt"))
    except subprocess.CalledProcessError as error:
        if "HTTP 404" not in (error.stderr or ""):raise
        now=datetime.now(timezone.utc)
        start=pending.get("run_lookup_started")
        if start and (now-datetime.fromisoformat(start)).total_seconds()>600:raise
        if not start:
            pending["run_lookup_started"]=now.isoformat()
            write(pending_file,pending)
        return "waiting"
    if run["status"] != "completed":
        return "waiting"
    if run["conclusion"] == "success":
        return "verified"
    if current_revision != pending["revision"]:
        pending.update(superseded_reason="Hosted check failed and updated source is available", failed_run=run["url"])
        write(pending_file, pending)
        pending_file.replace(stage / "superseded.json")
        return "superseded"
    if int(run["attempt"]) == 1 and not pending.get("retried"):
        command("run", "rerun", run_id, "--failed", "--repo", REPO)
        pending["retried"] = True
        write(pending_file, pending)
        return "waiting"
    raise ValueError("The hosted Nucleus recovery check needs attention: " + run["url"])


def checkpoint_revision(system, cfg):
    source = revision(system)
    library = cfg["vault"] / "Nucleus library"
    pages = [(p.relative_to(library).as_posix(), sha(p)) for p in sorted(library.rglob("*"))
             if p.is_file() and (p.suffix == ".md" or p.name == ".nucleus-sync.json")]
    reports = cfg["vault"] / "FHB Operations/Reports"
    if cfg.get("reports_in_primary_checkpoint"):
        # The joined cloud backup separately seals and verifies every live report.
        # Its frequent signed-file refreshes must not invalidate the business database capture.
        saved_reports = "reports-in-verified-primary-checkpoint-v1"
    else:
        saved_reports = [(p.name, sha(p)) for p in sorted(reports.glob("*.md")) if p.is_file()]
    verification = sha(REPOSITORY / "nucleus/verify_install.py")
    source["system"] = digest([source["system"], pages, saved_reports, verification])
    return source


def audit_and_report(system,cfg,state,rev,origin):
    archive=system/"source-archive/original-business-exports.zip"
    lineage=system/"source-archive/lineage.json"
    if not archive.is_file() or not lineage.is_file():return
    source=system/"original-exports"
    audit_key=digest([rev["records"],sha(archive),sha(lineage),sha(REPOSITORY/"nucleus/audit_source.py")])
    latest=system/"audits/import-fields-current.json"
    if state.get("field_audit")!=audit_key or not latest.is_file():
        from audit_source import compare
        result=compare(system,source if source.is_dir() else archive)
        write(latest,result)
        state["field_audit"]=audit_key
    from production_snapshot import accepted, verify as compare_production
    capture = accepted(system)
    if capture:
        snapshot = capture["snapshot"]
        production_key = digest([audit_key, snapshot, sha(REPOSITORY/"nucleus/production_snapshot.py")])
        production_receipt = system/"audits"/("production-check-"+snapshot+".json")
        if state.get("production_audit") != production_key or not production_receipt.is_file():
            write(production_receipt, compare_production(system))
            state["production_audit"] = production_key
    engine=cfg["studio"]/"engine"
    source_checks = [(f.name,sha(f)) for pattern in ("drive-procedures-*.json","formatted-procedures-*.json","production-check-*.json","drive-library-*.json")
                     for f in sorted((system/"audits").glob(pattern))]
    report_key=digest([sha(latest),source_checks,sha(engine/"sourceaudit.js"),sha(engine/"nucleus_desk.py"),rev.get("ads"),str(cfg["vault"])])
    if state.get("source_report")!=report_key or not (cfg["vault"]/"FHB Operations/Reports/Nucleus source reconciliation.md").is_file():
        sys.path.insert(0,str(engine))
        from nucleus_desk import refresh
        from run import lock
        with lock():refresh(system,origin,"sourceaudit")
        state["source_report"]=report_key


def mirror_knowledge(system, cfg, state, rev, origin):
    # A destination includes the original source revision as well as the currently
    # installed rendering rules, so upgrades refresh existing vaults on the next pass.
    key = digest([rev["knowledge"], str(cfg["vault"]), origin, sha(REPOSITORY/"nucleus/knowledge.py"),
                  sha(REPOSITORY/"sources/sop-passage-review.json")])
    library = cfg["vault"] / "Nucleus library"
    if state.get("knowledge") != key or not (library/"Nucleus knowledge library.md").is_file():
        outcome = sync(system, library, origin, REPOSITORY/"sources")
        if outcome["conflicts"]:
            raise ValueError(f'{len(outcome["conflicts"])} edited SOPs have source versions to review in the vault')
        state["knowledge"] = key


def refresh_training(system, cfg, state, rev, origin):
    engine = cfg["studio"] / "engine"
    training_key = digest([rev["training"], str(cfg["vault"]), origin, sha(engine/"nucleus_desk.py"), sha(engine/"training.js")])
    if state.get("training") != training_key or not (cfg["vault"]/"FHB Operations/Reports/Training handoffs.md").is_file():
        sys.path.insert(0, str(engine))
        from nucleus_desk import refresh
        from run import lock
        with lock():refresh(system, origin)
        state["training"] = training_key


def checkpoint(system, cfg, state, rev, work, now):
    pending_file = work / "pending.json"
    pending = read(pending_file)
    if not pending:
        day = (now.astimezone(ZoneInfo("America/New_York")) - timedelta(hours=2)).date().isoformat()
        if (state.get("system") == rev["system"] and state.get("media") == rev["media"]
                and state.get("last_day") == day and state.get("verified_tag")):
            return "current"
        tag = "nucleus-system-" + now.strftime("%Y%m%dT%H%M%SZ")
        pending = {"tag": tag, "revision": rev, "day": day,
                   "new_media": state.get("media") != rev["media"] or not state.get("verified_tag"),
                   "previous": state.get("verified_tag")}
        write(pending_file, pending)
    tag=pending["tag"]
    if not TAG.fullmatch(tag):raise ValueError("Unrecognized pending checkpoint")
    stage=work / tag
    stage.mkdir(mode=0o700,exist_ok=True)
    system_asset,media_asset=stage/"system.age",stage/"media.age"
    if not pending.get("verification"):
        if pending["revision"] != rev:
            # A sealed pair stays immutable when publication needs to retry. If it
            # has not been fully sealed, start a new transaction against current data.
            sealed=(stage/"sealed.json").is_file()
            if not sealed:
                pending_file.rename(stage/"superseded.json")
                return "changed during capture, retry"
        if not (stage/"sealed.json").is_file():
            recipient=(REPOSITORY/"recovery-recipient.txt").read_text().strip()
            if not system_asset.exists():
                pack(system,"system",system_asset,recipient,cfg["vault"]/"FHB Operations/Reports",cfg["vault"]/"Nucleus library")
            if pending["new_media"] and not media_asset.exists():
                pack(system,"media",media_asset,recipient,None)
            if checkpoint_revision(system,cfg)!=pending["revision"]:
                pending_file.rename(stage/"superseded.json")
                return "changed during capture, retry"
            write(stage/"sealed.json",{"system":sha(system_asset),"media":sha(media_asset) if pending["new_media"] else None})
        receipt=read(stage/"sealed.json")
        if sha(system_asset)!=receipt["system"] or (pending["new_media"] and sha(media_asset)!=receipt["media"]):
            raise ValueError("A sealed checkpoint changed before publication")
        result=publish(system_asset,media_asset if pending["new_media"] else None,pending["previous"],tag)
        pending.update(result)
        write(pending_file,pending)
    verified = check_run(pending, pending_file, stage, rev)
    if verified == "superseded":
        return "new checkpoint needed"
    if verified == "waiting":
        return "waiting for hosted recovery check " + pending["verification"]
    state.update(system=pending["revision"]["system"],media=pending["revision"]["media"],last_day=pending["day"],
                 verified_tag=tag,verification=pending["verification"])
    write(work/"state.json",state)
    pending_file.replace(stage/"verified.json")
    # The exact sealed pair is recoverable from the verified private release.
    for asset in (system_asset,media_asset):
        if asset.is_file():asset.unlink()
    return "verified "+tag


def maintain(system, cfg, origin="http://127.0.0.1:5797"):
    system=system.resolve()
    work=system/"maintenance"
    work.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (work/"run.lock").open("a") as flag:
        fcntl.flock(flag,fcntl.LOCK_EX)
        state=read(work/"state.json")
        rev=revision(system)
        errors=[]
        for update in (mirror_knowledge, refresh_training, audit_and_report):
            try:
                update(system,cfg,state,rev,origin)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as e:
                errors.append(str(e))
        write(work/"state.json",state)
        current = checkpoint_revision(system,cfg)
        result=checkpoint(system,cfg,state,current,work,datetime.now(timezone.utc))
        if result == "new checkpoint needed" or (result.startswith("verified ") and state["system"] != current["system"]):
            result=checkpoint(system,cfg,state,current,work,datetime.now(timezone.utc))
        if errors:raise ValueError(" · ".join(errors))
        return result


if __name__=="__main__":
    os.umask(0o077)
    sys.path.insert(0,str(REPOSITORY/"scripts"))
    from layout import load_config
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--system",type=Path,default=Path(os.environ.get("FHB_NUCLEUS_SYSTEM",DEFAULT)))
    ap.add_argument("--origin",default=os.environ.get("FHB_NUCLEUS_ORIGIN","http://127.0.0.1:5797"))
    args=ap.parse_args()
    print(maintain(args.system,load_config(),args.origin))
