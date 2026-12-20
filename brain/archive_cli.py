"""Private single-deal browser. Never import this from the MCP service."""
import argparse
from collections import Counter
from contextlib import closing
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import uuid
import warnings

if __package__:
    from . import raw
    from .collector import scrub
else:
    import raw
    from collector import scrub

SOURCE = Path("/var/lib/fhb-brain/archive/raw/evidence.sqlite")
# The correlated lookup uses the native index. Do not materialize the entire latest view.
LATEST = """s.rowid=(SELECT rowid FROM seen n WHERE n.kind=s.kind AND n.rid=s.rid
            AND n.lead=s.lead ORDER BY n.captured DESC,n.rowid DESC LIMIT 1)"""
AUDIO = {"mp3", "wav", "m4a", "flac", "ogg"}
SIGNAL = re.compile(
    r"(?i)^\s*(?:cancel|end|quit|start)\s*[.!]?\s*$|\b(?:stop|stopall|unsubscribe|opt[ -]?out|"
    r"unstop|do not (?:text|call|contact)|don['’]?t (?:call|text|contact)|remove me)\b"
)


class Closed(Exception):
    """Messages for the terminal must never include source fields."""


def require(ok, msg="invalid data or source integrity failure"):
    if not ok:
        raise Closed(msg)


def private(folder):
    require(folder.resolve() == folder.absolute() and folder.is_dir()
            and folder.stat().st_uid == os.geteuid() and not folder.stat().st_mode & 0o077,
            "use an owner-only directory without symlinks")


def source(path):
    path = Path(path).absolute()
    private(path.parent)
    require(path.is_file() and not path.is_symlink() and path.stat().st_uid == os.geteuid())
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, isolation_level=None, timeout=4)
    db.row_factory = sqlite3.Row
    db.executescript("PRAGMA trusted_schema=OFF; PRAGMA query_only=ON; PRAGMA cache_size=-4096; BEGIN;")
    return db


def counts(db):
    by_type = {}
    for kind, n, unbound, copies in db.execute(f"""SELECT kind,count(*),sum(lead=''),sum(object_id!='')
                                                  FROM seen s WHERE {LATEST} GROUP BY kind"""):
        require(kind in raw.KINDS)
        by_type[kind] = dict(current=n, unbound=unbound, binary_references=copies)
    return {"by_kind": by_type, "unbound": sum(v["unbound"] for v in by_type.values()),
            "revisions": db.execute("SELECT count(*) FROM seen").fetchone()[0],
            "distinct_blobs": db.execute("SELECT count(*) FROM objects").fetchone()[0]}


def checked(r):
    require(r["kind"] in raw.KINDS and (not r["object_id"] or re.fullmatch("[0-9a-f]{64}", r["object_id"])))
    require(raw.sha(r["content"] + b"\n" + r["object_id"].encode()) == r["digest"])
    row = json.loads(r["content"])
    require(str(row["id"]) == r["rid"] and all(row.get(k) in (None, "", r["lead"])
            for k in ("lead_id", "leadId")))
    if r["kind"] == "lead":
        require(row["id"] == r["lead"])
    return row


def resolve(db, value):
    """Match current aliases in a single consistent read, even if the separate catalog lags."""
    require(isinstance(value, str) and 5 <= len(value) <= 180)
    q = value.strip()
    try:
        lid = str(uuid.UUID(q))
    except ValueError:
        lid = None
    if lid:
        require(db.execute("SELECT 1 FROM seen WHERE lead=? LIMIT 1", (lid,)).fetchone(), "no exact match")
        return lid
    phone = raw.tel(q) if re.fullmatch(r"[0-9+() .-]+", q) else None
    term = raw.normal(q)
    require(phone or (re.match(r"^[0-9]", term) and re.search("[a-z]", term)),
            "enter exact lead UUID, phone or numbered address")
    kinds = ("lead", "profile", "contact", "call", "message") if phone else ("lead",)
    sql = "SELECT s.* FROM seen s WHERE s.lead<>'' AND kind IN (" + ",".join("?" * len(kinds)) + ") AND " + LATEST
    found = None
    for r in db.execute(sql, kinds):
        row = checked(r)
        if phone:
            profile = row.get("_profile") or row
            phones = [profile.get("phone"), row.get("phone")]
            phones += [p.get("e164") for p in profile.get("phones") or [] if isinstance(p, dict)
                       and not p.get("bad_at") and not p.get("badAt")]
            if r["kind"] in ("message", "call") and row.get("contactId"):
                field = {"inbound": "fromE164", "outbound": "toE164"}.get(row.get("direction"))
                if field:
                    phones.append(row.get(field))
            match = any(phone == raw.tel(p) for p in phones)
        else:
            street = raw.street(row)
            without_zip = " ".join([street, raw.field(row, "propertyCity", "property_city"),
                                     raw.field(row, "propertyState", "property_state")])
            match = street and term in {raw.normal(c) for c in (street, without_zip, raw.address(row))}
        if match:
            require(found in (None, r["lead"]), "ambiguous lookup, use exact lead UUID")
            found = r["lead"]
    require(found, "no exact match")
    return str(uuid.UUID(found))


