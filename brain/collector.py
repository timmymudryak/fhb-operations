"""Cloud-only, bounded, resumable read of Leo evidence into a private Archive."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import fcntl
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import re
import sqlite3
from time import sleep
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID

HOST = "leo-crm-dev-files.s3.us-east-1.amazonaws.com"
MAX_BLOB = 16 * 1024 * 1024
MAX_GETS = 4
HISTORY = "1970-01-01T00:00:00Z"
# Every global row must carry its own native lead identity. A conversation
# crossing two properties must never cause one to inherit the other's messages.
FEEDS = {
    "lead": ("leo_leads_list", {"archived": "any"}),
    "message": ("leo_messages_list", {"include_logged": "true"}),
    "note": ("leo_notes_list", {}),
    "task": ("leo_tasks_list", {"status": "any"}),
    "appointment": ("leo_appointments_list", {"from": HISTORY}),
    "retrade": ("leo_retrades_list", {}),
}
DELTA = {"lead", "message", "note"}
DETAIL = {"profile": "leo_lead_get", "file": "leo_lead_files_list",
          "showing": "leo_lead_showings_list"}
# Bounded round robin, including when n8n grants only one page per invocation.
LANES = ("lead", "message", "note", "*", "task", "appointment", "retrade", "*",
         "*", "*", "*", "*")
DANGEROUS = re.compile(r"(?i)(?:X-Amz-(?:Credential|Signature|Security-Token)|[?&](?:sig|token|access_token|key)=|Bearer\s+\S+|(?:sk-(?:proj-)?|gh[pousr]_|github_pat_|xox[baprs]-)[\w-]{15,}|-----BEGIN [\w ]*PRIVATE KEY-----)")
URL = re.compile(r"(?i)https?://\S+")
OMIT = re.compile(r"(?i)(url|uri|auth(?:orization)?|password|credential|privatekey|secret|token|apikey|signature|cookie)s?$")


def oracle_reader():
    """Systemd LoadCredential only. No environment bearer, CLI key or Mac fallback."""
    path = Path("/srv/fhb/repo/outputs/FHB Operations Studio/engine/leo_http.py")
    spec = spec_from_file_location("fhb_cloud_leo_reader", path)
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.direct_reader(Path(os.environ["CREDENTIALS_DIRECTORY"]) / "leo-read")


def now():
    return datetime.now(timezone.utc).isoformat()


def uid(value):
    if isinstance(value, str) and re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", value):
        if UUID(value).int:
            return value
    return None


def binding(row, expected=None):
    ids = [row[k] for k in ("lead_id", "leadId") if k in row]
    if expected:
        ids.append(expected)
    if ids and all(x == ids[0] for x in ids):
        return uid(ids[0])
    return None


def scrub(value):
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items()
                if not OMIT.search(k.replace("_", "").replace("-", ""))
                and not DANGEROUS.search(k) and not URL.search(k)}
    if isinstance(value, list):
        return [scrub(x) for x in value]
    if isinstance(value, str):
        text = URL.sub("[link omitted]", value)
        if DANGEROUS.search(text) or re.search(
                r"(?i)\b(?:api[ _-]?key|passwd|password|secret|authorization|access[ _-]?token)\s*[:=]", text):
            return "[sensitive text withheld]"
        return text
    return value


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def checked_file(lid, row):
    # Follow the native identity contract in deployment/oracle/original_evidence.py.
    fid, size, url = uid(row["id"]), row.get("size_bytes"), row.get("url")
    if not (uid(lid) and fid and binding(row, lid) and type(size) is int and 0 < size <= MAX_BLOB):
        raise ValueError("file_size_or_identity")
    if not isinstance(url, str) or not url.isascii() or not 1 <= len(url) <= 16384 or re.search(r"[\s\\#\x00-\x1f\x7f]", url):
        raise ValueError("file_url")
    u = urlsplit(url)
    parts = u.path.split("/")
    if (u.scheme != "https" or u.netloc != HOST or len(parts) != 6
            or parts[:2] != ["", "tenants"] or not uid(parts[2])
            or parts[3:] != ["leads", lid, fid]
            or not parse_qs(u.query, max_num_fields=40).get("X-Amz-Signature")):
        raise ValueError("file_origin")
    return url, size


def download(lid, row):
    url, size = checked_file(lid, row)
    # No headers, cookies, proxy or redirects from Leo's authenticated reader.
    transport = build_opener(ProxyHandler({}), NoRedirect())
    with transport.open(Request(url, method="GET"), timeout=15) as res:
        if (res.status != 200 or res.geturl() != url or
                int(res.headers.get("Content-Length", -1)) != size):
            raise ValueError("file_headers")
        payload = res.read(size + 1)
        if len(payload) != size:
            raise ValueError("file_truncated")
        return payload


SCHEMA = """
CREATE TABLE IF NOT EXISTS pos(k TEXT PRIMARY KEY,v TEXT);
CREATE TABLE IF NOT EXISTS seen(k TEXT PRIMARY KEY,digest TEXT);
CREATE TABLE IF NOT EXISTS cursors(lane TEXT,token TEXT,PRIMARY KEY(lane,token));
CREATE TABLE IF NOT EXISTS queue(lid TEXT,kind TEXT,due TEXT,hot INT,last_file TEXT,
    PRIMARY KEY(lid,kind));
