"""Check tracked sources and importable workflow graphs without any business data."""
import json
import re
import sys
from pathlib import Path
from layout import ROOT, IDS, EXCHANGE

SENSITIVE=re.compile(r"(?:github_pat_[A-Za-z0-9_]{35,}|gh[pousr]_[A-Za-z0-9]{30,}|sk-(?:proj-)?[A-Za-z0-9_-]{32,}|AKIA[A-Z0-9]{16}|-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----|AGE-SECRET-KEY-1[0-9A-Z]{35,}|https?://[^\s/:@]+:[^\s/@]+@)",re.I)

def inspect_text(name,text):
    if SENSITIVE.search(text):raise ValueError("Possible credential in "+name)
    if name.startswith(("n8n/","vault/")) and ("/Users/" in text or "/private/var/folders/" in text):
        raise ValueError("Machine-specific path in "+name)

def main():
    import subprocess
    files=subprocess.check_output(["git","-C",str(ROOT),"ls-files","-z","--cached","--others","--exclude-standard"]).decode().split("\0")
    for name in filter(None,files):
        p=ROOT/name
        if not p.exists():continue
        if p.is_symlink():raise ValueError("Unreviewed symbolic link: "+name)
        inspect_text(name,p.read_text())
        if re.search(r"(?:^|/)(?:credentials?\.json|\.env|workspace\.json|node_modules|private)(?:/|$)",name,re.I):
            raise ValueError("Machine-only path in history: "+name)
    seen=set()
    for f in sorted((ROOT/"n8n").rglob("*.json")):
        flow=json.loads(f.read_text()); wid=flow["id"]
        if f.parent.name!="published":
            if wid in seen:raise ValueError("Duplicate workflow ID: "+wid)
            seen.add(wid)
        nodes=flow["nodes"]; names={n["name"] for n in nodes}
        if len(names)!=len(nodes) or len({n["id"] for n in nodes})!=len(nodes):raise ValueError("Duplicate workflow node: "+f.name)
        if flow.get("pinData") or flow.get("staticData") or any(n.get("credentials") for n in nodes):raise ValueError("Private runtime state in "+f.name)
        for name,ports in flow["connections"].items():
            if name not in names:raise ValueError("Missing source node: "+name)
            for lanes in ports.values():
                for lane in lanes:
                    for edge in lane or []:
                        if edge["node"] not in names:raise ValueError("Missing destination node: "+edge["node"])
        for node in nodes:
            if node["type"].endswith(".readWriteFile"):
                path=node["parameters"].get("fileSelector",node["parameters"].get("fileName",""))
                if not path.startswith(EXCHANGE+"/"):raise ValueError("Unmapped n8n file path: "+f.name)
    dep=ROOT/"deployment/workflows.json"
    if dep.is_file():
        inventory=json.loads(dep.read_text())
        if {w["id"] for w in inventory}!=seen:raise ValueError("Deployment register differs from the workflow set")
        for w in inventory:
            for key in ("definition","published_definition"):
                if w.get(key) and not (ROOT/w[key]).is_file():raise ValueError("Definition missing from deployment register")
    if not set(IDS)<=seen:raise ValueError("A baseline workflow is missing; review a retirement explicitly")
    print("Validated "+str(len(seen))+" workflow graphs and repository files.")
    from verify_links import verify_links
    verify_links()

if __name__=="__main__":main()
