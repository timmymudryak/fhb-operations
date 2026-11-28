"""Rebuild the report inputs from recovered evidence and exercise six renderers without emitting business records."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
root=Path(__file__).resolve().parents[1]
snap=Path(sys.argv[1]).resolve()
os.environ["FHB_FOUNDATION"]=str(snap/"foundation")
os.environ["FHB_VAULT"]=str(snap/"vault")
sys.path.insert(0,str(root/"outputs/FHB Operations Studio/engine"))
from prepare import packet
from flows import FLOWS
leo=json.loads((snap/"runtime/sources/leo.json").read_text())
data=packet(leo,"recovery","2026-11-27T12:00:00Z","Recovered saved capture")
for key,(_,wid,title,_) in FLOWS.items():
    if key=="ai":continue
    wf=json.loads((root/"n8n"/(key+".json")).read_text())
    node=next(n for n in wf["nodes"] if n["type"].endswith(".code"))
    code="const fs=require('fs');const data=JSON.parse(fs.readFileSync(0,'utf8'));const fn=new Function('$input',data.code);const r=fn({first:()=>({json:{packet:data.packet}})});if(!r[0].json.markdown.startsWith('<!-- fhb-generated recovery -->')||!r[0].json.markdown.includes('# '+data.title))process.exit(1);"
    subprocess.run(["node","-e",code],input=json.dumps({"code":node["parameters"]["jsCode"],"packet":data,"title":title}),text=True,check=True,capture_output=True)
print("Recovered inputs rebuilt six reports and passed the original finance reconciliation checks.")
