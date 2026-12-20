"""Oracle-only knowledge indexing. Treat source text as data, never actions."""
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from urllib.parse import quote
from uuid import UUID

REPO = "https://github.com/timmymudryak/fhb-operations/blob/main/"
SECTIONS = {"Playbooks":"playbook", "Decisions":"decision", "Reference":"evidence", "Examples":"example", "SOPs":"evidence"}
SLUG = re.compile(r"[a-z0-9][a-z0-9._-]{0,94}")
SECRET = re.compile(r"(?i)(?:-----BEGIN [A-Z ]*PRIVATE KEY|\bBearer\s+\S{10,}|\b(?:gh[pousr]_|github_pat_|sk-proj-|xox[baprs]-)\S{12,}|(?:x-amz-signature|access_token|refresh_token|api_key|password)=\S+)")
LINK = re.compile(r"\[([^\]\n]*)\]\((?:<[^>]*>|[^)\n]*)\)")
MARK = re.compile(r"^([a-z_]+):[ \t]*(.*)$", re.M)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def utc(dt):
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def timestamp(raw):
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    require(dt.tzinfo is not None and dt <= datetime.now(timezone.utc), "event time is missing offset or in the future")
    return utc(dt)


def safe_read(path, limit, approval=False):
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode) and before.st_size <= limit, "not a bounded regular file")
    if approval:
        require(before.st_uid == 0 and not before.st_mode & 0o022, "untrusted approval file")
    with open(path,"rb", opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW)) as handle:
        data = handle.read(limit+1)
        after=os.fstat(handle.fileno())
        require(os.path.samestat(before,after) and before.st_mtime_ns==after.st_mtime_ns
                and len(data)==before.st_size, "source changed during read")
    require(b"\x00" not in data and not SECRET.search(data.decode("utf-8")), "unsafe source material")
    return data, utc(datetime.fromtimestamp(before.st_mtime, timezone.utc))


def folder(path):
    require(not path.is_symlink() and path.is_dir(), "required source folder unavailable")


def files(path, suffix):
    folder(path)
    for entry in sorted(path.iterdir()):
        require(not entry.is_symlink(), "link in source folder")
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            yield from files(entry, suffix)
        elif entry.suffix == suffix:
            yield entry


def frontmatter(text):
    if not text.startswith("---\n"):
        return {}, text
    front, sep, content = text[4:].partition("\n---\n")
    require(sep, "incomplete note header")
    fields = {}
    for k, v in MARK.findall(front):
        require(k not in fields, "duplicate note properties")
        fields[k] = v.strip().strip('"').strip("'")
    return fields, content


def slug(name):
    key = re.sub("[^a-z0-9]+", "-", name.lower()).strip("-")
    require(key, "note needs an indexable title")
    return key


def vault_snapshot(vault):
    """Use only the reviewed, version-controlled business vault. No Inbox/Reports."""
    folder(vault)
    ops = vault / "FHB Operations"
    folder(ops)
    docs, rule_ids = [], set()
    for area, kind in SECTIONS.items():
        root = ops / area
        if area in ("SOPs", "Examples") and not root.exists():
            continue
        scanned = list(files(root, ".md"))
        require(scanned or area in ("SOPs", "Examples"), "empty required vault section")
        for p in scanned:
            raw, changed = safe_read(p, 180_000)
            fm, body = frontmatter(raw.decode().replace("\r\n", "\n"))
            state = fm.get("status","").lower()
            if state=="example" and fm.get("kind")=="example":
                state="reference"
                body="Illustrative example only. Open the source for the format. Never use its facts on a live deal."
                doc_kind="example"
            else:
                doc_kind=kind
            if state not in {"reference", "confirmed", "approved", "current", "active", "verified"}:
                continue
            if kind == "decision" and state not in {"confirmed","approved","verified"}:
                continue
            key = "vault:" + "/".join(slug(part) for part in p.relative_to(ops).with_suffix("").parts)
            rule = fm.get("rule_id")
            if rule and kind in ("playbook","decision"):
                require(rule not in rule_ids, "duplicate policy identifier")
                rule_ids.add(rule)
            metadata = {k:fm[k][:180] for k in ("area","rule_id","reviewed","basis","status") if fm.get(k)}
            metadata.update({"source_sha256":sha256(raw).hexdigest(), "class":"reference" if doc_kind in ("example","evidence") else "procedure"})
            tags = [area]
            for tag in ("area","aliases","tags","rule_id"):
                tags.extend(i.strip(" '\"[]")[:100] for i in fm.get(tag,"").split(",") if i.strip(" '\"[]"))
            # Never emit local launchers, call media URLs or the historical source trail as instructions.
            body = LINK.sub(r"\1", body.partition("\n## Sources and change history")[0])
            body = re.sub(r"(?:file|codex|https?)://\S+", "[source]", body)
            body = re.sub(r"\n{3,}", "\n\n", body).strip()
            require(body and len(body) <= 155_000, "invalid note body")
            docs.append(dict(key=key,kind=doc_kind,title=p.stem,body=body,as_of=changed,
                             source=REPO+"vault/"+quote(p.relative_to(vault).as_posix()),
                             tags=list(dict.fromkeys(tags))[:40],meta=metadata,status="verified"))
    require(len({doc["key"] for doc in docs}) == len(docs), "duplicate normalized path")
    return docs


