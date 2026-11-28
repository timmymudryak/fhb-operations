"""Publish the Nucleus knowledge library into the owner's Obsidian vault."""
import argparse
from collections import Counter, defaultdict
from html.parser import HTMLParser
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from urllib.parse import quote, urlsplit


class Markdown(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.links = []
        self.hidden = 0
        self.lists = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "iframe", "object"):
            self.hidden += 1
            return
        if self.hidden:
            return
        if tag in ("ol", "ul"):
            self.lists.append(0 if tag == "ol" else None)
        if tag == "li":
            number = self.lists[-1] if self.lists else None
            if number is not None:
                self.lists[-1] += 1
            self.parts.append("\n" + "  " * max(0, len(self.lists)-1) + ("- " if number is None else str(number+1)+". "))
        elif tag in ("p", "div", "br", "tr"):
            self.parts.append("\n")
        elif re.fullmatch(r"h[1-6]", tag):
            self.parts.append("\n\n" + "#" * min(6, int(tag[1])+1) + " ")
        elif tag in ("b", "strong"):
            self.parts.append("**")
        elif tag in ("i", "em"):
            self.parts.append("*")
        elif tag in ("td", "th"):
            self.parts.append(" | ")
        elif tag == "a":
            href = dict(attrs).get("href", "")
            allow = urlsplit(href).scheme in ("https", "http", "mailto")
            self.links.append(href if allow else "")
            if allow:
                self.parts.append("[")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "iframe", "object"):
            self.hidden = max(0, self.hidden-1)
            return
        if self.hidden:
            return
        if tag in ("b", "strong"):
            self.parts.append("**")
        elif tag in ("i", "em"):
            self.parts.append("*")
        elif tag == "a" and self.links:
            href = self.links.pop()
            if href:
                self.parts.append("](<" + href.replace(">", "%3E") + ">)")
        elif tag in ("ul", "ol") and self.lists:
            self.lists.pop()
            self.parts.append("\n")
        elif tag in ("p", "div", "li") or re.fullmatch(r"h[1-6]", tag):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def text(raw):
    if not raw:
        return ""
    doc = Markdown()
    doc.feed(raw)
    doc.close()
    return re.sub(r"\n{3,}", "\n\n", "".join(doc.parts)).strip()


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def atomic(file, body):
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=file.parent, delete=False) as tmp:
        tmp.write(body)
    os.replace(tmp.name, file)


def slug(name):
    return re.sub(r"[^\w -]", "", name or "Untitled").strip()[:100] or "Untitled"


def read(db, name):
    return [json.loads(row[0]) for row in db.execute("SELECT body FROM records WHERE entity=? ORDER BY id", (name,))]


def grouped(rows):
    result = defaultdict(list)
    for row in rows:
        result[row["document_id"]].append(row)
    return result


