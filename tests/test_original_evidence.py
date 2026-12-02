import copy
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deployment" / "oracle"))
import original_evidence as evidence
import transaction_evidence

LEAD, DOC, OTHER, TENANT = [str(UUID(int=i)) for i in range(1, 5)]
BYTES = b"synthetic original for an offline test"
SHA = sha256(BYTES).hexdigest()
WHEN = "2026-03-01T16:00:00Z"
URL = f"https://{evidence.STORAGE_HOST}/tenants/{TENANT}/leads/{LEAD}/{DOC}?X-Amz-Signature=test"


def row(fid=DOC):
    return {"id": fid, "size_bytes": len(BYTES), "created_at": WHEN, "name": "agreement.pdf", "url": URL.replace(DOC, fid)}


def reviewed():
    return {"lead_id": LEAD, "file_id": DOC, "bytes": len(BYTES), "created_at": WHEN, "reviewed": True,
            "field_readbacks": [0], "sha256": SHA}


class Response(BytesIO):
    status = 200

    def __init__(self, body, url):
        super().__init__(body)
        self.url = url
        self.headers = {"Content-Length": str(len(body)), "ETag": '"abc123"'}

    def geturl(self):
        return self.url


class Storage:
    def __init__(self):
        self.requests = []
        self.body = BYTES
        self.status = 200

    def open(self, request, timeout):
        self.requests.append(request)
        assert request.get_method() == "GET"
        assert not request.has_header("Authorization")
        if self.status != 200:
            raise HTTPError(request.full_url, self.status, "test", {"ETag": '"abc123"'}, BytesIO())
        return Response(self.body, request.full_url)


class OriginalEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.storage = Storage()
        self.catalog = {"records": {DOC: reviewed()}, "field_readbacks": [{"lead_id": LEAD, "field": "list_price",
                         "saved_value": "123.00", "readback_at": WHEN}], "catalog_sha256": "a"*64, "counts": {}}

    def compare(self, docs=None, prior=None):
        return evidence.reconcile(LEAD, [row()] if docs is None else docs, self.catalog, prior or {}, self.storage)

    def test_same_id_lead_and_bytes_then_conditional_readback(self):
        one, counts = self.compare()
        self.assertEqual(counts, {evidence.REVIEWED: 1})
        self.assertEqual(one[DOC]["sha256"], SHA)
        self.assertEqual(one[DOC]["hash_check"], "streamed")
        self.assertNotIn("url", repr(one))
        self.storage.status = 304
        second, counts = self.compare(prior=one)
        self.assertEqual(counts, {evidence.REVIEWED: 1})
        self.assertEqual(second[DOC]["hash_check"], "object_unchanged")
        self.assertEqual(self.storage.requests[1].get_header("If-none-match"), '"abc123"')
        self.assertRaises(RuntimeError, self.compare)

    def test_same_bytes_on_other_record_or_file_are_never_inherited(self):
        new = row(OTHER)
        first, counts = self.compare(docs=[new])
        self.assertEqual(first[OTHER]["review_state"], evidence.NEW)
        self.assertEqual(counts["first_seen_unreviewed_this_run"], 1)
        second, counts = self.compare(docs=[new], prior=first)
        self.assertEqual(second[OTHER]["review_state"], evidence.NEW)
        self.assertNotIn("first_seen_unreviewed_this_run", counts)
        self.catalog["records"][DOC]["lead_id"] = OTHER
        one, _ = self.compare()
        self.assertEqual(one[DOC]["review_state"], "catalog_lead_mismatch")

    def test_changed_original_review_metadata_only_and_original_size(self):
        self.storage.body = b"X" * len(BYTES)
        one, _ = self.compare()
        self.assertEqual(one[DOC]["review_state"], evidence.CHANGED)
        self.assertNotIn("catalog_field_readbacks", one[DOC])
        self.catalog["records"][DOC]["reviewed"] = False
        two, _ = self.compare()
        self.assertEqual(two[DOC]["review_state"], evidence.METADATA)
        self.catalog["records"][DOC]["bytes"] = 1
        three, _ = self.compare()
        self.assertEqual(three[DOC]["review_state"], "prior_metadata_changed")
        self.storage.body = b"wrong size"
        self.assertRaises(RuntimeError, self.compare)

    def test_reject_unrelated_hosts_nonmatching_paths_missing_signature_and_no_url_output(self):
        bad = [URL.replace(evidence.STORAGE_HOST, "unrelated.example"), URL.replace(LEAD, OTHER),
               URL.replace(DOC, OTHER), URL.replace("https:", "http:"), URL.split("?")[0],
               URL.replace(evidence.STORAGE_HOST, "example.invalid@" + evidence.STORAGE_HOST),
               URL.replace("tenants/", "tenants/../tenants/")]
        for url in bad:
            one, _ = self.compare(docs=[{**row(), "url": url}])
            self.assertEqual(one[DOC]["review_state"], "original_not_hash_verified")
        self.assertEqual(self.storage.requests, [])
        self.storage.status = 302
        self.assertRaises(RuntimeError, self.compare)
        no_catalog, _ = evidence.reconcile(LEAD, [row()], None, {}, self.storage)
        self.assertEqual(no_catalog[DOC]["review_state"], "catalog_not_enrolled")
        self.assertEqual(len(self.storage.requests), 1)

    def test_field_readbacks_reference_a_prior_observation_only(self):
        records, _ = self.compare()
        for current, status in [(123, "same_as_prior_readback"), (False, "native_value_differs"), (None, "currently_blank")]:
            profile = {"lead_id": LEAD, "lead": {"list_price": current}}
            result, = evidence.readback_status(self.catalog, records, profile)
            self.assertEqual(result["state"], status)
        with self.assertRaises(ValueError):
            evidence.readback_status(self.catalog, records, {"lead_id": OTHER, "lead": {}})

    def test_build_from_restored_tree_join_exact_source_and_exclude_unmatched_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            review = p / "transactions" / "document-review"
            originals = review / "originals"
            originals.mkdir(parents=True)
            (originals / (DOC + ".pdf")).write_bytes(BYTES)
            metadata = {"lead_id": LEAD, "file_id": DOC, "address": "Example", "filename": "agreement.pdf",
                        "bytes": len(BYTES), "created_at": WHEN, "document_class": "agreement", "review_depth": "original",
                        "document_disposition": "Terms only", "specific_evidence_disposition": "No supported payment",
                        "sha256": SHA, "original_bytes_verified": True}
            receipt = {"lead_id": LEAD, "file_id": DOC, "sha256": SHA, "bytes": len(BYTES), "native_upload_utc": WHEN,
                       "read_at": WHEN, "original_path": "/a/different/computer/" + DOC + ".pdf"}
            done = {"native_files_censused": 2, "file_references_with_verified_original_content": 1,
                    "download_errors": [], "distinct_hashed_documents_and_media": 1, "pages_and_standalone_images_routed": 2,
                    "verified_at": WHEN}
            src = {"lead_id": LEAD, "field": "list_price", "sources": [DOC], "value": 123, "event_at": WHEN,
                   "proof": "Synthetic verified clause"}
            history = {"lead_id": LEAD, "field": "list_price", "native_before": None, "native_after": 123,
                       "readback_at": WHEN, "source": src}
            for name, data in {"all-files-disposition": [metadata, {**metadata, "file_id": OTHER, "original_bytes_verified": False}],
                               "download-readback": {"receipts": [receipt], "errors": []}, "deduplicated-doc-pages": {SHA: [{}, {}]},
                               "review-completion": done}.items():
                (review / (name + ".json")).write_text(json.dumps(data))
            (p / "verified-field-ledger.json").write_text(json.dumps([history, {**history, "lead_id": OTHER}]))
            book = evidence.build(p)
            self.assertEqual(book["counts"], {"references": 2, "original_reviews": 1, "unique_sha256": 1,
                             "reviewed_pages_or_images": 2, "metadata_only": 1, "linked_verified_field_readbacks": 1, "input_verified_field_ledger": 2})
            self.assertEqual(book["field_readbacks"][0]["source"], src)
            self.assertNotIn("/a/different/computer", str(book))
            folder = p / "private"
            evidence.publish(folder, book)
            saved = evidence.load(folder)
            self.assertEqual(saved["records"], book["records"])
            path = folder / evidence.NAME
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            path.write_text("{}")
            self.assertRaises(ValueError, evidence.load, folder)
            (originals / (DOC + ".pdf")).write_bytes(b"tampered")
            self.assertRaises(ValueError, evidence.build, p)

    def test_transaction_scan_integrates_original_and_does_not_recreate_old_fields(self):
        def fetch(tool, args):
            if tool == "leo_lead_get":
                return {"lead_id": LEAD, "lead": {"id": LEAD, "list_price": None}, "board": {"kind": "closed"}}
            if tool == "leo_reports_active_deals":
                return {"deals": []}
            if tool == "leo_leads_list":
                return {"leads": [{"id": LEAD, "boardKind": "closed"}]}
            if tool == "leo_lead_files_list":
                return {"files": [row()]}
            if tool in ("leo_notes_list", "leo_messages_list", "leo_calls_list"):
                return {tool.split("_")[1]: []}
            self.fail(tool)
        with patch.object(evidence, "host_catalog", return_value=self.catalog), patch.object(evidence, "build_opener", return_value=self.storage):
            result = transaction_evidence.scan(fetch, datetime.now(timezone.utc), {})
        self.assertTrue(result["coverage"]["complete"])
        self.assertEqual(result["ledger"][LEAD]["originals"][DOC]["review_state"], evidence.REVIEWED)
        self.assertEqual(result["ledger"][LEAD]["original_field_readbacks"][0]["state"], "currently_blank")
        self.assertEqual(result["candidates"], [])
        self.assertEqual(result["holds"], [])


if __name__ == "__main__":
    unittest.main()
