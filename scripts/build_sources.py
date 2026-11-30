"""Publish the cross-reference index from reviewed exports and private chat metadata."""
import argparse
import collections
import csv
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import quote
from layout import ROOT

def sha(blob):return hashlib.sha256(blob).hexdigest()
def put(path,body):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(body.rstrip()+"\n")
def escaped(s):return str(s).replace("|","\\|").replace("\n"," ").strip()
def slug(s):return re.sub(r"[^a-z0-9 -]","",s.lower()).replace(" ","-")
def linked(label,path):return "["+escaped(label)+"]("+quote(str(path),safe="/:#-")+")"
def file_rows(path):
    with path.open(encoding="utf-8-sig",newline="") as f:
        records=list(csv.DictReader(f))
    by={r["id"]:r for r in records}
    if len(by)!=len(records):raise ValueError("Duplicate source record IDs")
    return by

def write_chat_index(out,chats):
    rows=["# Leo chat coverage","","Project membership and the working-folder match are recorded separately. Counts cover recoverable user messages and assistant replies. Tool calls, internal instructions, and the bodies of private conversations stay out of this index.","",
          "| Source chat | Scope | User / assistant | Read through (UTC) |","| --- | --- | --- |"]
    roster=[]
    for t in chats:
        direct=bool(t["project"])
        # Minimize personal information from adjacent chats that shared the working folder.
        personal=not direct and bool(re.search("passport|CDL|CLT to PDX|government job|US legal ad spend|Locate this|career earnings|Google Voice",t["title"],re.I))
        label="Adjacent chat outside FHB procedures" if personal else t["title"]
        scope="Leo project" if direct else "Related working folder"
        if t["archived"]:scope+=" · archived"
        dest=("https://chatgpt.com/c/" if t["kind"]=="chatgpt" else "codex://threads/")+t["id"]
        rows.append("| "+linked(label,dest)+" | "+scope+" | "+str(t["counts"]["user"])+" / "+str(t["counts"]["assistant"])+" | "+str(t["last"] or "")[:19]+" |")
        roster.append(dict(id=t["id"],title=label,kind=t["kind"],scope=scope,messages=t["counts"],first=t["first"],last=t["last"],prompted_replies=t.get("promptedReplies",0),conversation_fingerprint=t["sha256"],topics=[] if personal else sorted(t["hits"],key=t["hits"].get,reverse=True)[:5]))
    put(out/"chats.md","\n".join(rows));put(out/"chat-index.json",json.dumps(roster,ensure_ascii=False,indent=2))