def pages(db, origin, sources=None, original=None):
    docs = read(db, "Document")
    sections, snippets, history = (grouped(read(db, key)) for key in ("ScriptSection", "Snippet", "ChangeLog"))
    original=original or {}
    positions={r["id"]:i for table in ("script_sections","snippets") for i,r in enumerate(original.get(table,[]))}
    index = defaultdict(list)
    counts = Counter()
    result = {}
    evidence_base = "https://github.com/timmymudryak/fhb-operations/blob/main/sources/"
    guidance = defaultdict(list)
    if sources and (sources / "sop-passage-review.json").is_file():
        for entry in json.loads((sources / "sop-passage-review.json").read_text()):
            guidance[entry["id"]].append(entry)
    for d in docs:
        key = d["id"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", key):
            raise ValueError("Invalid document ID")
        title = d["title"].strip()
        path = "Procedures/" + slug(title) + " " + key + ".md"
        group = d.get("department") or "Shared"
        status = d.get("status") or "Unspecified"
        counts[status] += 1
        index[(status, group)].append((title, path))
        local = origin + "/doc/" + quote(key)
        body = ["# " + title, "", " · ".join(filter(None, (status, group, d.get("category"), d.get("doc_type")))),
                "", "[Open in Nucleus](" + local + ")", "", "Record `" + key + "` · Version " + str(d.get("version") or 1)
                + " · Source updated " + str(d.get("updated_date") or "unspecified"), ""]
        if d.get("last_reviewed"):
            body.extend(["Last reviewed " + d["last_reviewed"], ""])
        if sources and (sources / "nucleus" / (key + ".md")).exists():
            reference = (sources / "nucleus" / (key + ".md")).read_text()
            original = re.search(r"\[Formatted Google Doc\]\((https://docs\.google\.com/[^)]+)\)", reference)
            links = ["[Versioned source](" + evidence_base + "nucleus/" + key + ".md)"]
            if original:
                links.append("[Formatted Google Doc](" + original[1] + ")")
            body.extend([" · ".join(links), ""])
        if guidance[key]:
            body += ["## Current operating instructions", ""]
            for entry in guidance[key]:
                body += ["- " + entry["handling"] + " [Source passage](" + evidence_base + "nucleus/" + key + ".md#L" + str(entry["lines"][0]) + ")"]
            body += [""]
        if d.get("summary"):
            body.extend([text(d["summary"]), ""])
        if d.get("body"):
            body += [text(d["body"]), ""]
        if d.get("video_url") and urlsplit(d["video_url"]).scheme == "https":
            body.extend(["[Source training video](<" + d["video_url"] + ">)", ""])
        for section in sorted(sections[key], key=lambda x: (x.get("section_order") or 0,positions.get(x["id"],len(positions)),x["id"])):
            body += ["## " + (section.get("section_label") or "Script section"), ""]
            if section.get("purpose"):
                body += [text(section["purpose"]), ""]
            body += [text(section.get("body")), ""]
            if section.get("video_url") and urlsplit(section["video_url"]).scheme == "https":
                body += ["[Section video](<" + section["video_url"] + ">)", ""]
        if snippets[key]:
            body += ["## Snippets", ""]
            for item in sorted(snippets[key], key=lambda x: (x.get("order") or 0,positions.get(x["id"],len(positions)),x["id"])):
                body += ["### " + (item.get("label") or "Snippet"), "", text(item.get("body")), ""]
        if history[key]:
            body += ["## Source change history", ""]
            for item in sorted(history[key], key=lambda x: x.get("created_date") or "", reverse=True):
                body.append("- " + " · ".join(str(val) for val in (item.get("created_date"), item.get("action"), item.get("user_name"), text(item.get("details"))) if val))
        result[path] = "\n".join(body).strip() + "\n"
    landing = ["# Nucleus knowledge library", "",
               " · ".join(f"{counts[k]} {k.lower()}" for k in ("Live", "Draft", "Archived")), "",
               "Choose a procedure to read the instructions, script sections, snippets and source history. Open its Nucleus record to edit or review it.", ""]
    for status in ("Live", "Draft", "Archived", *sorted(set(counts) - {"Live", "Draft", "Archived"})):
        for (s, group), links in sorted(index.items()):
            if s != status:
                continue
            landing += ["## " + status + " · " + group, ""]
            for title, path in sorted(links):
                landing.append("- [" + title.replace("[", "(").replace("]", ")") + "](" + quote(path) + ")")
            landing.append("")
    known = {d["id"] for d in docs}
    unlinked = [(kind, item) for kind, group in (("Script section", sections), ("Snippet", snippets))
                for parent, items in group.items() if parent not in known for item in items]
    if unlinked:
        archived = ["# Fragments without a source procedure", "",
                    "These records have no matching parent document in the production export. Approval and current use need independent evidence.", ""]
        parents=defaultdict(list)
        for kind,item in unlinked:
            parents[item.get("document_id")].append((kind,item))
        for parent, parts in sorted(parents.items(),key=lambda pair:str(pair[0])):
            names=sorted({h["document_title"] for h in history[parent] if h.get("document_title")})
            archived += ["## " + (" / ".join(names) if names else "Unidentified source procedure"),"",
                         "Original document ID `" + str(parent) + "`. "
                         + ("The retained source change history records the title." if names else "The retained history provides no title."),""]
            for kind,item in sorted(parts,key=lambda pair:(pair[1].get("order") or 0,pair[1]["id"])):
                archived += ["### " + (item.get("label") or item.get("section_label") or kind), "",
                             kind + " " + item["id"], "", text(item.get("body")), ""]
        result["Fragments without a source procedure.md"] = "\n".join(archived)
        landing += ["[Review " + str(len(unlinked)) + " fragments without a source procedure](Fragments%20without%20a%20source%20procedure.md)", ""]
    landing += ["[Playbook evidence map](" + evidence_base + "playbook-evidence.md) · [Knowledge-base sections](" + evidence_base + "knowledge-base.md) · [Leo project conversations](" + evidence_base + "chats.md)", ""]
    result["Nucleus knowledge library.md"] = "\n".join(landing)
    return result, counts


def sync(system, dest, origin, sources=None):
    if dest.is_symlink():
        raise ValueError("Choose a local directory")
    manifest = dest / ".nucleus-sync.json"
    hashes = json.loads(manifest.read_text()) if manifest.is_file() else {}
    original=system/"source-archive/drive-nightly-20261128.json"
    with sqlite3.connect((system / "nucleus.sqlite").as_uri() + "?mode=ro", uri=True) as db:
        db.execute("BEGIN")
        output, counts = pages(db, origin, sources,json.loads(original.read_text()) if original.is_file() else {})
    conflicts, saved, retired = [], 0, 0
    for name, body in output.items():
        path = dest / name
        new = digest(body)
        if path.exists():
            observed = digest(path.read_text())
            if observed == new:
                hashes[name] = new
                continue
            if observed != hashes.get(name):
                atomic(dest / "Source versions to review" / name, body)
                conflicts.append(name)
                continue
        atomic(path, body)
        hashes[name] = new
        saved += 1
    for name in set(hashes) - set(output):
        if Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("Unexpected mirror entry")
        old = dest / name
        if old.exists():
            archive = dest / "Retired from Nucleus" / name
            if archive.exists():
                archive = archive.with_name(archive.stem + " " + digest(old.read_text())[:12] + ".md")
            archive.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            old.replace(archive)
            retired += 1
        del hashes[name]
    atomic(manifest, json.dumps(hashes, sort_keys=True))
    return {"count": sum(counts.values()), "status": dict(counts), "saved": saved,
            "retired": retired, "conflicts": conflicts}


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("system", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--origin", default="http://127.0.0.1:5797")
    parser.add_argument("--sources", type=Path, default=Path(__file__).resolve().parents[1] / "sources")
    args = parser.parse_args()
    print(json.dumps(sync(args.system.resolve(), args.destination, args.origin, args.sources), indent=2))
