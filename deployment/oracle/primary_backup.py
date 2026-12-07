"""Publish one recoverable set from the live cloud editors and the Oracle operations jobs."""
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "nucleus")]

from capture import source
from layout import EXCHANGE, load_config
from workflow_export import export
from daily_evidence import atomic
from verify import inspect_text
import rehearse_backup


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def live_sources(cfg):
    sources = {"apps/" + k: v for k, v in source(cfg).items()}
    scheduler = cfg["runtime"].parent.parent / "scheduler/.n8n/database.sqlite"
    graphs = export(scheduler, cfg["exchange"], EXCHANGE, {})
    sources.update({"scheduler/" + k: v for k, v in graphs.items()})
    for name, value in sources.items():
        inspect_text(name.split("/", 1)[1], value)
    return sources


def select_nucleus(cfg):
    import maintenance
    system = cfg["nucleus"]
    if not (system / "nucleus.sqlite").is_file():
        raise RuntimeError("Live Nucleus database unavailable")
    work = system / "maintenance"
    # Budget the external restore wait after the first local sealing pass.
    # A cold full-database check can itself exceed fifteen minutes on this host.
    deadline = None
    while True:
        maintenance.maintain(system, cfg, os.environ["FHB_NUCLEUS_ORIGIN"])
        if deadline is None:
            deadline = time.monotonic() + 1800
        state = maintenance.read(work / "state.json")
        rev = maintenance.checkpoint_revision(system, cfg)
        if (not (work / "pending.json").exists() and state.get("system") == rev["system"]
                and state.get("media") == rev["media"] and state.get("verified_tag")):
            tag = state["verified_tag"]
            run = str(state["verification"])
            if not re.fullmatch(r"nucleus-system-[0-9]{8}T[0-9]{6}Z", tag) or not run.isdigit():
                raise ValueError("Invalid Nucleus receipt")
            saved = maintenance.read(work / tag / "verified.json")
            if saved.get("tag") != tag or str(saved.get("verification")) != run:
                raise ValueError("Nucleus checkpoint lacks its completed verification")
            media = saved.get("media_release", "")
            if not re.fullmatch(r"nucleus-system-[0-9]{8}T[0-9]{6}Z", media):
                raise ValueError("Nucleus recording release is missing")
            return {"tag": tag, "media_tag": media, "run": run, "system_revision": rev["system"],
                    "media_revision": rev["media"]}
        if time.monotonic() >= deadline:
            raise RuntimeError("Nucleus checkpoint still awaits its restore check")
        time.sleep(15)


def build(cfg, nucleus):
    sources = live_sources(cfg)
    archived = json.loads((cfg["runtime"] / "cloud-jobs/cutover-sources.json").read_bytes())
    if (not re.fullmatch(r"checkpoint-[0-9TZ-]+", archived["mac_report_tag"])
            or not re.fullmatch(r"[0-9a-f]{64}", archived["mac_report_manifest_sha256"])):
        raise ValueError("Invalid original Mac checkpoint reference")
    commit = subprocess.check_output(["git","rev-parse","HEAD"], cwd=ROOT, text=True).strip()
    index = {"schema":1, "commit":commit, "nucleus":nucleus, "previous_sources":archived,
             "files":{k:hashlib.sha256(v.encode()).hexdigest() for k,v in sources.items()}}
    return {"index":index, "digest":fingerprint(index), "sources":sources}


def assert_sources_current(cfg, packet):
    from maintenance import checkpoint_revision
    expected = packet["index"]["nucleus"]
    current = checkpoint_revision(cfg["nucleus"], cfg)
    if (current["system"] != expected["system_revision"] or current["media"] != expected["media_revision"]
            or build(cfg,expected)["digest"] != packet["digest"]):
        raise RuntimeError("Cloud editing sources changed while sealing")


def verify_primary(stage):
    area = stage / "primary"
    index = json.loads((area / "index.json").read_bytes())
    if index["schema"] != 1 or not re.fullmatch(r"[0-9a-f]{40}", index["commit"]):
        raise ValueError("Unrecognized cloud source manifest")
    if (not re.fullmatch(r"nucleus-system-[0-9]{8}T[0-9]{6}Z", index["nucleus"]["tag"])
            or not re.fullmatch(r"nucleus-system-[0-9]{8}T[0-9]{6}Z", index["nucleus"]["media_tag"])):
        raise ValueError("Invalid linked Nucleus recovery set")
    documents = area / "sources"
    found = {p.relative_to(documents).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
             for p in documents.rglob("*") if p.is_file()}
    if found != index["files"]:
        raise ValueError("Recovered editing source contents differ")
    for lane in ("apps", "scheduler"):
        base = documents / lane
        register = json.loads((base / "deployment/workflows.json").read_bytes())
        if not register:
            raise ValueError("Missing native workflow register")
        for entry in register:
            for name in (entry["definition"],entry.get("published_definition")):
                if name:
                    if (lane + "/" + name not in found or not name.startswith("n8n/")
                            or json.loads((base / name).read_bytes())["id"] != entry["id"]):
                        raise ValueError("Native workflow definition differs from its register")
    return index


def add_primary(stage, packet):
    area = stage / "primary"
    area.mkdir(mode=0o700)
    for name, value in packet["sources"].items():
        path = Path(name)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("Unexpected cloud source path")
        target = area / "sources" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(value)
    atomic(area / "index.json", packet["index"])
    if verify_primary(stage) != packet["index"]:
        raise RuntimeError("Staged cloud editing source readback failed")
    manifest_path = stage / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    for file in area.rglob("*"):
        if file.is_file():
            manifest["files"][file.relative_to(stage).as_posix()] = hashlib.sha256(file.read_bytes()).hexdigest()
    atomic(manifest_path, manifest)


def main():
    os.umask(0o077)
    cfg = {**load_config(), "reports_in_primary_checkpoint": True}
    failures = []
    try:
        subprocess.run([sys.executable,"-B",str(ROOT/"scripts/capture.py")], cwd=ROOT, check=True)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        failures.append("editing sources (" + type(error).__name__ + ")")
    try:
        nucleus = select_nucleus(cfg)
    except (OSError, ValueError, RuntimeError, sqlite3.DatabaseError, subprocess.SubprocessError) as error:
        failures.append("Nucleus (" + type(error).__name__ + ")")
        print("Nucleus backup error:", str(error)[:400], file=sys.stderr)
    if failures:
        # Keep the separate report and evidence lane recoverable during an editor outage.
        rehearse_backup.main()
        raise RuntimeError("Incomplete primary backup: " + ", ".join(failures))
    packet = build(cfg, nucleus)
    receipt = rehearse_backup.main(packet, cfg)
    print(json.dumps({"checkpoint":receipt["tag"], "restore":receipt["run"], "nucleus":nucleus["tag"],
                      "media":nucleus["media_tag"], "nucleus_restore":nucleus["run"]}))


if __name__ == "__main__":
    main()