CREATE INDEX IF NOT EXISTS queue_due ON queue(due);
CREATE TABLE IF NOT EXISTS holds(
    kind TEXT, lid TEXT, item TEXT, reason TEXT, first_utc TEXT, last_utc TEXT,
    attempts INTEGER, resolved_utc TEXT, PRIMARY KEY(kind,lid,item,reason));
"""


class Collector:
    def __init__(self, archive, db, read):
        self.archive, self.db, self.read = archive, db, read
        self.stats = dict(pages=0, added=0, duplicates=0, held=0, blobs=0,
                          bytes=0, blob_attempts=0, deferred=0, traversals=0)
        self.exhausted = set()
        self.reserved = 0

    def get(self, key, default=""):
        row = self.db.execute("SELECT v FROM pos WHERE k=?", (key,)).fetchone()
        return row[0] if row else default

    def set(self, key, val):
        self.db.execute("INSERT OR REPLACE INTO pos VALUES(?,?)", (key, val))

    def hold(self, kind, lid, item, reason):
        self.stats["held"] += 1
        stamp = now()
        self.db.execute("""INSERT INTO holds VALUES(?,?,?,?,?,?,1,NULL)
            ON CONFLICT(kind,lid,item,reason) DO UPDATE SET
            attempts=attempts+1,last_utc=excluded.last_utc,resolved_utc=NULL""",
            (kind, uid(lid) or "", uid(item) or "", reason, stamp, stamp))

    def resolve(self, kind, lid, item):
        self.db.execute("""UPDATE holds SET resolved_utc=? WHERE kind=? AND lid=?
            AND item=? AND resolved_utc IS NULL""", (now(), kind, lid, item))

    def changed(self, key, row):
        digest = sha256(json.dumps(row, sort_keys=True, separators=(",",":"),
                                   allow_nan=False).encode()).hexdigest()
        if self.db.execute("SELECT digest FROM seen WHERE k=?", (key,)).fetchone() == (digest,):
            self.stats["duplicates"] += 1
            return False
        self.db.execute("INSERT OR REPLACE INTO seen VALUES(?,?)", (key, digest))
        return True

    def record(self, kind, row, lid, stamp, blob=None):
        item = uid(row.get("id"))
        if not item or not binding(row, lid):
            self.hold(kind, lid, item, "unbound_or_mismatched_identity")
            return False
        clean = scrub(row)
        # 'seen' and the cursor are in the same SQLite transaction. The private
        # archive commits first. Failures roll back seen and progress together.
        changed = blob is not None or self.changed(kind+":"+lid+":"+item, clean)
        if changed:
            if self.archive.add(kind, clean, stamp, lead_id=lid, blob=blob) is False:
                self.stats["duplicates"] += 1
            else:
                self.stats["added"] += 1
        return changed

    def touch(self, lid, hot):
        for kind in DETAIL:
            self.db.execute("""INSERT INTO queue VALUES(?,?,?,?, '')
                ON CONFLICT(lid,kind) DO UPDATE SET due=min(due,excluded.due),hot=max(hot,excluded.hot)""",
                (lid, kind, now(), int(hot)))

    def fetch(self, tool, args):
        if self.stats["pages"]:
            sleep(.4)
        self.stats["pages"] += 1
        return self.read(tool, args)

    def feed(self, lane):
        tool, fixed = FEEDS[lane]
        high, cursor = self.get("high."+lane), self.get("cursor."+lane)
        started = self.get("start."+lane) or now()
        args = dict(fixed, limit=100)
        if high and lane in DELTA:
            args["updated_since"] = (datetime.fromisoformat(high)-timedelta(hours=2)).isoformat()
        if cursor:
            args["cursor"] = cursor
        page = self.fetch(tool, args)
        rows = page[lane+"s"]
        nxt = page["next_cursor"]
        if not isinstance(rows, list) or len(rows)>100 or (not nxt and page.get("has_more")):
            raise ValueError("invalid_page")
        if nxt not in (None, ""):
            if (not isinstance(nxt, str) or len(nxt)>2048 or not rows or DANGEROUS.search(nxt)
                    or URL.search(nxt) or not nxt.isprintable()):
                raise ValueError("invalid_cursor")
            self.db.execute("INSERT INTO cursors VALUES (?,?)", (lane, sha256(nxt.encode()).hexdigest()))
        stamp = now()
        for row in rows:
            item = uid(row.get("id"))
            lid = binding(row, item if lane=="lead" else None)
            if not lid or not item:
                self.hold(lane, lid, item, "missing_native_lead_or_item_id")
                # A native text can exist without a property. Keep only an
                # explicitly null association in the private archive. Never
                # infer one from the sender, thread or another message.
                if lane == "message" and item:
                    links = [row[k] for k in ("lead_id", "leadId") if k in row]
                    if links and all(link is None for link in links):
                        saved = self.archive.add(lane, scrub(row), stamp, lead_id=None)
                        self.stats["added" if saved else "duplicates"] += 1
                continue
            if lane == "message":
                # Preserve the original unassigned revision even after Leo
                # supplies a verified binding for this exact message ID.
                self.resolve(lane, "", item)
            if lane=="lead":
                # Do not let a summary replace the full profile.
                if self.changed("discovery:"+lid, scrub(row)):
                    self.touch(lid, bool(high))
            elif self.record(lane, row, lid, stamp) and high and lane in DELTA:
                self.touch(lid, True)
        self.set("cursor."+lane, nxt or "")
        self.set("start."+lane, started if nxt else "")
        if not nxt:
            self.set("high."+lane, started)
            self.db.execute("DELETE FROM cursors WHERE lane=?", (lane,))
            self.exhausted.add(lane)
            self.stats["traversals"] += 1

    def detail(self, lid, kind, after):
        page = self.fetch(DETAIL[kind], {"id": lid})
        stamp = now()
        again, last = False, ""
        if binding(page,lid) != lid:
            self.hold(kind,lid,lid,"mismatched_envelope")
        elif kind=="profile":
            lead, contact = page["lead"], page.get("contact")
            if lead.get("id")!=lid or not binding(lead,lid) or not binding(page):
                self.hold(kind,lid,lid,"profile_identity")
            else:
                profile = {k:v for k,v in page.items() if k not in ("lead","contact")}
                if isinstance(contact,dict) and uid(contact.get("id")) and binding(contact,lid) and (
                        "contactId" in lead or "contact_id" in lead) and all(
                        lead[k]==contact["id"] for k in ("contactId","contact_id") if k in lead):
                    self.resolve("contact",lid,lid)
                    self.record("contact",contact,lid,stamp)
                    profile["contact"] = contact
                else:
                    self.hold("contact",lid,lid,"no_verified_profile_contact")
                self.record("lead",dict(lead,_profile=profile),lid,stamp)
                self.resolve("profile",lid,lid)
        else:
            rows = page[kind+"s"]
            if not isinstance(rows, list):
                raise ValueError("bad_list")
            if len(rows)>=500 or page.get("next_cursor") or page.get("has_more"):
                self.hold(kind,lid,lid,"possible_truncation")
            if kind=="showing":
                for row in rows:
                    if binding(row,lid)!=lid:
                        self.hold(kind,lid,row.get("id"),"showing_scope")
                    else:
                        self.record(kind,row,lid,stamp)
            else:
                again,last=self.files(lid,rows,stamp,after)
        due = datetime.now(timezone.utc) + (timedelta(minutes=1) if again else timedelta(days=1))
        self.db.execute("UPDATE queue SET due=?, hot=?, last_file=? WHERE lid=? AND kind=?",
                        (due.isoformat(),int(again),last,lid,kind))

    def files(self,lid,rows,stamp,after):
        ordered = sorted(rows, key=lambda r:str(r.get("id")))
        items = set()
        last = after
        for row in ordered:
            item = uid(row.get("id"))
            if not item or item in items or not binding(row,lid):
                self.hold("file",lid,item,"file_identity")
                continue
            items.add(item)
            if item<=after or self.archive.has_blob("file",item):
                continue
            try:
                _,size=checked_file(lid,row)
            except Exception:
                self.hold("file",lid,item,"file_scope_or_size")
                last=item
                continue
            self.record("file",row,lid,stamp)
            if self.stats["blob_attempts"]>=MAX_GETS or self.reserved + size > MAX_BLOB:
                self.stats["deferred"] += 1
                return True,last
            self.stats["blob_attempts"]+=1
            self.reserved+=size
            last=item
            try:
                payload=download(lid,row)
            except Exception:
                self.hold("file",lid,item,"blob_read_failed")
                continue
            self.record("file",row,lid,stamp,blob=payload)
            self.stats["blobs"]+=1
            self.stats["bytes"]+=len(payload)
            self.resolve("file",lid,item)
        return False,""


    def run(self, max_pages):
        for _ in range(max_pages):
            job = None
            for offset in range(len(LANES)):
                index = (int(self.get("slot", "0")) + offset) % len(LANES)
                lane = LANES[index]
                if lane in self.exhausted:
                    continue
                if lane == "*":
                    order = "due, lid, kind" if index % 2 else "hot DESC, due, lid, kind"
                    job = self.db.execute("SELECT lid,kind,last_file FROM queue "
                        "WHERE due<=? ORDER BY "+order+" LIMIT 1",(now(),)).fetchone()
                    if not job:
                        continue
                break
            else:
                break
            kind, lid = (job[1], job[0]) if job else (lane, "")
            slot = str((index+1) % len(LANES))
            try:
                with self.db:
                    self.db.execute("BEGIN IMMEDIATE")
                    if job:
                        self.detail(*job)
                    else:
                        self.feed(lane)
                    self.resolve("page."+kind,lid,"")
                    self.set("slot",slot)
            except Exception:
                with self.db:
                    self.hold("page."+kind,lid,None,"read_or_archive_failed")
                    self.set("slot",slot)
                    if job:
                        retry = (datetime.now(timezone.utc)+timedelta(minutes=15)).isoformat()
                        self.db.execute("UPDATE queue SET due=? WHERE lid=? AND kind=?",
                                        (retry,lid,kind))
                raise RuntimeError("Leo collection interrupted in "+kind+"; page retained") from None
        self.stats.update(
            due=self.db.execute("SELECT count(*) FROM queue WHERE due<=?",(now(),)).fetchone()[0],
            open_holds=self.db.execute("SELECT count(*) FROM holds WHERE resolved_utc IS NULL").fetchone()[0],
            baselines=sum(bool(self.get("high."+kind)) for kind in FEEDS))
        return self.stats


def collect(archive, state_dir: Path, read, *, max_pages=8):
    """Run one bounded batch. Caller owns the durable Archive and closes it."""
    if type(max_pages) is not int or not 1 <= max_pages <= 1000:
        raise ValueError("bad page limit")
    directory = Path(state_dir)
    directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    if directory.is_symlink() or directory.stat().st_mode & 0o077 or directory.stat().st_uid!=os.geteuid():
        raise PermissionError("private state directory required")
    lock = directory/"collector.lock"
    path = directory/"collector.sqlite"
    with os.fdopen(os.open(lock,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600),"r+b") as handle:
        fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if path.is_symlink():
            raise PermissionError("unsafe state file")
        os.close(os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600))
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.executescript(SCHEMA)
            return Collector(archive,db,read).run(max_pages)