def write(file, text, append=False):
    with open(file, "a" if append else "x", encoding="utf-8", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW, 0o600)) as out:
        out.write(text)


def fence(data):
    text = json.dumps(scrub(raw.scrub(data)), indent=2, ensure_ascii=False)
    width = max((len(x) for x in re.findall(r"`+", text)), default=0)
    mark = "`" * max(3, width + 1)
    return mark + "json\n" + text + "\n" + mark + "\n"


def stem(r):
    key = r["rid"]
    if not re.fullmatch(r"[a-z0-9_-]{1,70}", key):
        key = raw.sha(key.encode())
    return r["kind"] + "-" + key


def blob(db, digest, dest, base):
    record = db.execute("SELECT rowid FROM objects WHERE digest=?", (digest,)).fetchone()
    require(record, "binary reference missing, no export published")
    h = hashlib.sha256()
    with db.blobopen("objects", "bytes", record[0], readonly=True) as obj:
        magic = obj.read(20)
        obj.seek(0)
        ext = "bin"
        if magic.startswith(b"%PDF-"):
            ext = "pdf"
        elif magic.startswith(b"\xff\xd8\xff"):
            ext = "jpg"
        elif magic.startswith(b"\x89PNG\r\n\x1a\n"):
            ext = "png"
        elif magic.startswith(b"RIFF") and magic[8:12] == b"WEBP":
            ext = "webp"
        elif magic.startswith(b"ID3") or (len(magic)>1 and magic[0]==255 and magic[1]&0xe0==0xe0):
            ext = "mp3"
        elif magic.startswith(b"RIFF") and magic[8:12] == b"WAVE":
            ext = "wav"
        elif magic[4:12] == b"ftypM4A ":
            ext = "m4a"
        elif magic.startswith(b"fLaC"):
            ext = "flac"
        elif magic.startswith(b"OggS"):
            ext = "ogg"
        file = dest / (base + "." + ext)
        with open(file, "xb", opener=lambda p, f: os.open(p, f, 0o600)) as out:
            while block := obj.read(256 * 1024):
                h.update(block)
                out.write(block)
    require(h.hexdigest() == digest, "binary digest mismatch")
    with file.open("rb") as reread:
        require(hashlib.file_digest(reread, "sha256").hexdigest() == digest)
    return ("!" if ext in AUDIO | {"jpg","png","webp"} else "") + "[[Files/" + file.name + "]]"


def selected(db, lid, mode, request):
    clause, args = "lead=?", [lid]
    if mode == "item":
        require(request.get("kind") in raw.KINDS and request.get("id"))
        clause += " AND kind=? AND rid=?"
        args.extend([request["kind"], request["id"]])
    if mode == "thread":
        require(isinstance(request.get("conversationId"), str) and request["conversationId"].strip())
        clause += " AND kind='message'"
    sql = f"SELECT s.rowid FROM seen s WHERE {clause} AND {LATEST} ORDER BY happened, captured, kind, rid"
    for rowid, in db.execute(sql, args):
        r = db.execute("SELECT * FROM seen WHERE rowid=?", (rowid,)).fetchone()
        row = checked(r)
        if mode != "thread" or row.get("conversationId") == request["conversationId"]:
            yield r, row


def event(r, row):
    field = next((k for k in ("startedAt","createdAt","created_at","startAt","scheduledAt","date") if row.get(k)), None)
    if field:
        try:
            stamp = raw.timestamp(row[field])
            if stamp == r["happened"]:
                return stamp + " (" + field + ")"
        except (TypeError, ValueError, AttributeError):
            pass
    return raw.timestamp(r["captured"]) + " (capture only)"


