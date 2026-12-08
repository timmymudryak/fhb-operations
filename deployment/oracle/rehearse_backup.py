"""Seal a cloud checkpoint and wait for GitHub to restore that specific release."""
import argparse
import hashlib
import json
import os
import shutil
import tarfile
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from backup import assemble, copy, seal, verify
from layout import load_config
from capture import write
from watch import saved_inputs_stamp
import preserve_vault_annotations as annotations

REPO = "timmymudryak/fhb-operations"

class SourceChanged(ValueError):
    """The source advanced before an independently verifiable copy was frozen."""


def gh(*args):
    return subprocess.check_output(["gh", *args], cwd=ROOT, text=True, stderr=subprocess.PIPE).strip()

def restored(run_id):
    route = f"repos/{REPO}/actions/runs/{run_id}"
    deadline = time.monotonic() + 150
    while True:
        try:
            run = json.loads(gh("api", route))
        except subprocess.CalledProcessError as err:
            # Workflow dispatch can return an ID before the run is visible to the API.
            if "HTTP 404" not in (err.stderr or "") or time.monotonic() >= deadline:
                raise
            time.sleep(8)
            continue
        if (run["id"], run["path"], run["event"], run["head_branch"]) != (
            int(run_id), ".github/workflows/recovery.yml", "workflow_dispatch", "main"
        ):
            raise ValueError("Unexpected recovery run")
        if run["status"] == "completed":
            break
        if time.monotonic() >= deadline:
            raise TimeoutError("Restore is still waiting on GitHub")
        time.sleep(8)
    if run["conclusion"] != "success":
        return False
    jobs = json.loads(gh("api", route + "/jobs"))["jobs"]
    return any(job["name"] == "recover" and job["conclusion"] == "success" and
               any(step["name"] == "Verify every recovered input and report" and
                   step["conclusion"] == "success" for step in job["steps"]) for job in jobs)


DAILY = re.compile(r"(?:state|health|writer-health)\.json|[1-9]\d*\.preflight\.json|"
                   r"\d{4}-\d{2}-\d{2}\.[1-9]\d*\.(?:acquisitions\.json\.gz|transactions\.json\.gz|receipt\.json|writer\.json)")
JOURNAL = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.(?:property_beds|property_baths|property_sqft|"
                     r"property_year_built|asking_price|list_price|custom_fields\.(?:mortgage|property_condition))"
                     r"(?:\.\d{4}-\d{2}-\d{2}T[0-9.+-]{8,36}\.presubmit)?\.json|review-required\.json")
REVIEWED_IMPORT = re.compile(r"reviewed-six-native-text-fields(?:\.[0-9a-f]{64})?\.json|[0-9a-f]{64}\.(?:receipt|review)\.json|"
                            r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}-device-asr\.json")
THREAD = re.compile(r"\d{10}\.\d{6}(?:\.[0-9a-f]{64})?\.json\.gz")
PORTFOLIO_JOURNAL = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.(?:property_beds|property_baths|property_sqft|"
                               r"property_year_built|asking_price|list_price|custom_fields\.(?:mortgage|property_condition|reason_for_selling))"
                               r"\.json|review-required\.json")
NIGHTLY = re.compile(r"(?:last-complete|health)\.json|\d{4}-\d{2}-\d{2}\.[1-9]\d*\.(?:json\.gz|error\.json)")
PPC = re.compile(r"delayed-census\.json|nightly-timer-receipts\.json|opportunity-20261201\.json\.cloud\.age|openai-budget\.verified\.sqlite|initial-checkpoint\.tar\.age|initial-receipt\.json|baseline\.json|ppc-prior\.json|slack-alerts\.json|identity-(?:initial|coverage)\.json|state\.json|health\.json|unresolved\.json|intent\.json|[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9a-f]{32}\.json\.age")
PREFIX = "oracle-state/cloud-jobs/"

def is_age_file(path):
    with path.open("rb") as source:
        return source.readline(22) == b"age-encryption.org/v1\n"

def file_hash(path):
    value=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):
            value.update(block)
    return value.hexdigest()

