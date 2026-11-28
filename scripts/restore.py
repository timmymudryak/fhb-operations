"""Restore into a new directory and import all saved workflow definitions into a fresh n8n database."""
import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from layout import ROOT, STUDIO, EXAMPLE, FOUNDATION, document_paths, native_workflows, note_links

def configure(dest,binary):
    return dict(vault=dest/"YIMMY FHB3M", studio=dest/STUDIO, onboarding=dest/EXAMPLE,
                foundation=dest/FOUNDATION,runtime=dest/"runtime-state",exchange=dest/"exchange",
                history=dest/"private/historical-leo",binary=Path(binary).resolve(),repository=ROOT,source_studio=ROOT/STUDIO,source_onboarding=ROOT/EXAMPLE)

def installation_variables(cfg):
    return dict(FHB_VAULT=str(cfg["vault"]),FHB_RUNTIME=str(cfg["runtime"]),FHB_EXCHANGE=str(cfg["exchange"]),
               FHB_FOUNDATION=str(cfg["foundation"]),FHB_N8N_BINARY=str(cfg["binary"]),
               FHB_MACHINE_CONFIG=str(cfg["runtime"].parent/"machine.json"),FHB_GIT_STATE=str(cfg["runtime"]/"github"),
               N8N_USER_FOLDER=str(cfg["runtime"]/"n8n-data"),N8N_RESTRICT_FILE_ACCESS_TO=str(cfg["exchange"]),
               N8N_LISTEN_ADDRESS="127.0.0.1",N8N_HOST="127.0.0.1",N8N_PORT="5783",
               N8N_DIAGNOSTICS_ENABLED="false",N8N_VERSION_NOTIFICATIONS_ENABLED="false",
               GENERIC_TIMEZONE="America/Los_Angeles")

def environment(cfg):
    return {**os.environ, **installation_variables(cfg)}

def restore(dest,binary,skip_import):
    dest=dest.resolve()
    if dest.is_dir() and any(dest.iterdir()):raise ValueError("Choose an empty recovery folder.")
    dest.mkdir(parents=True,exist_ok=True)
    cfg=configure(dest,binary)
    for k,folder in (("studio",STUDIO),("onboarding",EXAMPLE)):
        shutil.copytree(ROOT/folder,cfg[k])
    for name in ("input","out"):(cfg["exchange"]/name).mkdir(parents=True)
    cfg["foundation"].mkdir(parents=True)
    cfg["history"].mkdir(parents=True)
    # This copy is readable without the original migration workspace.
    history=cfg["history"]/"START-HERE.md"
    history.write_text((ROOT/"sources/leo-handoff.md").read_text().replace("](operating-evidence.md)","](https://github.com/timmymudryak/fhb-operations/blob/main/sources/operating-evidence.md)").replace("](coverage.md)","](https://github.com/timmymudryak/fhb-operations/blob/main/sources/coverage.md)").replace("](conflicts.md)","](https://github.com/timmymudryak/fhb-operations/blob/main/sources/conflicts.md)"))
    for p in document_paths(ROOT/"vault"):
        rel=p.relative_to(ROOT/"vault"); target=cfg["vault"]/rel
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(note_links(p.read_text(),"vault/"+str(rel),cfg,outward=False))
    shutil.copytree(ROOT/"examples/vault-inbox",cfg["vault"]/"FHB Operations/Inbox")
    (cfg["vault"]/"FHB Operations/Reports").mkdir()
    wfs=native_workflows(cfg["exchange"])
    export=cfg["studio"]/"Workflows";export.mkdir(exist_ok=True)
    for w in wfs:(export/(w["id"]+".json")).write_text(json.dumps(w,indent=2)+"\n")
    src=dest/"import-workflows.json";src.write_text(json.dumps(wfs))
    (dest/"machine.json").write_text(json.dumps({k:str(v) for k,v in cfg.items()},indent=2)+"\n")
    env=environment(cfg)
    envline="\n".join("export "+k+"="+shlex.quote(v) for k,v in installation_variables(cfg).items())
    for command in cfg["studio"].glob("*.command"):
        text=command.read_text().replace("#!/bin/zsh\n","#!/bin/zsh\n"+envline+"\n")
        command.write_text(text)
    opener=cfg["onboarding"]/"Open n8n.command"
    opener.write_text("#!/bin/zsh\n"+envline+'\nexec "$FHB_N8N_BINARY" start --open\n')
    copilot=cfg["onboarding"]/"Open playbook with Copilot.command"
    copilot.write_text("#!/bin/zsh\nset -eu\n"+envline+'\nexport PATH="$HOME/.local/bin:$PATH"\ncd -- "$FHB_VAULT"\nexec copilot\n')
    if not skip_import:
        subprocess.run([str(cfg["binary"]),"import:workflow","--input="+str(src)],env=env,check=True)
    print("Restored "+str(len(wfs))+" definitions to "+str(dest))
    return cfg

if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("--to",type=Path,required=True)
    ap.add_argument("--n8n",default=str(ROOT/"runtime/node_modules/.bin/n8n"))
    ap.add_argument("--files-only",action="store_true");args=ap.parse_args()
    restore(args.to,args.n8n,args.files_only)