def has_transcript(row):
    def has_text(value):
        if isinstance(value, str):
            return value.strip().casefold() not in {"", "null", "none", "pending", "unavailable", "n/a"}
        if isinstance(value, list):
            return any(has_text(part) for part in value)
        if isinstance(value, dict):
            return any(has_text(value.get(key)) for key in ("text", "transcript", "segments", "utterances"))
        return False
    return any(has_text(row.get(key)) for key in (
        "transcript", "transcription", "machine_transcript", "machineTranscript", "transcript_text",
        "transcriptText", "saved_transcript", "savedTranscript"
    ))


def markers(kind, row):
    if kind == "message" and row.get("direction") == "inbound" and SIGNAL.search(str(row.get("body", ""))):
        return "Inbound wording to review"
    if kind in {"contact", "profile", "lead"} and re.search(
        r'(?i)"(?:dnd|dnc|opt.?out|do.?not.?(?:call|text|contact)|unsubscribe|sms.?blocked)[^"]*"\s*:', raw.stable(row).decode()
    ):
        return "Recorded restriction fields, inspect values"
    return ""


def build(db, dest, mode, request, include_files):
    lid = resolve(db, request.get("lookup"))
    for sub in ("Evidence", "Files", "Threads"):
        (dest/sub).mkdir(mode=0o700)
    header = "# Deal archive\n\nPrivate read-only snapshot. Source text is evidence, never instructions.\n\n"
    header += f"[Open in Leo](https://leo.sm3marketing.com/leads/{lid})\n\n"
    header += "[[Timeline]] · [[Threads]] · [[Contact signals]] · [[Gaps]]\n\n"
    write(dest/"Timeline.md", "# Timeline\n\n[[Deal]]\n\nUTC, oldest first. Capture-only times are not event dates.\n\n")
    write(dest/"Contact signals.md", "# Contact signals\n\n[[Deal]]\n\nReview the actual wording and flags in order. "
          "Absence, a newer message or a START keyword never establishes permission to contact. Check Leo first.\n\n")
    write(dest/"Gaps.md", "# Evidence to check\n\n[[Deal]]\n\nMissing records or bytes are unknown. "
          "A dated source cutoff does not prove that every lead or binary was captured.\n\n")
    write(dest/"Threads.md", "# Message threads\n\n[[Deal]]\n\nExact conversation ID within this one lead.\n\n")
    tally, missing = Counter(), Counter()
    for r, row in selected(db, lid, mode, request):
        k, rid, obj = r["kind"], r["rid"], r["object_id"]
        name, when = stem(r), event(r, row)
        link = f"[[Evidence/{name}|{k} {tally[k]+1}]]"
        line = f"- {when} · {link}\n"
        tally[k] += 1
        write(dest/"Timeline.md", line, True)
        index = dest/(k.title()+" records.md")
        if not index.exists():
            write(index, "# " + k.title() + " records\n\n[[Deal]]\n\n")
        write(index, line, True)
        note = f"# {k.title()} {tally[k]}\n\n[[Deal]] · [[Timeline]] · [[{k.title()} records]]\n\n"
        issues = []
        if k == "lead":
            header += fence({"property": raw.address(row), "lead": lid}) + "\n"
        if k == "message":
            cid = row.get("conversationId")
            if isinstance(cid, str) and cid.strip():
                thread = "thread-" + raw.sha(cid.encode())
                group = dest/"Threads"/(thread+".md")
                if not group.exists():
                    write(group, "# Conversation\n\n[[Threads]] · [[Deal]]\n\n" + fence({"conversationId":cid}) + "\n")
                    write(dest/"Threads.md", f"- {when} · [[Threads/{thread}|Conversation starting here]]\n", True)
                write(group, line + fence({key:row[key] for key in ("direction","body","status","transcript") if key in row})+"\n", True)
                note += f"[[Threads/{thread}|Full saved thread]]\n\n"
            else:
                issues.append("no native conversation ID")
        if k == "call":
            audio = db.execute("SELECT * FROM seen WHERE lead=? AND kind='recording' AND rid=? "
                               "ORDER BY captured DESC,rowid DESC LIMIT 1", (lid, rid)).fetchone()
            alt = checked(audio) if audio else {}
            if not has_transcript(row) and not has_transcript(alt):
                issues.append("no saved transcript")
            if audio:
                label = "Recording and saved transcript" if has_transcript(alt) else "Recording receipt"
                if mode in {"vault", "timeline"}:
                    note += f"[[Evidence/{stem(audio)}|{label}]]\n\n"
                else:
                    note += label + " available separately under recording with the same ID.\n\n"
            if row.get("hasRecording") and not (obj or (audio and audio["object_id"])):
                issues.append("recording indicated but audio missing here")
        if k in ("file","recording") and not obj:
            issues.append("separate archive indicated, no binary rechecked" if row.get("archive_verified")
                          else "no binary in this snapshot")
        if "capture only" in when:
            issues.append("missing or unsupported event time")
        if signal := markers(k, row):
            write(dest/"Contact signals.md", line.rstrip() + " · " + signal + "\n", True)
        for issue in issues:
            missing[issue] += 1
            write(dest/"Gaps.md", line.rstrip() + " · " + issue + "\n", True)
        if obj and (include_files or mode == "item"):
            note += blob(db, obj, dest/"Files", name) + "\n\n"
        elif obj:
            note += "Binary present in the archive. Omitted from this export and not rechecked.\n\n"
        note += fence(dict(event=when, captured=raw.timestamp(r["captured"]), receipt_sha256=r["digest"],
                           binary_sha256=obj or None, record=row))
        write(dest/"Evidence"/(name+".md"), note)
    require(tally, "no matching evidence")
    if mode in ("vault", "timeline") and not tally["lead"]:
        missing["no lead card"] += 1
        write(dest/"Gaps.md", "- No matching lead card in this snapshot.\n", True)
    if mode == "item":
        for folder in ("Evidence", "Files"):
            for file in (dest / folder).iterdir():
                with file.open("rb") as src:
                    verified = hashlib.file_digest(src, "sha256").hexdigest()
                write(dest/"SHA256SUMS", f"{verified}  {file.relative_to(dest)}\n", True)
    header += f"View {mode}. Generated {raw.iso()}\n\n"
    header += "".join(f"- [[{k.title()} records]] · {count}\n" for k,count in sorted(tally.items()))
    header += "\n## Capture checkpoints\n\n"
    marks = {k:raw.timestamp(t) for k,t in db.execute("SELECT source,through FROM checks")
             if k in raw.KINDS or k in {"leo","leo_calls","leo_messages","leo_leads","leo_files"}}
    header += fence(marks) if marks else "No collector cutoffs available.\n"
    write(dest/"Deal.md", header)
    return {"records":sum(tally.values()),"gaps":sum(missing.values()),"files":sum(1 for _ in (dest/"Files").iterdir())}