def evidence_manifest(cloud):
    """Allowlist private records only. Keys, enrollments, locks and unrelated host data are excluded."""
    if cloud.is_symlink():
        raise ValueError("Unsafe private state directory")
    paths=[]
    seed=cloud/"historical-field-receipts.json"
    if seed.exists() or seed.is_symlink():
        paths.append(seed)
    catalog=cloud/"original-evidence/catalog.json"
    sidecar=cloud/"original-evidence/catalog.json.sha256"
    coverage=cloud/"underwriting-slack/seed-coverage.json"
    for fixed in (catalog,sidecar,coverage,cloud/"field-evidence-replay.json",cloud/"portfolio-write-history.json"):
        if fixed.parent.is_symlink():
            raise ValueError("Unsafe private evidence directory")
        if fixed.exists() or fixed.is_symlink():
            paths.append(fixed)
    for directory,allowed in (("ppc-grading",PPC),("portfolio-writes",PORTFOLIO_JOURNAL),("nightly-portfolio",NIGHTLY),("daily-evidence",DAILY),("field-writes",JOURNAL),("reviewed-field-once",REVIEWED_IMPORT),("underwriting-slack/threads",THREAD)):
        area=cloud/directory
        if area.is_symlink() or area.parent.is_symlink():
            raise ValueError("Unsafe evidence directory")
        if area.exists():
            paths.extend(p for p in area.iterdir() if allowed.fullmatch(p.name))
    index=cloud/"underwriting-slack/index.json"
    if index.exists() or index.is_symlink():
        paths.append(index)
    manifest={}
    for p in sorted(paths):
        if p.is_symlink() or not p.is_file():
            raise ValueError("Unsafe evidence source")
        manifest[p.relative_to(cloud).as_posix()]=file_hash(p)
    ppc=cloud/"ppc-grading"
    checkpoint=("initial-checkpoint.tar.age","initial-receipt.json","baseline.json")
    if any(ppc/name in paths for name in checkpoint):
        if not all(ppc/name in paths for name in checkpoint):
            raise ValueError("PPC source handoff is incomplete")
        ppc_receipt=json.loads((ppc/"initial-receipt.json").read_text())
        if (ppc_receipt["source_files"]!=37 or ppc_receipt["schema"]!=1 or
            manifest["ppc-grading/initial-checkpoint.tar.age"]!=ppc_receipt["cipher_sha256"] or
            manifest["ppc-grading/baseline.json"]!=ppc_receipt["baseline_sha256"] or
            not is_age_file(ppc/"initial-checkpoint.tar.age")):
            raise ValueError("PPC source handoff differs from the verified import")
    ppc_state=ppc/"state.json"
    if ppc_state in paths:
        summary=json.loads(ppc_state.read_text())
        run_name=summary["receipt"]
        if (not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9a-f]{32}\.json\.age",run_name)
                or "ppc-grading/"+run_name not in manifest or not is_age_file(ppc/run_name)):
            raise ValueError("PPC grading is missing its sealed run receipt")
        gates=[summary,*summary.get("semantic_gates",{}).values()]
        for proof in (gate.get(name) for gate in gates for name in ("dry_run","pilot")):
            if proof and (not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9a-f]{32}\.json\.age",proof["receipt"])
                          or not re.fullmatch(r"[0-9a-f]{64}",proof["sha256"])
                          or manifest.get("ppc-grading/"+proof["receipt"])!=proof["sha256"]
                          or not is_age_file(ppc/proof["receipt"])):
                raise ValueError("PPC release evidence is unavailable or changed")
    nightly=cloud/"nightly-portfolio/last-complete.json"
    if nightly in paths:
        receipt=json.loads(nightly.read_text())
        name=receipt["artifact"]
        if (not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.[1-9]\d*\.json\.gz",name)
                or receipt.get("status")!="Completed" or manifest.get("nightly-portfolio/"+name)!=receipt["sha256"]):
            raise ValueError("Completed nightly portfolio report is missing or differs from its receipt")
    if seed in paths:
        targets=json.loads(seed.read_text())
        if (not isinstance(targets,list) or any(not isinstance(row,list) or len(row)!=2
                or not isinstance(row[0],str) or not re.fullmatch(r"(?:[a-f0-9]{64}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})",row[0])
                or not isinstance(row[1],str) or not re.fullmatch(r"[a-z][a-z0-9_.]{0,127}",row[1]) for row in targets)):
            raise ValueError("Historical exclusions contain fields outside the identifier ledger")
    if catalog in paths or sidecar in paths:
        if not (catalog in paths and sidecar in paths and sidecar.read_text().strip()==manifest["original-evidence/catalog.json"]):
            raise ValueError("Original-document catalog has no matching digest")
        data=json.loads(catalog.read_text())
        records=data["records"]
        if (data["schema"]!=1 or data["counts"]["references"]!=len(records)
                or data["counts"]["original_reviews"]!=sum(r.get("reviewed") is True for r in records.values())
                or any(r.get("file_id")!=fid or type(r.get("reviewed")) is not bool
                       or (r["reviewed"] and not re.fullmatch(r"[0-9a-f]{64}",r.get("sha256",""))) for fid,r in records.items())):
            raise ValueError("Original-document receipt count or identity changed")
    if coverage in paths:
        data=json.loads(coverage.read_text())
        if any(type(data.get(k)) is not int or data[k]<0 for k in ("eligible_threads","properties","messages","source_holds","ambiguous_or_unmatched")):
            raise ValueError("Invalid retained underwriting coverage")
    if index in paths:
        for ts,ref in json.loads(index.read_text())["threads"].items():
            relative="underwriting-slack/"+ref["artifact"]
            if not re.fullmatch(r"\d{10}\.\d{6}",ts) or not Path(relative).name.startswith(ts+".") or manifest.get(relative)!=ref["sha256"]:
                raise ValueError("Underwriting source does not match its private index")
    state=cloud/"daily-evidence/state.json"
    if state in paths:
        info=json.loads(state.read_text())
        for source,ref in info["sources"].items():
            actual=manifest.get("daily-evidence/"+ref["artifact"])
            if source not in {"acquisitions","transactions"} or not actual or actual!=ref["sha256"]:
                raise ValueError("Scan source does not match its receipt")
        last=info.get("last_complete")
        if last and "daily-evidence/"+last["receipt"] not in manifest:
            raise ValueError("Missing completed daily scan receipt")
    return manifest

