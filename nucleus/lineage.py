"""Preserve source originals and independently verify the operating knowledge and map assets."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
from urllib.parse import urlsplit
from urllib.request import urlopen
from zipfile import ZipFile, ZIP_DEFLATED

from knowledge import atomic
from migrate_assets import MAPS, sha

DRIVE_ENTITIES = {"documents":"Document", "snippets":"Snippet", "script_sections":"ScriptSection",
                  "changelog":"ChangeLog", "onboarding_progress":"OnboardingProgress", "copy_events":"CopyEvent"}


def retained(source, destination):
    destination.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    if destination.exists():
        if sha(source)!=sha(destination):raise ValueError("An archived source changed: "+destination.name)
        return
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as output, source.open("rb") as file:
        shutil.copyfileobj(file,output)
    staged=Path(output.name)
    if sha(staged)!=sha(source):raise ValueError("Source changed during archival")
    staged.replace(destination)


def geography(system, exports, archive, db):
    with (exports/"AppSetting_export.csv").open(encoding="utf-8-sig",newline="") as f:
        original={r["key"]:r["value"] for r in csv.DictReader(f) if r["key"] in MAPS}
    evidence={}
    for key,leaf in MAPS.items():
        url=urlsplit(original[key])
        if url.scheme!="https" or url.hostname!="base44.app" or "/files/mp/public/" not in url.path or url.query:
            raise ValueError("Unexpected source geography location")
        raw=archive/"original-geography"/leaf
        raw.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        if not raw.exists():
            with tempfile.NamedTemporaryFile(dir=raw.parent,delete=False) as out, urlopen(original[key],timeout=90) as remote:
                shutil.copyfileobj(remote,out)
            Path(out.name).replace(raw)
        mapped=db.execute("SELECT json_extract(body,'$.value') FROM records WHERE entity='AppSetting' AND json_extract(body,'$.key')=?", (key,)).fetchone()[0]
        if mapped!="/geography/"+leaf:raise ValueError("Map setting does not use the expected independent route")
        local=system/"maps"/leaf
        if leaf.endswith(".csv"):
            equivalent=sha(raw)==sha(local)
        else:
            blob=raw.read_bytes()
            try: source=json.loads(blob.decode("utf8"))
            except UnicodeDecodeError:source=json.loads(blob.decode("latin-1"))
            equivalent=source==json.loads(local.read_text())
        if not equivalent:raise ValueError("Recovered geography differs from the source: "+leaf)
        evidence[key]={"route":mapped,"source_sha256":sha(raw),"local_sha256":sha(local),
                       "comparison":"exact bytes" if sha(raw)==sha(local) else "all decoded JSON values"}
    return evidence


def drive_check(file, db):
    export=json.loads(file.read_text())
    tables={}
    for name,entity in DRIVE_ENTITIES.items():
        ids=set()
        fields=0
        for item in export[name]:
            if item["id"] in ids:raise ValueError("Repeated Drive reference in "+name)
            ids.add(item["id"])
            found=db.execute("SELECT body FROM records WHERE entity=? AND id=?",(entity,item["id"])).fetchone()
            if not found:raise ValueError("A Drive record has no current independent counterpart in "+name)
            current=json.loads(found[0])
            for field,value in item.items():
                if value!=current.get(field) and not (value=="" and current.get(field) is None):
                    raise ValueError("The dated Drive copy differs in "+name+"."+field)
                fields+=1
        tables[entity]={"matched_rows":len(ids),"compared_fields":fields,
                        "independent_rows":db.execute("SELECT count(*) FROM records WHERE entity=?",(entity,)).fetchone()[0]}
    return {"exported_at":export["exported_at"],"sha256":sha(file),"tables":tables}


def training(source, archive):
    dest=archive/"acquisitions-onboarding"
    for name in ("Original-Training-Files.zip", "Source-Manifest.json", "Acquisitions-Onboarding-Source-Pack.txt",
                 "Base44-Onboarding-Import-Prompt.txt"):retained(source/name,dest/name)
    manifest=json.loads((dest/"Source-Manifest.json").read_text())
    originals=[]
    with ZipFile(dest/"Original-Training-Files.zip") as zipped:
        names=[i.filename for i in zipped.infolist() if not i.is_dir()]
        if len(set(names))!=len(names) or set(names)!={r["path"] for r in manifest}:
            raise ValueError("The training ZIP and source manifest have different inventories")
        for row in manifest:
            raw=zipped.read(row["path"])
            if len(raw)!=row["bytes"] or hashlib.sha256(raw).hexdigest()!=row["sha256"]:
                raise ValueError("An original training resource differs from the manifest")
            item = dest / "resources" / row["sha256"]
            item.parent.mkdir(mode=0o700, exist_ok=True)
            if item.exists():
                if item.is_symlink() or sha(item) != row["sha256"]:
                    raise ValueError("A retained training resource differs from the original")
            else:
                with tempfile.NamedTemporaryFile(dir=item.parent, delete=False) as out:
                    out.write(raw)
                Path(out.name).replace(item)
            originals.append({"name":row["path"],"bytes":row["bytes"],"sha256":row["sha256"],"use":row.get("use")})
    return {"files":originals,"zip_sha256":sha(dest/"Original-Training-Files.zip")}


def export_bundle(db, source, archive):
    originals=dict(db.execute("SELECT entity,source_sha256 FROM imports WHERE entity!='User'"))
    return write_export_bundle(source, archive/"original-business-exports.zip", originals)


def write_export_bundle(source, target, originals):
    manifest={}
    with tempfile.TemporaryDirectory(dir=target.parent) as scratch:
        output=Path(scratch)/target.name
        with ZipFile(output,"w",ZIP_DEFLATED,compresslevel=5) as dest:
            for entity,wanted in sorted(originals.items()):
                path=source/(entity+"_export.csv")
                actual=sha(path)
                if actual!=wanted:raise ValueError("The original export does not match its import receipt: "+entity)
                if entity=="AppSetting":
                    with path.open(encoding="utf-8-sig",newline="") as f:
                        reader=csv.DictReader(f);clean=io.StringIO(newline="")
                        writer=csv.DictWriter(clean,fieldnames=reader.fieldnames);writer.writeheader()
                        masked=0
                        for row in reader:
                            if re.search("secret|token|password|api.?key",row.get("key",""),re.I):
                                row["value"]="";masked+=1
                            writer.writerow(row)
                    raw=clean.getvalue().encode()
                    dest.writestr(path.name,raw)
                    manifest[path.name]={"original":actual,"archived":hashlib.sha256(raw).hexdigest(),"cleared_credentials":masked}
                else:
                    dest.write(path,path.name)
                    manifest[path.name]={"original":actual,"archived":actual,"cleared_credentials":0}
            dest.writestr("source-checksums.json",json.dumps(manifest,sort_keys=True))
        if target.exists():
            with ZipFile(target) as previous:
                if json.loads(previous.read("source-checksums.json"))!=manifest:raise ValueError("Archived input set differs from this import")
        else:output.replace(target)
    with ZipFile(target) as checked:
        for name,proof in manifest.items():
            checksum=hashlib.sha256()
            with checked.open(name) as src:
                for chunk in iter(lambda:src.read(1024*1024),b""):checksum.update(chunk)
            if checksum.hexdigest()!=proof["archived"]:raise ValueError("Archived export differs: "+name)
    return {"files":len(manifest),"exact":sum(p["original"]==p["archived"] for p in manifest.values()),
            "credential_fields_removed":sum(p["cleared_credentials"] for p in manifest.values()),"sha256":sha(target)}


def audit(system, exports, source, drive):
    folder=system/"source-archive"
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    exported_at = datetime.fromisoformat(json.loads(drive.read_text())["exported_at"].replace("Z", "+00:00"))
    if not exported_at.tzinfo:
        raise ValueError("The source export date needs a time zone")
    day = exported_at.astimezone(timezone.utc).strftime("%Y%m%d")
    link = folder / ("drive-nightly-" + day + ".json")
    if link.is_file() and sha(link) != sha(drive):
        link = folder / ("drive-nightly-" + exported_at.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + sha(drive)[:12] + ".json")
    retained(drive,link)
    with sqlite3.connect((system/"nucleus.sqlite").as_uri()+"?mode=ro",uri=True) as db:
        db.execute("BEGIN")
        data={"checked":datetime.now(timezone.utc).isoformat(),"exports":export_bundle(db,exports,folder),"drive":drive_check(link,db),
              "geography":geography(system,exports,folder,db),"training":training(source,folder)}
    atomic(folder/"lineage.json",json.dumps(data,sort_keys=True,indent=2)+"\n")
    return data


if __name__=="__main__":
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    for arg in ("system","exports","training_source","nightly_export"):ap.add_argument(arg,type=Path)
    args=ap.parse_args();data=audit(args.system.resolve(),args.exports,args.training_source,args.nightly_export)
    print("Verified",len(data["training"]["files"]),"original training resources,",len(data["geography"]),"maps and",
          sum(t["matched_rows"] for t in data["drive"]["tables"].values()),"independently saved Drive records.")
