"""Restore the system and its encrypted report inputs using only a private GitHub checkout and a fresh machine."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from activate_inputs import activate
from backup import unpack
from install_age import install
from layout import ROOT
from restore import restore

def run(*args,quiet=False):
    p=subprocess.run(list(map(str,args)),check=True,capture_output=quiet,text=True,cwd=ROOT)
    return (p.stdout or "").strip()

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("--to",type=Path,required=True)
    ap.add_argument("--tag",required=True);ap.add_argument("--n8n",default=str(ROOT/"runtime/node_modules/.bin/n8n"))
    opt=ap.parse_args()
    if not re.fullmatch(r"checkpoint-[0-9TZ-]+",opt.tag):ap.error("Use a checkpoint release tag.")
    if opt.to.exists() and any(opt.to.iterdir()):ap.error("Use an empty destination.")
    if not Path(opt.n8n).is_file():ap.error("Install the pinned n8n runtime, or pass its executable with --n8n.")
    gh=shutil.which("gh") or str(Path.home()/".local/bin/gh")
    with tempfile.TemporaryDirectory() as t:
        td=Path(t);tools=Path(shutil.which("age")).parent if shutil.which("age") and shutil.which("age-keygen") else install(td/"tools")
        key=td/"recipient";run(tools/"age-keygen","-o",key,quiet=True)
        pub=run(tools/"age-keygen","-y",key,quiet=True)
        url=run(gh,"workflow","run","recovery.yml","--ref","main","-f","checkpoint="+opt.tag,"-f","recipient="+pub,quiet=True)
        result=re.search(r"/actions/runs/(\d+)",url)
        if not result:raise ValueError("GitHub did not return a run URL. Use the manual recovery instructions.")
        run_id=result[1];print("GitHub recovery run",run_id,flush=True)
        run(gh,"run","watch",run_id,"--exit-status","--interval","4")
        run(gh,"run","download",run_id,"-n","recovered-inputs","-D",td)
        run(tools/"age","-d","-i",key,"-o",td/"verified.tgz",td/"recovery.age")
        unpack(td/"verified.tgz",td/"snapshot")
        restore(opt.to,opt.n8n,False)
        activate(td/"snapshot",opt.to.resolve())
    print("Open the recovered YIMMY FHB3M folder in Obsidian.")
if __name__=="__main__":main()