def evidence_stamp(cfg):
    manifest=evidence_manifest(cfg["runtime"]/"cloud-jobs")
    stamp=saved_inputs_stamp(cfg)
    if manifest:
        fingerprint=hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest()
        stamp=stamp+[["verified-oracle-evidence",len(manifest),fingerprint]]
    return stamp,manifest

def add_evidence(stage, cloud, expected):
    manifest_path=stage/"manifest.json"
    manifest=json.loads(manifest_path.read_text())
    for name,digest in expected.items():
        relative=PREFIX+name
        target=stage/relative
        copy(cloud/name,target)
        if file_hash(target)!=digest:
            raise SourceChanged("Private source changed during sealing")
        manifest["files"][relative]=digest
    manifest_path.write_text(json.dumps(manifest,indent=2))
    if evidence_manifest(stage/PREFIX)!=expected:
        raise ValueError("Private source restore rehearsal differs")

def seal_host(dest,cfg,expected,primary=None,report_stamp=None):
    if not expected and primary is None:
        result = seal(dest)
        if report_stamp is not None and report_stamp != saved_inputs_stamp(cfg):
            raise SourceChanged("Report source changed during sealing")
        return result
    recipient=(ROOT/"recovery-recipient.txt").read_text().strip()
    if not re.fullmatch(r"age1[0-9a-z]{58}",recipient):
        raise ValueError("Unexpected recovery recipient")
    with tempfile.TemporaryDirectory() as tmp:
        stage=Path(tmp)/"snapshot"
        stage.mkdir(mode=0o700)
        assemble(cfg,stage)
        if report_stamp is not None and report_stamp != saved_inputs_stamp(cfg):
            raise SourceChanged("Report source changed during capture")
        add_evidence(stage,cfg["runtime"]/"cloud-jobs",expected)
        if primary is not None:
            from primary_backup import add_primary, assert_sources_current
            add_primary(stage, primary)
            assert_sources_current(cfg, primary)
        verify(stage)
        plain=Path(tmp)/"inputs.tgz"
        with tarfile.open(plain,"w:gz") as tar:
            for p in sorted(stage.rglob("*")):
                if p.is_file():
                    tar.add(p,arcname=p.relative_to(stage),recursive=False)
        age=shutil.which("age") or str(Path.home()/".local/bin/age")
        subprocess.run([age,"-r",recipient,"-o",str(dest),str(plain)],check=True)

