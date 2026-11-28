"""Shared machine configuration, portable links, and live n8n export."""
import json
import os
import re
import sqlite3
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
STATE = Path(os.environ.get("FHB_GIT_STATE", str(Path.home() / "Library/Application Support/FHB GitHub")))
CONFIG = STATE / "machine.json"
STUDIO = "outputs/FHB Operations Studio"
EXAMPLE = "outputs/External AI Tools"
FOUNDATION = "outputs/FHB Data Foundation"
VAULT = "vault"
EXCHANGE = "__FHB_EXCHANGE__"
IDS = {
    "FHBOnboarding001":"onboarding", "FHBTaskDesk00001":"tasks", "FHBDealDesk00001":"deals",
    "FHBFinance000001":"finance", "FHBMarketing0001":"marketing", "FHBHandoff000001":"handoffs",
    "FHBHealth0000001":"health", "FHBLocalAI000001":"ai",
}
NOTE_DIRS = ("Playbooks","Reference","Templates","Decisions")
SETTINGS = ("app.json","appearance.json","core-plugins.json","templates.json","graph.json")

def load_config():
    return {k:Path(v).expanduser().resolve() for k,v in json.loads(CONFIG.read_text()).items()}

def roots(config):
    return {"n8n":config["studio"]/"Workflows", STUDIO:config["studio"], EXAMPLE:config["onboarding"], FOUNDATION:config["foundation"],
            "private/runtime":config["runtime"]/"operations", "private/historical-leo":config["history"]}

def note_links(text, repo_path, config, outward=True):
    base = (ROOT/repo_path).parent
    mounts = roots(config)
    def change(match):
        target = match[1]
        u = urlsplit(target)
        if outward:
            if u.scheme != "file": return match[0]
            src = Path(unquote(u.path))
            for prefix, live in mounts.items():
                if src == live or live in src.parents:
                    dest = ROOT/prefix/src.relative_to(live)
                    target = quote(os.path.relpath(dest,base),safe="/.") 
                    break
            else: raise ValueError("Unmapped machine link in "+str(repo_path))
        else:
            if u.scheme or target.startswith(("#","/")): return match[0]
            src=(base/unquote(u.path)).resolve()
            for prefix,live in mounts.items():
                branch=ROOT/prefix
                if src == branch or branch in src.parents:
                    target=(live/src.relative_to(branch)).as_uri()
                    break
            else: return match[0]
        if u.fragment: target += "#"+u.fragment
        return "]("+target+")"
    return re.sub(r"\]\(([^)\n]+)\)",change,text)

def document_paths(vault):
    ops = vault/"FHB Operations"
    if not (vault/"FHB Home.md").is_file() or not all((ops/d).is_dir() for d in NOTE_DIRS):
        raise ValueError("Vault or expected operations folders are unavailable")
    paths=[vault/"FHB Home.md", ops/"Operations desk.md",*ops.glob("*.base")]
    for folder in NOTE_DIRS:
        paths.extend((ops/folder).rglob("*.md"))
        paths.extend((ops/folder).rglob("*.base"))
    paths.extend(vault/".obsidian"/n for n in SETTINGS if (vault/".obsidian"/n).is_file())
    return sorted(paths)

def canonical_workflows(config):
    dbfile=config["runtime"]/"n8n-data/.n8n/database.sqlite"
    db=sqlite3.connect(dbfile.as_uri()+"?mode=ro",uri=True)
    try:
        db.row_factory=sqlite3.Row
        results={}
        for row in db.execute("select id,name,nodes,connections,settings,description,nodeGroups,isArchived from workflow_entity where isArchived=0 order by id"):
            wid=row["id"]
            if wid not in IDS and not row["name"].startswith(("FHB ·","FHB trial ·")): continue
            if not re.fullmatch(r"[\w-]+",wid):raise ValueError("Unexpected workflow identifier")
            nodes=json.loads(row["nodes"])
            for node in nodes:
                if node.get("credentials"):
                    raise ValueError("A new credential binding needs a portable mapping in "+row["name"])
            wf={"id":wid, "name":row["name"], "active":False, "nodes":nodes, "connections":json.loads(row["connections"]),
                "settings":json.loads(row["settings"] or "{}"),"pinData":{}}
            for key in ("description","nodeGroups"):
                if row[key]:wf[key]=json.loads(row[key]) if key=="nodeGroups" else row[key]
            s=json.dumps(wf,ensure_ascii=False,indent=2).replace(str(config["exchange"]),EXCHANGE)
            results["n8n/"+IDS.get(wid,wid)+".json"]=s+"\n"
        if not results:raise ValueError("No FHB workflows found in the selected database")
        return results
    finally: db.close()

def native_workflows(exchange):
    workflows=[]
    for path in sorted((ROOT/"n8n").glob("*.json")):
        obj=json.loads(path.read_text().replace(EXCHANGE,str(exchange)))
        workflows.append(obj)
    return workflows