def main():
    import sys
    ap=argparse.ArgumentParser(description=__doc__)
    if sys.argv[1:2]==["chats"]:
        ap.add_argument("chat_review",type=Path)
        args=ap.parse_args(sys.argv[2:])
        write_chat_index(ROOT/"sources",json.loads(args.chat_review.read_text()))
        return
    for name in ("library","exports","previous","kb","kb-copy","chats","drive"):ap.add_argument("--"+name,required=True,type=Path)
    ap.add_argument("--date",required=True);args=ap.parse_args()
    out=ROOT/"sources";inventory=json.loads((args.library/"Inventory.json").read_text())
    docs={r["id"]:r for r in inventory}
    drive={r["id"]:r for r in json.loads(args.drive.read_text())}
    checks={};tables={}
    for name in ("Document","ScriptSection","Snippet"):
        original=file_rows(args.previous/(name+"_export.csv"));current=file_rows(args.exports/(name+"_export.csv"))
        if original!=current:raise ValueError(name+" changed; review the changed records before rebuilding the source library.")
        tables[name]=current
        checks[name]={"records":len(current),"sha256_by_record_id":sha(json.dumps(current,sort_keys=True,ensure_ascii=False).encode()),"identical_fields_to_saved_export":True}
    if set(docs)!=set(tables["Document"]):raise ValueError("Export and SOP inventory differ")
    orphan=[r for r in tables["Snippet"].values() if r["document_id"] not in docs]
    rules=json.loads((out/"rules.json").read_text())
    title_to={r["title"]:r for r in inventory}
    sop_path=lambda r:"nucleus/"+r["id"]+".md"
    index=["# Nucleus SOP library","",f"Production records checked {args.date}. Each entry retains its Base44 status. The 35 orphan snippets have separate historical status. The Google Doc links open the original formatted copies.","","| Procedure | Base44 status | Department |","| --- | --- | --- |"]
    for row in inventory:
        title=row["title"];docid=row["google_doc"].split("/d/")[1].split("/")[0]
        md=drive.get(docid,{})
        if md.get("title")!=title or not md.get("modified"):raise ValueError("Drive document mismatch: "+title)
        source=args.library/row["text_file"];raw=source.read_text()
        # Preserve procedure wording. Embedded media, document share tokens and example logins remain in the permissioned original.
        body=raw.split("Verified against current Base44 data:",1)[-1].split("\n",1)[1].strip()
        body=re.sub(r"https?://[^\s<>]+","[linked resource in original]",body)
        body=re.sub(r"(?im)^.*(?:\bpassword\s*[:=]|\bpasscode\s*[:=]|\blogin\s*[:=]|\b(?:routing|account) (?:no\.?|number)\s*[:=]\s*\d).*$","[Access detail in original]",body)
        related=[r[0] for r in rules if title in r[2].split("|")]
        prologue=[f"# {title}","",f"Base44 status **{row['status']}** · {row['department']} · {row['category']}", "",
                  f"Source ID `{row['id']}` · Source updated {row['source_updated']} · Original matched on {args.date}. [Formatted Google Doc]({row['google_doc']})",""]
        if related:prologue.extend(["Used by "+", ".join(linked(n,"../../vault/FHB Operations/Playbooks/"+n+".md") for n in related)+".",""])
        if re.search(r"Monday\.com|PandaDoc|smrtPhone|Quo",title,re.I):prologue.extend(["**Historical tool instructions.** Tim confirmed current tasks, communications and signatures live in Leo.",""])
        if title=="Buyer Negotiation Script":prologue.extend(["**Current owner decision.** FHB markets dispositions without ARV, repair costs or asking price. The asking and buy-now passages below are historical source wording. [See the decision](../../vault/FHB%20Operations/Decisions/Buyer%20marketing%20terms.md).",""])
        put(out/sop_path(row),"\n".join(prologue)+"\n## Source wording\n\n"+body)
        index.append("| "+linked(title,sop_path(row))+" | "+row["status"]+" | "+row["department"]+" |")
    put(out/"nucleus.md","\n".join(index))
    legacy=next(args.library.glob("Unlinked legacy script snippets*.txt"))
    put(out/"nucleus/unlinked-snippets.md","# Unlinked script fragments\n\nHistorical source only. The parent records could not be verified.\n\n"+re.sub(r"https?://\S+","[linked resource in original]",legacy.read_text()))
    facts={"checked":args.date,"Base44_app_id":"6a7f5a6b95b90543b4033903","tables":checks,
           "document_statuses":dict(collections.Counter(r["status"] for r in inventory)),
           "orphan_snippets":len(orphan),"orphan_parent_ids":len({r["document_id"] for r in orphan}),
           "drive_originals_title_and_id_checked":len(drive),"latest_drive_modification":max(r["modified"] for r in drive.values())}
    put(out/"nucleus-verification.json",json.dumps(facts,indent=2))
    kb=args.kb.read_text();lines=kb.splitlines();heads=[(i+1,re.match(r"## (\d+)\. (.+)",s)) for i,s in enumerate(lines) if re.match(r"## \d+\. ",s)]
    context=["Operator roles, ownership, brands and exit structures.","Audience, tone, document style and operating preferences.","September deal and system snapshots; case-specific status requires fresh evidence.","Historical business context and changes in tool ownership.","Twelve recurring procedures, including intake, settlement review, disposition and bookkeeping.","Confirmed business decisions and scope-specific exclusions.","Team, partner and historical case identities; verify role at the time of use.","Document and evidence locations as of the transfer.","Historical system map; later instructions move operational work to Leo.","Owner decisions; apply subsequent corrections and preserve the original date.","Repeated operating priorities.","Uncertainty boundaries for deal terms, law, factual status and authority.","Dated open loops; recheck their current owners and state.","Compact transfer summary; cross-check with the underlying section and later decisions."]
    kb_lines=["# FHB knowledge base","","Tim’s September 24, 2026 transfer. The labels Confirmed, From chat, Unverified and Possibly outdated belong to the original material. The later Leo handoff contains a second copy.","","| Section | Original lines | Source content |","| --- | --- | --- |"]
    if len(heads)!=len(context):raise ValueError("Knowledge base headings changed")
    for ix,(start,m) in enumerate(heads):
        end=heads[ix+1][0]-1 if ix+1<len(heads) else len(lines)
        kb_lines.append(f"| {m[1]}. {escaped(m[2])} | {start}–{end} | {context[ix]} |")
    if args.kb.read_bytes()!=args.kb_copy.read_bytes():raise ValueError("Original knowledge base and handoff copy differ")
    kb_lines.extend(["","Both source copies matched SHA-256 `"+sha(args.kb.read_bytes())+"`.","",
        "## Operating excerpts","",
        "Selected business sections below preserve the original wording and dates. Earlier tool assignments are historical. Current private deal histories and personal information stay in the original transfer.",""])
    for start,end in [(24,25),(42,70),(316,324),(331,338),(342,345)]:
        kb_lines.extend([f"### Lines {start}–{end}","",*lines[start-1:end],""])
    put(out/"knowledge-base.md","\n".join(kb_lines))
    chats=json.loads(args.chats.read_text())
    write_chat_index(out,chats)
    chatby={r["title"]:r for r in chats}
    cross=["# Playbook evidence","","Each entry identifies the source families used for its current operating rule. A draft or archived SOP supplies historical context. Tim’s later confirmed instruction governs the present process.",""]
    for name,flow,st,sections,ct,rule in rules:
        row=["## "+name,"",rule,"",linked("Open playbook","../vault/FHB Operations/Playbooks/"+name+".md")+" · "+linked("Internal handoff workflow" if name == "Intake and underwriting" else "n8n definition","../n8n/"+flow+".json"),"",
             "Nucleus · "+", ".join(linked(t,sop_path(title_to[t])) for t in st.split("|")),"",
             "Transfer · "+linked("Sections "+sections,"knowledge-base.md"),""]
        references=[]
        for chat in ct.split("|"):
            t=chatby[chat];references.append(linked(chat,("https://chatgpt.com/c/" if t["kind"]=="chatgpt" else "codex://threads/")+t["id"]))
        row+=["Chat evidence · "+", ".join(references),""]
        cross.extend(row)
    put(out/"playbook-evidence.md","\n".join(cross));print(len(inventory),"SOPs;",len(chats),"chats;",len(rules),"playbooks")
if __name__=="__main__":main()
