"""Use only a disposable administrator DSN. All examples are synthetic."""
import json
import os
from pathlib import Path
import unittest
import uuid

try:
    from .storage import Brain, lexical, normalize
except ImportError:
    from storage import Brain, lexical, normalize

import psycopg
from psycopg.conninfo import make_conninfo


def example(key, **kw):
    return dict({
        "key": key, "title": "Window replacement pricing",
        "kind": "playbook", "as_of": "2026-11-28T08:01:00-08:00",
        "source": "fixture:illustrative", "body": "Check the estimate before asking.",
        "tags": ["policy", "policy"],
    }, **kw)


class Shape(unittest.TestCase):
    def test_valid(self):
        row = normalize(example("one"))
        self.assertEqual(row["tags"], ["policy"])
        self.assertEqual(row["as_of"], "2026-11-28T16:01:00Z")
        self.assertEqual(lexical("Setup review"), lexical("setup REVIEW"))
        self.assertEqual(256, len(json.loads(lexical("x"))))

    def test_invalid(self):
        for change in [{"lead_id": "not uuid"}, {"leadId": str(uuid.uuid4())},
                       {"kind": "deal"}, {"kind": "outcome"}, {"kind": "random"},
                       {"status": "assumed"}, {"tags": "string"}, {"body": " "},
                       {"as_of": "2026-11-27"}, {"meta": {"value": float("nan")}}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                normalize(example("item", **change))


@unittest.skipUnless(os.getenv("BRAIN_TEST_DSN"), "requires disposable PostgreSQL with vector")
class Store(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dsn = os.environ["BRAIN_TEST_DSN"]
        with psycopg.connect(cls.dsn, autocommit=True) as admin:
            schema = Path(__file__).with_name("schema.sql").read_text()
            admin.execute(schema)
            admin.execute(schema)
        cls.writer = Brain(make_conninfo(cls.dsn, options="-c role=fhb_brain_writer"))
        cls.reader = Brain(make_conninfo(cls.dsn, options="-c role=fhb_brain_reader"))

    def setUp(self):
        self.prefix = "fixture_" + uuid.uuid4().hex
        self.one, self.two = (str(uuid.uuid4()) for _ in range(2))

    def tearDown(self):
        with psycopg.connect(self.dsn) as admin:
            for table in ("heads", "receipts"):
                admin.execute(f"DELETE FROM fhb_brain.{table} WHERE starts_with(key, %s)", (self.prefix,))

    def test_privileges(self):
        with self.assertRaises(psycopg.errors.InsufficientPrivilege):
            self.reader.put(example(self.prefix))
        for db, sql in [(self.reader, "SELECT * FROM fhb_brain.receipts"),
                        (self.writer, "DELETE FROM fhb_brain.receipts WHERE FALSE"),
                        (self.writer, "UPDATE fhb_brain.receipts SET tombstone=true WHERE FALSE")]:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege), db._db() as cx:
                cx.execute(sql)

    def test_scoped_reading_and_exact_lead(self):
        root = self.prefix
        for label, scope, status in [
            ("common", None, "verified"), ("first", self.one, "verified"),
            ("other", self.two, "verified"), ("pending", self.one, "pending"),
            ("unverified", None, "pending"), ("rejected", None, "rejected"),
        ]:
            self.writer.put(example(root + label, body=root, lead_id=scope, status=status,
                                    meta={"audit": label}))
        token = root.split("_")[-1]
        self.assertEqual([x["key"] for x in self.reader.search(token)], [root + "common"])
        subset = self.reader.search(token, self.one)
        self.assertEqual([x["key"] for x in subset], [root + "first", root + "common"])
        self.assertNotIn("other", json.dumps(subset))
        self.assertIsNone(self.reader.get(root + "first"))
        self.assertIsNone(self.reader.get(root + "pending", self.one))
        self.assertIsNone(self.reader.get(root + "other", self.one))
        self.assertEqual(self.reader.get(root + "first", self.one)["lead_id"], self.one)
        self.assertEqual(self.reader.search("unknown" + uuid.uuid4().hex, self.one), [])
        self.assertRaises(ValueError, self.reader.search, token, "bad")
        self.assertRaises(ValueError, self.reader.search, token, self.one, 999)
        self.assertEqual(len(self.reader.search(token, self.one, 1)), 1)
        self.assertEqual(self.reader.get(root + "common")["tags"], ["policy"])
        self.assertTrue(self.reader.stats()["general_verified"] >= 1)

    def test_versions(self):
        doc = example(self.prefix, status="pending", lead_id=self.one)
        self.assertTrue(self.writer.put(doc)["changed"])
        first = self.writer.get(self.prefix)
        self.assertFalse(self.writer.put(first)["changed"])
        self.assertIsNone(self.reader.get(self.prefix, self.one))
        self.writer.put(dict(first, status="verified"))
        self.assertEqual(self.reader.get(self.prefix, self.one)["revision"], 2)
        for change in ({"lead_id": self.two}, {"as_of": "2026-10-01T00:00:00Z"}, {"body": "new"}):
            with self.assertRaises(ValueError):
                self.writer.put(dict(first, **change))
        self.writer.put(dict(first, status="superseded", as_of="2026-11-29T12:00:00Z"))
        self.assertIsNone(self.reader.get(self.prefix, self.one))
        with self.writer._db() as db:
            versions = db.execute("SELECT revision,sha256 FROM fhb_brain.receipts "
                                  "WHERE key=%s ORDER BY revision", (self.prefix,)).fetchall()
        self.assertEqual(len(versions), 3)
        self.assertEqual(versions[0]["sha256"], first["sha256"])

    def test_full_snapshots(self):
        ns = self.prefix
        a, b, c = (example(ns + x) for x in "abc")
        self.assertEqual(self.writer.sync([a, b], ns)["inserted"], 2)
        self.assertEqual(self.writer.sync([a, b], ns)["unchanged"], 2)
        self.assertEqual(self.writer.sync([dict(a, as_of="2026-11-29T00:00:00Z"), b], ns)["unchanged"], 2)
        self.writer.put(c)
        for docs, expected in [([], 0), ([a], None), ([a], 2), ([a, a], 2), ([a, c], 2),
                                 ([a, dict(b, lead_id=self.two)], 2)]:
            with self.assertRaises(ValueError):
                self.writer.sync(docs, ns, expected_count=expected)
        with self.assertRaises(ValueError):
            self.writer.sync([dict(a, body="changed", as_of="2026-12-01T00:00:00Z"), c],
                             ns, expected_count=2)
        self.assertEqual(self.reader.get(a["key"])["revision"], 1)
        self.assertIsNotNone(self.reader.get(b["key"]))
        self.assertEqual(self.writer.sync([a], ns, expected_count=1)["removed"], 1)
        self.assertIsNone(self.reader.get(b["key"]))
        self.assertIsNotNone(self.reader.get(c["key"]))
        self.assertEqual(self.writer.sync([a], ns, expected_count=1)["removed"], 0)
        self.assertEqual(self.writer.sync([a, b], ns)["updated"], 1)
        self.assertEqual(self.reader.get(b["key"])["revision"], 3)


if __name__ == "__main__":
    unittest.main()
