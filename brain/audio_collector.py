"""Read existing Leo call copies into the same private Archive, without starting calls or transcription."""
from contextlib import closing
from datetime import datetime, timezone, timedelta
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from time import sleep
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, ProxyHandler, build_opener

if __package__:
    from . import collector, raw
else:
    import collector, raw


MAX_AUDIO = 48 * 1024 * 1024
MAX_BATCH = 96 * 1024 * 1024


def identity(row):
    """Keep missing lead IDs empty. Do not infer one from the contact or a phone."""
    if not isinstance(row, dict) or not collector.uid(row.get("id")):
        raise ValueError("call_id")
    fields = [row[name] for name in ("leadId", "lead_id") if name in row]
    if (not fields or any(item != fields[0] for item in fields)
            or (fields[0] is not None and not collector.uid(fields[0]))):
        raise ValueError("call_mapping")
    raw.timestamp(row["startedAt"])
    return row["id"], fields[0] or ""


def recording_url(row):
    rid, _ = identity(row)
    url = row.get("recordingUrl")
    if row.get("hasRecording") is not True or not isinstance(url, str) or not url.isascii():
        raise ValueError("missing_recording")
    if not 1 <= len(url) <= 16384 or re.search(r"[\s\\#\x00-\x1f\x7f]", url):
        raise ValueError("invalid_url")
    u = urlsplit(url)
    parts = u.path.split("/")
    if (u.scheme != "https" or u.netloc != collector.HOST or len(parts) != 6
            or parts[:2] != ["", "tenants"] or not collector.uid(parts[2])
            or parts[3:5] != ["calls", rid]
            or not re.fullmatch(r"RE[0-9a-fA-F]{32}\.mp3", parts[5])):
        raise ValueError("invalid_origin")
    q = parse_qs(u.query, max_num_fields=40, keep_blank_values=True)
    sig = q.get("X-Amz-Signature", [])
    if (q.get("X-Amz-Algorithm") != ["AWS4-HMAC-SHA256"] or len(sig) != 1
            or not re.fullmatch("[0-9a-fA-F]{64}", sig[0])):
        raise ValueError("missing_signature")
    return url


def fetch_audio(row, max_bytes=MAX_AUDIO):
    """No Leo credentials, redirect, proxy, remotely supplied host or public audio URL."""
    url = recording_url(row)
    client = build_opener(ProxyHandler({}), collector.NoRedirect())
    with client.open(Request(url, method="GET"), timeout=20) as res:
        n = int(res.headers.get("Content-Length", -1))
        if (res.status != 200 or res.geturl() != url or res.headers.get("Content-Encoding")
                or res.headers.get_content_type() not in ("audio/mpeg", "audio/mp3", "application/octet-stream")
                or not 4 <= n <= MAX_AUDIO):
            raise ValueError("audio_headers")
        if n > max_bytes:
            raise OverflowError("batch_limit")
        data = res.read(n+1)
        if len(data) != n:
            raise ValueError("short_copy")
        if not (data[:3] == b"ID3" or data[0]==255 and data[1] & 0xe6 == 0xe2
                and (data[2] >> 4) not in (0,15) and (data[2] >> 2) & 3 != 3):
            raise ValueError("not_mp3")
        return data


def save_audio(archive, row, data, when):
    """One record per native call. Different calls can share the same audio bytes."""
    rid, lid = identity(row)
    digest = hashlib.sha256(data).hexdigest()
    receipt = {"id":rid, "leadId":lid or None, "startedAt":row["startedAt"],
               "size_bytes":len(data), "sha256":digest, "filename":rid+".mp3",
               "mimeType":"audio/mpeg", "source":"leo_calls_list",
               "recordingDurationSec":row.get("recordingDurationSec")}
    if not archive.add("recording", receipt, when, lead_id=lid or None, blob=data):
        return False
    saved = archive.db.execute("""SELECT object_id,bytes FROM seen JOIN objects o ON object_id=o.digest
        WHERE kind='recording' AND rid=? AND lead=? ORDER BY captured DESC,seen.rowid DESC LIMIT 1""",
                               (rid,lid)).fetchone()
    if not saved or saved[0] != digest or hashlib.sha256(saved[1]).hexdigest() != digest:
        raise RuntimeError("audio_readback")
    return True


SCHEMA = """
CREATE TABLE IF NOT EXISTS markers(k TEXT PRIMARY KEY,v TEXT);
CREATE TABLE IF NOT EXISTS cursors(lane TEXT,token TEXT,PRIMARY KEY(lane,token));
CREATE TABLE IF NOT EXISTS audio_holds(
    rid TEXT,lid TEXT,reason TEXT,first_utc TEXT,last_utc TEXT,attempts INTEGER,
    retry_after TEXT,resolved_utc TEXT,PRIMARY KEY(rid,lid,reason));
"""