def recover_evidence(checked,destination):
    """Extract the verified state into a new separate host recovery folder. Re-enrollment is separate."""
    verify(checked)
    cloud=checked/PREFIX
    expected=evidence_manifest(cloud)
    if not expected or destination.exists() or destination.is_symlink():
        raise ValueError("Restore needs a checked Oracle checkpoint and a new destination")
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        target=Path(temporary)/"cloud-jobs"
        target.mkdir(mode=0o700)
        for name in expected:
            copy(cloud/name,target/name)
            (target/name).chmod(0o600)
        for directory in target.rglob("*"):
            if directory.is_dir():
                directory.chmod(0o700)
        if evidence_manifest(target)!=expected:
            raise ValueError("Restored private evidence differs")
        target.rename(destination)
    return len(expected)

def capture_checkpoint(primary=None, cfg=None):
    target = json.loads(gh("repo", "view", "--json", "nameWithOwner,visibility"))
    if target != {"nameWithOwner": REPO, "visibility": "PRIVATE"}:
        raise ValueError("Unexpected backup destination")
    if cfg is None:
        cfg = load_config()
    annotations.preserve(cfg["runtime"] / annotations.RECOVERED, cfg["vault"] / annotations.DESTINATION)
    receipt = cfg["runtime"] / "cloud-jobs" / ("primary-backup.json" if primary else "rehearsal.json")
    before, evidence = evidence_stamp(cfg)
    report_stamp = before[:-1] if evidence else before[:]
    if primary:
        before.append(["cloud-editing-sources", primary["digest"]])
    prior = json.loads(receipt.read_text()) if receipt.exists() else {}
    if prior.get("inputs") == before and prior.get("verified"):
        print("Last restored checkpoint still matches inputs:", prior["tag"])
        return prior
    if prior.get("inputs") == before and prior.get("uploaded"):
        tag = prior["tag"]
    else:
        start = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        tag = ("checkpoint-" + start + "-" + str(uuid.uuid4().int)[:10] if primary else
               "oracle-test-" + start + "-" + uuid.uuid4().hex[:8])
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "report-inputs.tar.gz.age"
            # Each source is validated against its frozen bytes. Later work belongs
            # in the next checkpoint and does not invalidate a completed snapshot.
            seal_host(out,cfg,evidence,primary,report_stamp)
            options = (["--title","Oracle production recovery checkpoint","--notes",
                        "Encrypted editing sources, report inputs, Oracle evidence and linked Nucleus system and recordings."]
                       if primary else ["--prerelease","--title","Oracle recovery rehearsal","--notes",
                                        "Encrypted host rehearsal. Kept separate from production checkpoints."])
            gh("release", "create", tag, str(out), "--repo", REPO, "--latest=false",
               "--target", primary["index"]["commit"] if primary else "main", *options)
        prior = {"tag": tag, "inputs": before, "uploaded": True, "oracle_evidence_files":len(evidence)}
        write(receipt, json.dumps(prior))
    print("Encrypted rehearsal release:", tag, flush=True)
    url = prior.get("run") or gh("workflow", "run", "recovery.yml", "--repo", REPO, "--ref", "main", "-f", "checkpoint=" + tag)
    run = re.fullmatch(r"https://github\.com/timmymudryak/fhb-operations/actions/runs/(\d+)", url)
    if not run:
        raise ValueError("GitHub did not return the exact restore run")
    prior["run"] = url
    write(receipt, json.dumps(prior))
    print(url, flush=True)
    if not restored(run[1]):
        del prior["run"]
        write(receipt, json.dumps(prior))
        raise RuntimeError("GitHub did not complete the encrypted restore verification")
    prior["verified"] = True
    write(receipt, json.dumps(prior))
    return prior

def main(primary=None, cfg=None):
    for attempt in range(3):
        try:
            return capture_checkpoint(primary, cfg)
        except SourceChanged:
            if attempt == 2:
                raise
            time.sleep(2)


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--recover-daily-state",nargs=2,type=Path,metavar=("CHECKED_ARCHIVE","NEW_FOLDER"))
    args=parser.parse_args()
    os.umask(0o077)
    if args.recover_daily_state:
        print("Verified private Oracle records:",recover_evidence(*args.recover_daily_state))
    else:
        main()
