"""Capture edits from the live apps. Each commit has the complete, reviewable diff."""
import argparse
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from layout import CONFIG, STATE, ROOT, STUDIO, EXAMPLE, VAULT, load_config, note_links, document_paths, canonical_workflows

def git(*args, check=True):
    return subprocess.run(["git","-C",str(ROOT),*map(str,args)],check=check,text=True,capture_output=True)

def source(config):
    result=canonical_workflows(config)
    for file in document_paths(config["vault"]):
        key=VAULT+"/"+file.relative_to(config["vault"]).as_posix()
        if file.is_symlink():raise ValueError("Linked vault file requires review: "+key)
        result[key]=note_links(file.read_text(),key,config)
    for prefix,folder,patterns in [
            (STUDIO,config.get("source_studio",config["studio"]),["*.command","engine/*.py","engine/*.js"]),
            (EXAMPLE,config.get("source_onboarding",config["onboarding"]),["*.command","Team Playbook/**/*.md","onboarding.test.cjs","Team Onboarding.n8n.json"])]:
        if not folder.is_dir():raise ValueError("Source folder is unavailable: "+prefix)
        for pat in patterns:
            for file in folder.glob(pat):
                if file.is_symlink():raise ValueError("Linked system file requires review: "+file.name)
                if file.is_file():result[prefix+"/"+file.relative_to(folder).as_posix()]=file.read_text()
    return result

def digest(contents):
    return hashlib.sha256(contents.encode()).hexdigest() if contents is not None else None

def write(path,contents):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w",dir=path.parent,delete=False) as f:f.write(contents)
    os.chmod(f.name,0o755 if path.suffix==".command" else 0o644)
    os.replace(f.name,path)

def load_state():
    file=STATE/"baseline.json"
    return json.loads(file.read_text()) if file.exists() else {}

def verify_destination():
    gh=shutil.which("gh") or str(Path.home()/".local/bin/gh")
    remote=git("remote","get-url","--push","origin").stdout.strip()
    if remote not in ("https://github.com/timmymudryak/fhb-operations.git","git@github.com:timmymudryak/fhb-operations.git"):
        raise ValueError("The configured GitHub destination has changed")
    reply=subprocess.check_output([gh,"repo","view","timmymudryak/fhb-operations","--json","visibility"],text=True)
    if json.loads(reply)["visibility"]!="PRIVATE":raise ValueError("Repository visibility has changed")

def capture(first,offline):
    from verify import inspect_text
    cfg=load_config()
    live=source(cfg)
    base=load_state()
    if not base and not first: raise ValueError("Initialize the baseline before enabling capture.")
    for key,value in live.items(): inspect_text(key,value)
    if not first:
        if git("branch","--show-current").stdout.strip()!="main":raise ValueError("Capture uses the main checkout")
        if git("status","--porcelain","--untracked-files=normal").stdout.strip():
            raise ValueError("Checkout has pending work. Finish the current change before capture.")
        if not offline:
            verify_destination()
            git("fetch","--quiet","origin","main")
            if git("merge-base","--is-ancestor","origin/main","HEAD",check=False).returncode:
                from pull_notes import fast_forward
                fast_forward(git,cfg,base)
                live=source(cfg)
            # A previous run can finish its push after network access returns.
            if git("rev-parse","HEAD").stdout != git("rev-parse","origin/main").stdout: git("push","origin","main")
    changes={}
    conflicts=[]
    for key in sorted(set(live)|set(base)):
        path=ROOT/key
        local=live.get(key)
        old=base.get(key)
        current=path.read_text() if path.is_file() else None
        if not first and digest(local)==old: continue
        if not first and digest(current) not in (old,digest(local)):
            conflicts.append(key);continue
        if current!=local:changes[key]=local
    if conflicts:raise ValueError("Both GitHub and the app changed: "+", ".join(conflicts))
    for key,value in changes.items():
        path=ROOT/key
        if value is None:path.unlink()
        else:write(path,value)
    if changes and not first:
        subprocess.run([sys.executable,str(ROOT/"scripts/verify.py")],check=True)
        git("add","-A","--",*changes)
        names=", ".join(Path(k).stem for k in changes)
        git("commit","-m","Capture app changes: "+names[:150])
    if not offline and not first:git("push","origin","main")
    write(STATE/"baseline.json",json.dumps({k:digest(v) for k,v in live.items()},indent=2)+"\n")
    print(str(len(changes))+" changed source files; "+str(len(live))+" checked.")

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--initial",action="store_true");ap.add_argument("--offline",action="store_true")
    args=ap.parse_args()
    STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (STATE/"capture.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        capture(args.initial,args.offline)

if __name__=="__main__":
    try:main()
    except (OSError,ValueError,subprocess.SubprocessError) as e:
        print(str(e),file=sys.stderr);sys.exit(1)