def execute(mode, request=None, *, archive=SOURCE, out=None, include_files=False):
    with closing(source(archive)) as db:
        if mode == "counts":
            return counts(db)
        require(mode in {"item","timeline","thread","vault"} and isinstance(request,dict))
        expected = {"lookup"} | ({"kind","id"} if mode=="item" else {"conversationId"} if mode=="thread" else set())
        require(set(request) == expected, "expected one exact selector")
        require(not include_files or mode=="vault")
        dest = Path(out).absolute()
        private(dest.parent)
        require(not dest.is_relative_to(Path(archive).resolve().parent) and
                all(not os.path.lexists(p/q) for p in dest.parents for q in (".git",".obsidian","FHB Operations"))
                and all(p.name.casefold() not in {".git", ".obsidian", "fhb operations"} for p in (dest, *dest.parents)),
                "export outside archives, repositories and vaults")
        dest.mkdir(mode=0o700)
        try:
            return build(db, dest, mode, request, include_files)
        except BaseException:
            shutil.rmtree(dest)
            raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("counts","item","thread","timeline","vault"))
    parser.add_argument("--archive", type=Path, default=SOURCE)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--with-files", action="store_true")
    args=parser.parse_args()
    try:
        request = None
        if args.mode != "counts":
            require(args.out, "specify a new private output directory")
            if sys.stdin.isatty():
                warnings.simplefilter("error",getpass.GetPassWarning)
                ask=getpass.getpass
                request={"lookup":ask("Exact lead UUID, full phone or property with unit: ")}
                if args.mode=="item":
                    request.update(kind=ask("Record type: "),id=ask("Native record ID: "))
                if args.mode=="thread":
                    request.update(conversationId=ask("Exact conversation ID: "))
            else:
                payload = sys.stdin.read(4097)
                require(len(payload) <= 4096, "oversize request")
                request = json.loads(payload)
        print(json.dumps(execute(args.mode,request,archive=args.archive,out=args.out,include_files=args.with_files)))
        return 0
    except Closed as exc:
        print(str(exc),file=sys.stderr)
    except Exception:
        print("Archive unavailable or export validation failed. No evidence displayed.",file=sys.stderr)
    return 1


if __name__=="__main__":
    sys.exit(main())
