"""Seal the inputs needed to rebuild the seven FHB operations reports."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
from layout import ROOT, load_config

# Deliberately project the columns actually consumed by the operations reports.
TABLES={
 "company_profit":"month,revenue_cents,expense_cents,profit_cents",
 "owner_allocations":"component_id,owner,allocated_cents",
 "ledger_components":"component_id,accounting_date,category,expense_cents",
 "ad_reports":"period,start_date,end_date,cost_cents,impressions,clicks,conversion_hundredths",
 "campaign_spend":"period,campaign,cost_cents,clicks,conversion_hundredths",
 "ppc_inquiries":"result", "gaps":"topic,coverage,next_evidence","controls":"control_id",
}

def copy(source,target):
    if source.is_symlink() or not source.is_file():raise ValueError("Required file unavailable: "+source.name)
    target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target)

def assemble(cfg,stage):
    f=cfg["foundation"];out=stage/"foundation";out.mkdir()
    leo=cfg["runtime"]/"operations/sources/leo.json";data=json.loads(leo.read_text())
    if not data.get("complete"):raise ValueError("Saved Leo source is incomplete")
    needed={x["lead_id"] for x in data["tasks"] if x.get("lead_id")}
    with sqlite3.connect(f.joinpath("FHB.sqlite").as_uri()+"?mode=ro",uri=True) as src, sqlite3.connect(out/"FHB.sqlite") as dst:
        src.execute("BEGIN")
        for name,columns in TABLES.items():
            dst.execute("create table "+name+"("+columns+")")
            result=src.execute("select "+columns+" from "+name)
            dst.executemany("insert into "+name+" values ("+",".join("?" for _ in result.description)+")",result)
        dst.execute("create table leads(lead_id,street,city,state)")
        dst.executemany("insert into leads values (?,?,?,?)",(r for r in src.execute("select lead_id,street,city,state from leads") if r[0] in needed))
    capture=json.loads((f/"Verification.json").read_text())["capture"]
    (out/"Verification.json").write_text(json.dumps({"capture":capture}))
    for name in [Path("captures")/capture/"finance.json",Path("evidence/2026-11-27/scope.json"),
                 sorted((f/"evidence/signed-deal-reviews").glob("*.json"))[-1].relative_to(f)]:
        copy(f/name,out/name)
    reviews=sorted((f/"evidence/task-reviews").glob("*.json"))
    if reviews:
        task_source=reviews[-1]
        review=json.loads(task_source.read_text())
        limited={"rechecked_at":review["rechecked_at"],"cases":[
            {"lead_id":case["lead_id"],"bucket":case["bucket"],"title":case["title"],"action":case["action"],
             "condition":case.get("condition",""),"tasks":[{k:t.get(k) for k in ("id","title","owners","due_at")} for t in case["tasks"]]}
            for case in review["cases"]]}
        target=out/task_source.relative_to(f);target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(json.dumps(limited,ensure_ascii=False,indent=2))
    for review_path in sorted((f/"evidence/operations-task-updates").glob("*.json")) + sorted((f/"evidence/signed-next-actions").glob("*.json")):
        # Keep the dated owner decision and its limited evidence references in the encrypted checkpoint.
        copy(review_path,out/review_path.relative_to(f))
    for inventory in sorted((f/"evidence/business-inventory").glob("*.json")):
        copy(inventory,out/inventory.relative_to(f))
        if inventory.name.endswith("-migration-evidence.json"):
            from migration_sources import read_sources
            read_sources(inventory.parent, json.loads(inventory.read_text()))
            source = inventory.with_suffix(".zip")
            copy(source, out / source.relative_to(f))
        if inventory.name.endswith("-intake-evidence.json"):
            from intake_exports import read_originals
            receipt = json.loads(inventory.read_text())
            read_originals(inventory.parent, receipt)
            source = inventory.with_suffix(".zip")
            copy(source, out / source.relative_to(f))
        if inventory.name.endswith("-parked.json"):
            record=json.loads(inventory.read_text())
            name=record["originalReview"]
            if Path(name).name!=name or not name.endswith(".json"):
                raise ValueError("Invalid historic parked review reference")
            original=f/"evidence/signed-deal-reviews"/name
            if hashlib.sha256(original.read_bytes()).hexdigest()!=record["originalSha256"]:
                raise ValueError("Historic parked case evidence has changed")
            copy(original,out/original.relative_to(f))
        if inventory.name.endswith(("-property-evidence.json", "-agreement-evidence.json", "-parked-evidence.json", "-canceled-evidence.json", "-billing-evidence.json", "-overdue-evidence.json")):
            from inventory_funded import verify_packet
            receipt = json.loads(inventory.read_text())
            source = inventory.with_suffix(".zip")
            verify_packet(source, receipt)
            copy(source, out / source.relative_to(f))
    links = f / "evidence/signed-source-links.json"
    if links.is_file():
        copy(links,out / links.relative_to(f))
    copy(leo,stage/"runtime/sources/leo.json")
    for p in (cfg["exchange"]/"input").glob("*.json"):copy(p,stage/"exchange/input"/p.name)
    for sub in ["Reports","Inbox"]:
        for p in (cfg["vault"]/"FHB Operations"/sub).rglob("*.md"):
            copy(p,stage/"vault"/p.relative_to(cfg["vault"]))
    owner_desk=cfg["vault"]/"FHB Operations/Reports/Signed deal owner decisions.json"
    if owner_desk.is_file():copy(owner_desk,stage/"vault"/owner_desk.relative_to(cfg["vault"]))
    def stable_fingerprint():
        return {p.relative_to(stage).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(stage.rglob("*")) if p.is_file()}
    manifest=stable_fingerprint()
    if len(list((stage/"exchange/input").glob("*.json")))<7:raise ValueError("Expected seven workflow input packets")
    (stage/"manifest.json").write_text(json.dumps({"schema":1,"leo_at":data["captured_at"],"files":manifest},indent=2))
    return hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest()

def verify(folder):
    m=json.loads((folder/"manifest.json").read_text())
    actual={p.relative_to(folder).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob("*") if p.is_file() and p!=folder/"manifest.json"}
    if m["schema"]!=1 or actual!=m["files"]:raise ValueError("Recovered file digest mismatch")
    with sqlite3.connect((folder/"foundation/FHB.sqlite").as_uri()+"?mode=ro",uri=True) as db:
        if db.execute("pragma integrity_check").fetchone()[0]!="ok":raise ValueError("Recovered report database is unreadable")
    return len(actual)

def unpack(archive,dest):
    if dest.exists():raise ValueError("Unpack requires a new destination")
    dest.mkdir(mode=0o700,parents=True)
    with tarfile.open(archive,"r:gz") as tar:
        for member in tar:
            name=Path(member.name)
            if not member.isfile() or name.is_absolute() or ".." in name.parts:raise ValueError("Unexpected recovery member")
            target=dest/name;target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            with target.open("xb") as out:shutil.copyfileobj(tar.extractfile(member),out)
            target.chmod(0o600)
    print("Verified",verify(dest),"recovered files.")

def seal(dest):
    public=(ROOT/"recovery-recipient.txt").read_text().strip()
    with tempfile.TemporaryDirectory() as td:
        folder=Path(td);stage=folder/"source";stage.mkdir()
        fingerprint=assemble(load_config(),stage)
        tarfile_path=folder/"report-inputs.tar.gz"
        with tarfile.open(tarfile_path,"w:gz") as tar:
            for p in sorted(stage.rglob("*")):
                if p.is_file():tar.add(p,arcname=p.relative_to(stage),recursive=False)
        age=shutil.which("age") or str(Path.home()/".local/bin/age")
        subprocess.run([age,"-r",public,"-o",str(dest),str(tarfile_path)],check=True)
        print(fingerprint)
if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__);sub=ap.add_subparsers(dest="action",required=True)
    s=sub.add_parser("seal");s.add_argument("output",type=Path)
    u=sub.add_parser("unpack");u.add_argument("archive",type=Path);u.add_argument("folder",type=Path)
    args=ap.parse_args()
    if args.action=="seal":seal(args.output)
    else:unpack(args.archive,args.folder)
