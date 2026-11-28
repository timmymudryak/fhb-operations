"""Compare the wording of each linked formatted Google Doc with the matching dated Nucleus procedure."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import unicodedata
from xml.etree import ElementTree
from zipfile import ZipFile

from knowledge import atomic
from migrate_assets import sha


class Paragraphs(HTMLParser):
    blocks = {"p","div","li","br","h1","h2","h3","h4","h5","h6","tr","td","th","blockquote","hr"}
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts=[]
        self.hidden=0

    def handle_starttag(self,tag,attrs):
        if tag in ("style","script"):
            self.hidden+=1
        if tag=="button":
            self.parts.append(" ")
        if tag in self.blocks:
            self.parts.append("\n")

    def handle_endtag(self,tag):
        if tag in ("style","script"):
            self.hidden=max(0,self.hidden-1)
        if tag=="button":
            self.parts.append(" ")
        if tag in self.blocks:
            self.parts.append("\n")

    def handle_data(self,data):
        if not self.hidden:
            self.parts.append(data)


def normalized(value):
    plain=unicodedata.normalize("NFKC",value or "").casefold().replace("\u200b","")
    return " ".join(re.findall(r"[^\W_]+",plain,flags=re.UNICODE))


def paragraphs(value):
    parser=Paragraphs()
    parser.feed(str(value or ""))
    parser.close()
    return [line for line in (" ".join(x.split()) for x in "".join(parser.parts).splitlines()) if normalized(line)]


def document_text(file):
    ns="{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with ZipFile(file) as archive:
        if archive.testzip():
            raise ValueError("Damaged formatted source")
        document=ElementTree.fromstring(archive.read("word/document.xml"))
        lines=[]
        for p in document.iter(ns+"p"):
            words=[(n.text or "") if n.tag==ns+"t" else " " for n in p.iter() if n.tag in (ns+"t",ns+"br",ns+"tab")]
            line="".join(words).strip()
            if line:lines.append(line)
        return lines,len([s for s in archive.namelist() if s.startswith("word/media/") and not s.endswith("/")])


def compare(system, source):
    root=system/"source-archive/formatted-procedures"
    index=json.loads((root/"current.json").read_text())
    original=json.loads(source.read_text())
    cats=defaultdict(list)
    for key,field in (("script_sections","section_label"),("snippets","label")):
        for r in original[key]:
            cats[r["document_id"]].append((key,r["id"],r.get(field,""),r.get("body","")))
    retained={f["record_id"]:f for f in index["files"]}
    current_ids={r["id"] for r in original["documents"]}
    if set(retained)!=current_ids or len(index["files"])!=len(current_ids):
        raise ValueError("The retained formatted copies do not uniquely cover the source documents")
    rows=[]
    for doc in original["documents"]:
        key=doc["id"]
        f=retained[key]
        file=root/f["path"]
        if file.stat().st_size!=f["bytes"] or sha(file)!=f["sha256"]:
            raise ValueError("A formatted copy differs from its archived binary")
        lines,embedded=document_text(file)
        full=" "+normalized(" ".join(lines))+" "
        fields=[("summary",key,"Summary",doc.get("summary")),("body",key,"Procedure body",doc.get("body")),*cats[key]]
        spans=[]
        for group,ident,label,body in fields:
            for line in paragraphs(body):
                words=normalized(line)
                spans.append({"field":group,"id":ident,"section":label,"text":line,"words":len(words.split()),
                              "present":" "+words+" " in full})
        missing=[s for s in spans if not s["present"]]
        rows.append({"record":key,"title":doc["title"],"file_id":f["id"],"category":doc.get("category"),"status":doc.get("status"),
                     "source_modified":doc.get("updated_date"),"formatted_modified":f["modified"],"formatted_bytes":f["bytes"],
                     "sha256":f["sha256"],"embedded_files":embedded,"paragraphs_in_copy":len(lines),
                     "spans":len(spans),"matched":len(spans)-len(missing),"source_words":sum(s["words"] for s in spans),
                     "missing":missing})
    return {"checked":datetime.now(timezone.utc).isoformat(),"source_exported":original["exported_at"],"source_sha256":sha(source),
            "files":len(rows),"title_matches":sum(normalized(retained[r["record"]]["title"])==normalized(r["title"]) for r in rows),
            "bytes":sum(r["formatted_bytes"] for r in rows),"embedded_files":sum(r["embedded_files"] for r in rows),
            "all_spans_present":sum(r["spans"]>0 and not r["missing"] for r in rows),"empty_source":sum(r["spans"]==0 for r in rows),
            "spans":sum(r["spans"] for r in rows),"matched":sum(r["matched"] for r in rows),
            "missing_by_field":dict(Counter(s["field"] for r in rows for s in r["missing"])),"procedures":rows}


def write_index(system,formatted,markdown):
    if formatted["source_sha256"] != markdown["sourceHash"]:
        raise ValueError("The two comparisons used different source snapshots")
    root=system/"source-archive"
    files={kind:{r["id"]:r for r in json.loads((root/folder/"current.json").read_text())["files"]}
           for kind,folder in (("word","formatted-procedures"),("markdown","drive-markdown"))}
    texts={row["record"]:row for row in markdown["results"]}
    records=[]
    for doc in formatted["procedures"]:
        text=texts.get(doc["record"],{})
        options=[]
        for kind,key,proof in (("word",doc["file_id"],doc["sha256"]),("markdown",text.get("drive_id"),text.get("drive_sha256"))):
            if not key:continue
            f=files[kind].get(key)
            if not f or proof!=f["sha256"]:
                raise ValueError("A source copy changed after the comparison")
            options.append({"format":kind,"file_id":key,"sha256":proof,"bytes":f["bytes"],"modified":f["modified"]})
        records.append({k:doc[k] for k in ("record","title","category","status")} | {"copies":options})
    records.sort(key=lambda r:(r["title"].casefold(),r["record"]))
    atomic(root/"procedure-source-index.json",json.dumps({"source_exported":formatted["source_exported"],"records":records},
                                                        ensure_ascii=False,sort_keys=True,indent=2)+"\n")


if __name__=="__main__":
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    for key in ("system","source","output"):
        ap.add_argument(key,type=Path)
    ap.add_argument("--markdown-audit",type=Path)
    args=ap.parse_args()
    result=compare(args.system,args.source)
    atomic(args.output,json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    if args.markdown_audit:
        write_index(args.system,result,json.loads(args.markdown_audit.read_text()))
    print(json.dumps({k:v for k,v in result.items() if k!="procedures"}))
