"""Private retrieval store. All remote reads use a dedicated read-only login."""
from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from collections import Counter
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

KINDS = {"rule", "playbook", "decision", "deal", "evidence", "example", "correction", "outcome"}
STATES = {"verified", "pending", "rejected", "superseded"}


def _str(value, bound):
    if not isinstance(value, str) or not value.strip() or len(value) > bound or "\x00" in value:
        raise ValueError("missing or oversized evidence field")
    return value.strip()


def _id(value):
    return str(uuid.UUID(str(value))) if value is not None else None


def _dump(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def normalize(doc):
    record = {k: _str(doc.get(k), n) for k, n in
              (("key", 512), ("kind", 32), ("title", 512), ("source", 2048), ("body", 160000))}
    record.update(status=doc.get("status", "verified"), lead_id=_id(doc.get("lead_id")))
    if record["kind"] not in KINDS or record["status"] not in STATES:
        raise ValueError("unrecognized kind or review status")
    if record["kind"] in {"deal", "outcome"} and not record["lead_id"]:
        raise ValueError("deal evidence needs an exact lead ID")
    stamp = datetime.fromisoformat(_str(doc.get("as_of"), 64).replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("as_of must include a UTC offset")
    record["as_of"] = stamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    tags = doc.get("tags", [])
    if not isinstance(tags, list) or len(tags) > 64:
        raise ValueError("invalid tags")
    record["tags"] = sorted({_str(t, 128) for t in tags})
    meta = doc.get("meta", {})
    if not isinstance(meta, dict) or len(_dump(meta).encode()) > 32768:
        raise ValueError("invalid metadata")
    record["meta"] = json.loads(_dump(meta))
    if set(doc) - record.keys() - {"revision", "sha256", "score"}:
        raise ValueError("unexpected document field")
    return record


def lexical(text):
    """Deterministic signed feature hashing. No model, secret or outbound call."""
    terms = re.findall(r"[^\W_]+", text.casefold())
    histogram = Counter(terms)
    histogram.update(a + " " + b for a, b in zip(terms, terms[1:]))
    out = [0.0] * 256
    for word, freq in sorted(histogram.items()):
        slot, sign = hashlib.blake2s(word.encode(), digest_size=2).digest()
        out[slot] += (1 if sign & 1 else -1) * (1 + math.log(freq))
    norm = math.sqrt(sum(n * n for n in out))
    if not norm:
        out[0] = norm = 1
    return "[" + ",".join(format(x / norm, ".7g") for x in out) + "]"


_CURRENT = """SELECT r.* FROM fhb_brain.receipts r
              JOIN fhb_brain.heads h USING (key, revision)"""
_SEARCH = """
WITH q AS (
  SELECT to_tsquery('pg_catalog.simple', string_agg(quote_literal(term),' | ')) AS parsed
  FROM unnest(tsvector_to_array(to_tsvector('pg_catalog.english', %s))) term
)
SELECT key, doc, revision, sha256,
    .40 * ts_rank_cd(words, parsed, 32)
    + .22 * ts_rank_cd(to_tsvector('pg_catalog.english',doc->>'title'), parsed)
    + CASE WHEN doc->'meta'->>'class' = 'locator' THEN -.30
           WHEN doc->>'kind' IN ('playbook','rule','correction','decision') THEN .12
           ELSE 0 END
    + .14 * greatest(0, 1 - (lexical OPERATOR(public.<=>) %s::public.vector))
    + CASE WHEN lead_id IS NULL THEN 0 ELSE .08 END AS score
  FROM fhb_brain.visible CROSS JOIN q
  WHERE words @@ parsed
  ORDER BY score DESC, key LIMIT %s
"""


def _row(r):
    if not r:
        return None
    item = dict(r["doc"], revision=r["revision"], sha256=r["sha256"])
    if "score" in r:
        item["score"] = round(r["score"], 6)
    return item


class Brain:
    def __init__(self, dsn):
        self.dsn = dsn

    def _db(self):
        return psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=5)

    @staticmethod
    def _scope(db, lead_id):
        db.execute("SELECT set_config('fhb_brain.scope', %s, true)", (_id(lead_id) or "",))
        db.execute("SET LOCAL statement_timeout TO '5s'")

    @staticmethod
    def _lock(db):
        db.execute("SET LOCAL lock_timeout TO '15s'")
        db.execute("SELECT pg_advisory_xact_lock(702619, 1107)")

    @staticmethod
    def _write(db, doc, ns, prev=None, remove=False):
        key = doc["key"]
        revision = 1
        if prev:
            old = prev["doc"]
            if prev["namespace"] != ns or old["lead_id"] != doc["lead_id"]:
                raise ValueError("document namespace or lead cannot change")
            revision = prev["revision"] + 1
            identical = dict(doc, as_of=old["as_of"]) == old
            if not remove and not prev["tombstone"]:
                if identical and (ns != "@direct" or doc["as_of"] == old["as_of"]):
                    return "unchanged", prev["revision"]
            if not remove:
                earlier = datetime.fromisoformat(doc["as_of"]) - datetime.fromisoformat(old["as_of"])
                if earlier.total_seconds() < 0 or (not earlier and not prev["tombstone"]
                        and dict(doc, status=old["status"]) != old):
                    raise ValueError("outdated or conflicting source revision")
        sha = hashlib.sha256(_dump(doc).encode()).hexdigest()
        vector = lexical(" ".join([doc["title"]] * 3 + doc["tags"] * 2 + [doc["body"]]))
        db.execute("""INSERT INTO fhb_brain.receipts
          (key, revision, namespace, doc, sha256, tombstone, lexical)
          VALUES (%s,%s,%s,%s,%s,%s,%s::public.vector)""",
                   (key, revision, ns, Jsonb(doc), sha, remove, vector))
        db.execute("""INSERT INTO fhb_brain.heads(key,revision) VALUES (%s,%s)
          ON CONFLICT(key) DO UPDATE SET revision=excluded.revision""", (key, revision))
        return "removed" if remove else "updated" if prev else "inserted", revision

    def put(self, doc):
        item = normalize(doc)
        with self._db() as db:
            self._lock(db)
            prev = db.execute(_CURRENT + " WHERE r.key=%s", (item["key"],)).fetchone()
            action, rev = self._write(db, item, "@direct", prev)
            return dict(key=item["key"], revision=rev, changed=action != "unchanged", status=item["status"])

    def sync(self, items, namespace, *, expected_count=None):
        """Full, authoritative snapshot only. A failed read must not call sync."""
        ns = _str(namespace, 100)
        if ns.startswith("@") or not ns.isprintable():
            raise ValueError("reserved namespace")
        docs = [normalize(item) for item in items]
        keys = {d["key"] for d in docs}
        if not docs or len(keys) != len(docs) or (expected_count is not None and len(docs) != expected_count):
            raise ValueError("empty, duplicate or incomplete snapshot")
        result = dict(namespace=ns, count=len(keys), inserted=0, updated=0, removed=0, unchanged=0)
        with self._db() as db:
            self._lock(db)
            rows = db.execute(_CURRENT + " WHERE r.namespace=%s OR r.key = ANY(%s)", (ns, list(keys)))
            prior = {p["key"]: p for p in rows}
            if expected_count is None and any(not prior[k]["tombstone"] for k in prior.keys() - keys):
                raise ValueError("removal needs an independently verified complete item count")
            for doc in docs:
                act, _ = self._write(db, doc, ns, prior.get(doc["key"]))
                result[act] += 1
            for key in prior.keys() - keys:
                old = prior[key]
                if not old["tombstone"]:
                    self._write(db, dict(old["doc"], status="superseded"), ns, old, True)
                    result["removed"] += 1
        return result

    def search(self, query, lead_id=None, limit=5):
        text = _str(query, 512)
        if type(limit) is not int or not 1 <= limit <= 20:
            raise ValueError("limit must be between 1 and 20")
        with self._db() as db:
            self._scope(db, lead_id)
            return [_row(r) for r in db.execute(_SEARCH, (text, lexical(text), limit))]

    def get(self, key, lead_id=None):
        """Use writer credentials only inside the trusted ingestion service."""
        key = _str(key, 512)
        with self._db() as db:
            self._scope(db, lead_id)
            if lead_id is None and db.execute(
                "SELECT has_table_privilege('fhb_brain.receipts','SELECT') AS ok"
            ).fetchone()["ok"]:
                return _row(db.execute(_CURRENT + " WHERE r.key=%s AND NOT tombstone", (key,)).fetchone())
            return _row(db.execute("SELECT * FROM fhb_brain.visible WHERE key=%s", (key,)).fetchone())

    def stats(self):
        with self._db() as db:
            self._scope(db, None)
            rows = db.execute("SELECT doc->>'kind' AS kind,count(*) AS n FROM fhb_brain.visible GROUP BY 1")
            counts = {r["kind"]: r["n"] for r in rows}
            return {"general_verified": sum(counts.values()), "by_kind": counts}