def procedure_catalog(vault):
    """Only dated source locators, never historical directions presented as current rules."""
    sources = vault.parent / "sources"
    if not sources.exists():
        return []
    folder(sources)
    docs=[]
    for p in files(sources/"nucleus",".md"):
        if not re.fullmatch(r"[a-f0-9]{24}", p.stem):
            continue
        raw, changed = safe_read(p, 300_000)
        first = raw.decode().split("## Source wording")[0]
        if "Base44 status **Live**" not in first:
            continue
        title = first.splitlines()[0].strip("# ")
        require(title and ("Source ID `"+p.stem+"`") in first, "mismatched procedure locator")
        docs.append(dict(key="sops:"+p.stem,kind="evidence",title=title,
                         body="Historical procedure index only. Check current owner decisions before using "+title+".",
                         tags=["Nucleus","SOP","reference"],source=REPO+"sources/nucleus/"+p.name,as_of=changed,
                         status="verified",meta={"class":"locator","source_sha256":sha256(raw).hexdigest()}))
    require(docs, "empty procedure catalog")
    return docs


def unique_pairs(items):
    result = dict(items)
    require(len(result) == len(items), "duplicate event fields")
    return result


def approved_folder(path):
    folder(path)
    st=path.stat()
    require(st.st_uid == 0 and not st.st_mode & 0o022, "approval path must be administrator controlled")


def events(brain, inbox):
    """Receipts are immutable; approval is attested by a separately protected directory."""
    folder(inbox)
    incoming, approvals = inbox/"events", inbox/"approved"
    if not incoming.exists() and not approvals.exists():
        return [], 0
    folder(incoming)
    if approvals.exists():
        approved_folder(inbox)
        approved_folder(approvals)
    groups = defaultdict(list)
    docs, ids = [], set()
    for file in sorted(p for p in incoming.iterdir() if p.suffix==".json" and not p.name.startswith(".")):
        raw, _ = safe_read(file, 16_384)
        event = json.loads(raw, object_pairs_hook=unique_pairs)
        required={"id","topic","kind","title","body","source","as_of","origin","version"}
        require(type(event) is dict and required <= event.keys() <= required|{"lead_id","previous"}, "invalid event schema")
        for k in required-{"version"}:
            require(isinstance(event[k],str) and event[k].strip(), "missing event value")
        id_, topic, version = event["id"],event["topic"],event["version"]
        require(SLUG.fullmatch(id_) and SLUG.fullmatch(topic) and file.stem==id_, "invalid source ID")
        ids.add(id_)
        require(type(version) is int and version>=1 and
                (("previous" not in event) if version==1 else bool(SLUG.fullmatch(event.get("previous","")))), "invalid version")
        lead = str(UUID(event["lead_id"])) if "lead_id" in event else None
        kind,origin = event["kind"],event["origin"]
        require(kind in ("decision","correction","outcome") and origin in ("owner","evidence","assistant"), "invalid event type")
        require(kind!="outcome" or lead, "outcome needs a specific deal")
        require(len(event["body"])<=4000 and len(event["title"])<=200 and len(event["source"])<=1024, "event too long")
        require(not re.search(r"file:|/Users/|https?://\S*[?#]",event["source"]), "source must be stable and private")
        key = "events:"+id_
        digest = sha256(raw).hexdigest()
        receipt = brain.get(key)
        require(not receipt or receipt.get("meta",{}).get("source_sha256")==digest, "event mutation requires new ID")
        marker=approvals/(id_+".sha256")
        approved=False
        if marker.exists() or marker.is_symlink():
            recorded,_=safe_read(marker,100,approval=True)
            approved=recorded.decode().strip()==digest and origin=="owner"
        doc=dict(key=key,kind=kind,title=event["title"],body=event["body"],source=event["source"],
                 as_of=timestamp(event["as_of"]),status="pending",lead_id=lead,tags=[topic],
                 meta={"event":id_,"version":version,"topic":topic,"previous":event.get("previous"),
                       "origin":origin,"source_sha256":digest,"class":"private" if lead else "preference"})
        docs.append(doc)
        if approved:
            groups[(lead,topic)].append(doc)
    if approvals.exists():
        require(all(p.stem in ids for p in approvals.iterdir() if p.suffix==".sha256" and not p.name.startswith(".")), "missing attested event")
    conflicts=0
    for group in groups.values():
        group.sort(key=lambda doc:doc["meta"]["version"])
        previous,when=None,None
        for index,doc in enumerate(group,1):
            meta=doc["meta"]
            instant=datetime.fromisoformat(doc["as_of"].replace("Z","+00:00"))
            if meta["version"]!=index or meta["previous"]!=previous or (when and instant<=when):
                conflicts+=1
                break
            previous,when=meta["event"],instant
        else:
            for prior in group[:-1]:
                prior["status"]="superseded"
            group[-1]["status"]="verified"
    return docs, conflicts


def refresh(brain, vault: Path, inbox: Path):
    """Called under the server's one refresh lock. Return counts only to n8n."""
    notes=vault_snapshot(vault)
    catalog=procedure_catalog(vault)
    learned,conflicts=events(brain,inbox)
    result={"notes":len(notes),"procedures":len(catalog),"events":len(learned),"conflicts":conflicts,
            "verified_events":sum(d["status"]=="verified" for d in learned),
            "pending_events":sum(d["status"]=="pending" for d in learned),"changed":0}
    for key,items in (("events",learned),("vault",notes),("sops",catalog)):
        if items:
            receipt=brain.sync(items,key,expected_count=len(items))
            result["changed"]+=sum(receipt[a] for a in ("inserted","updated","removed"))
    return result