def _later(when, **duration):
    return (datetime.fromisoformat(raw.timestamp(when))+timedelta(**duration)).isoformat()


def _summary(archive):
    # Read only latest metadata rows per ID. Never extract the full objects
    # table into RAM to count audio. Keep unknown-property calls segregated.
    return archive.db.execute("""SELECT count(*),coalesce(sum(a.lead=''),0) FROM seen a
        WHERE a.kind='call' AND a.rowid=(SELECT rowid FROM seen b WHERE
        b.kind='call' AND b.rid=a.rid AND b.lead=a.lead ORDER BY captured DESC,rowid DESC LIMIT 1)
        AND json_extract(cast(a.content AS text),'$.hasRecording')=1 AND NOT EXISTS
        (SELECT 1 FROM seen b WHERE b.kind='recording' AND b.rid=a.rid AND b.lead=a.lead
         AND b.object_id<>'')""").fetchone()


class _Audio:
    def __init__(self, archive, db, read, max_blobs):
        self.archive, self.db, self.read = archive, db, read
        self.max_blobs = max_blobs
        self.stats = dict(pages=0, added=0, duplicates=0, held=0, blobs=0, bytes=0,
                          blob_attempts=0, deferred=0, traversals=0)
        self.exhausted = set()

    def get(self, key, fallback=""):
        val=self.db.execute("SELECT v FROM markers WHERE k=?", (key,)).fetchone()
        return val[0] if val else fallback

    def set(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO markers VALUES(?,?)", (key, value))

    def hold(self, rid, lid, reason, when):
        self.stats["held"] += 1
        self.db.execute("""INSERT INTO audio_holds VALUES(?,?,?,?,?,1,?,NULL)
            ON CONFLICT(rid,lid,reason) DO UPDATE SET last_utc=excluded.last_utc,
            attempts=attempts+1,retry_after=excluded.retry_after,resolved_utc=NULL""",
                        (rid,lid,reason,when,when,_later(when,minutes=12)))

    def resolve(self, rid, lid, when):
        self.db.execute("""UPDATE audio_holds SET resolved_utc=?
            WHERE rid=? AND lid=? AND resolved_utc IS NULL""",(when,rid,lid))

    def item(self, row, when):
        """False asks for one fresh replay of a page that exceeded its blob budget."""
        if not isinstance(row, dict):
            raise ValueError("invalid_call")
        try:
            rid, lid = identity(row)
        except (ValueError, TypeError, KeyError, AttributeError):
            self.hold(collector.uid(row.get("id")) or "",collector.binding(row) or "",
                      "invalid_native_identity_or_time",when)
            return True
        prior=self.archive.db.execute("""SELECT lead,content FROM seen WHERE
              kind='call' AND rid=? ORDER BY captured DESC,rowid DESC LIMIT 1""",(rid,)).fetchone()
        metadata = collector.scrub(row)
        if prior:
            old=json.loads(prior[1])
            if (prior[0] != lid or raw.timestamp(old["startedAt"]) != raw.timestamp(row["startedAt"])
                    or self.archive.db.execute("""SELECT 1 FROM seen WHERE
                    kind IN ('call','recording') AND rid=? AND lead<>? LIMIT 1""",(rid,lid)).fetchone()):
                self.hold(rid,lid,"native_identity_changed",when)
                return True
            # A short page is never evidence an existing native transcript vanished.
            if old.get("transcript") and not metadata.get("transcript"):
                metadata["transcript"] = old["transcript"]
        if self.archive.add("call", metadata, when, lead_id=lid or None):
            self.stats["added"]+=1
        else:
            self.stats["duplicates"]+=1
        exists=self.archive.db.execute("""SELECT object_id FROM seen WHERE kind='recording'
              AND rid=? AND lead=? ORDER BY captured DESC,rowid DESC LIMIT 1""",(rid,lid)).fetchone()
        if (exists and exists[0]) or row.get("hasRecording") is not True:
            self.resolve(rid,lid,when)
            return True
        if self.db.execute("""SELECT 1 FROM audio_holds WHERE rid=? AND lid=?
                AND resolved_utc IS NULL AND retry_after>?""",(rid,lid,when)).fetchone():
            return True
        if not row.get("recordingUrl"):
            self.hold(rid,lid,"no_native_copy",when)
            return True
        if self.stats["blob_attempts"]>=self.max_blobs or self.stats["bytes"]>=MAX_BATCH:
            return False
        self.stats["blob_attempts"]+=1
        try:
            data=fetch_audio(row,MAX_BATCH-self.stats["bytes"])
        except OverflowError:
            return False
        except Exception:
            # Do not retain the pre-signed request path or exception text.
            self.hold(rid,lid,"audio_unavailable_or_invalid",when)
            return True
        if save_audio(self.archive,row,data,when):
            self.stats["blobs"]+=1
            self.stats["added"]+=1
            self.stats["bytes"]+=len(data)
        self.resolve(rid,lid,when)
        return True

    def page(self, lane):
        start=self.get(lane+".start") or raw.iso()
        self.set(lane+".start",start)
        cursor=self.get(lane+".cursor")
        args={"limit":100,"include":"transcript"}
        if lane=="recent":
            high=self.get("recent.high")
            if not high:
                last=self.archive.db.execute("SELECT through FROM checks WHERE source='calls'").fetchone()
                high=last[0] if last else start
            args["since"]=_later(high,hours=-2)
        if cursor:
            args["cursor"]=cursor
        if self.stats["pages"]:
            sleep(.4)
        self.stats["pages"]+=1
        page=self.read("leo_calls_list",args)
        when=raw.iso()
        items,nxt=page["calls"],page["next_cursor"]
        if (not isinstance(items,list) or len(items)>100 or (not nxt and page.get("has_more"))
                or (nxt not in (None,"") and (not isinstance(nxt,str) or not items or len(nxt)>2048
                    or not nxt.isprintable() or collector.DANGEROUS.search(nxt) or collector.URL.search(nxt)))):
            raise ValueError("invalid_page")
        missed=sum(not self.item(row,when) for row in items)
        if missed:
            self.stats["deferred"]+=missed
            self.exhausted.add(lane)
            return
        if nxt:
            self.db.execute("INSERT INTO cursors VALUES(?,?)",
                            (lane,hashlib.sha256(nxt.encode()).hexdigest()))
            self.set(lane+".cursor",nxt)
            return
        self.set(lane+".cursor","")
        self.set(lane+".start","")
        self.set(lane+".high",start)
        self.db.execute("DELETE FROM cursors WHERE lane=?",(lane,))
        self.exhausted.add(lane)
        self.stats["traversals"]+=1
        self.set(lane+".count",str(int(self.get(lane+".count","0"))+1))
        if lane=="history":
            self.archive.mark("calls",start)
            self.set("history.due",_later(when,hours=12))
        else:
            # A global checkpoint requires contiguous history, even on empty installs.
            prior=self.archive.db.execute("SELECT through FROM checks WHERE source='calls'").fetchone()
            if prior and raw.timestamp(prior[0]) >= raw.timestamp(args["since"]):
                self.archive.mark("calls",start)

    def run(self, pages):
        if self.get("history.due")>raw.iso():
            self.exhausted.add("history")
        for _ in range(pages):
            lane=self.get("next","recent")
            if lane in self.exhausted:
                lane="recent" if lane=="history" else "history"
            if lane in self.exhausted:
                break
            try:
                with self.db:
                    self.db.execute("BEGIN IMMEDIATE")
                    self.page(lane)
                    self.set("next","history" if lane=="recent" else "recent")
                    self.resolve("",lane,raw.iso())
            except Exception:
                with self.db:
                    self.hold("",lane,"read_or_save_failed",raw.iso())
                    self.set("next","history" if lane=="recent" else "recent")
                raise RuntimeError("Leo call collection interrupted; cursor retained") from None
        missing,unbound_missing=_summary(self.archive)
        self.stats.update(
            open_holds=self.db.execute("SELECT count(*) FROM audio_holds WHERE resolved_utc IS NULL").fetchone()[0],
            missing_audio=missing, unbound_audio=unbound_missing,
            complete_traversals=int(self.get("history.count","0")))
        return self.stats


def collect_audio(archive, state, read, *, max_pages=2, max_blobs=8):
    """One bounded, idempotent tick. Inputs and archive ownership follow collector.collect."""
    if not (type(max_pages) is int and 1<=max_pages<=1000
            and type(max_blobs) is int and 1<=max_blobs<=100):
        raise ValueError("bad_audio_budget")
    folder=Path(state)
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    if folder.is_symlink() or folder.stat().st_mode & 0o077 or folder.stat().st_uid!=os.geteuid():
        raise PermissionError("private audio state required")
    path=folder/"audio.sqlite"
    with os.fdopen(os.open(folder/"audio.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600),"r+b") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        os.close(os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600))
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.executescript(SCHEMA)
            return _Audio(archive,db,read,max_blobs).run(max_pages)
