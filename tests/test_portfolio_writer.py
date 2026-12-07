import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deployment/oracle"))
from daily_evidence import atomic
from portfolio_writer import apply_candidate, browser_guard, browser_request, prepare, recover_pending
from verified_field_writer import process as run_original_writer

LID = "647f5c72-e952-4aab-a0d2-15f9e1cf74f5"
NOW = datetime(2026, 12, 7, 8, tzinfo=timezone.utc)
TS = "1796342400.000000"
AT = datetime.fromtimestamp(int(TS[:10]), timezone.utc).isoformat()
SOURCE = {"channel": "C12345", "ts": TS, "thread_ts": TS, "id": TS, "author": "U12345",
          "at": AT, "url": "https://fasthomebuyer.slack.com/archives/C12345/p" + TS.replace(".", ""),
          "sha256": "a" * 64, "root_sha256": "a" * 64}


class NativePortfolioTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cloud = Path(temp.name)
        for file in ("portfolio-write-history.json", "historical-field-receipts.json"):
            atomic(self.cloud / file, [])
        digest = hashlib.sha256((self.cloud / "historical-field-receipts.json").read_bytes()).hexdigest()
        atomic(self.cloud / "field-writer-enrollment.json", {"historical_receipts_sha256": digest})
        self.profile = {"lead_id": LID, "property_address": "12 Pine Rd, Austin, TX 78701",
                        "phone": "+12025550101", "phones": [{"e164": "+12025550101"}],
                        "contact": {"id": "c1", "email": "a@example.test"}, "owners": ["agent1"],
                        "lead": {"id": LID, "contact_id": "c1", "property_line1": "12 Pine Rd",
                                 "property_city": "Austin", "property_state": "TX", "property_unit": None,
                                 "asking_price": None, "list_price": None, "property_facts": {}}}
        self.calls = []
        self.raw = {"lead_id": LID, "field": "asking_price", "value": 210000, "sources": [SOURCE]}

    def fetch(self, name, args):
        self.assertEqual((name, args), ("leo_lead_get", {"id": LID}))
        return copy.deepcopy(self.profile)

    def write(self, lid, field, value, before):
        self.calls.append(field)
        self.profile["lead"][field] = value
        return {"submitted": True, "state": "verified"}

    def apply(self, *, candidate=None, refresh=None, write=None):
        c = prepare(self.profile, self.raw) if candidate is None else candidate
        return apply_candidate(self.cloud, self.fetch, NOW, c, refresh or (lambda f, n, x: x),
                               write=write or self.write, activity_read=lambda *unused: {})

    def test_repeats_and_manual_clear(self):
        self.assertEqual(self.apply()["status"], "verified")
        self.assertEqual(self.apply()["status"], "already_present")
        self.profile["lead"]["asking_price"] = None
        self.assertEqual(self.apply()["status"], "protected")
        self.assertEqual(self.calls, ["asking_price"])
        j = json.loads(next((self.cloud / "portfolio-writes").glob("*.json")).read_text())
        self.assertIsNone(j["before"]["lead"]["asking_price"])
        self.assertEqual(j["after"]["lead"]["asking_price"], 210000)

    def test_protected_alias_zero_and_false(self):
        for value in (0, False, 100000):
            self.profile["lead"]["property_facts"]["askingPrice"] = value
            self.assertEqual(self.apply()["status"], "protected")
        self.assertFalse(self.calls)

    def test_historical_and_other_writer_intents(self):
        atomic(self.cloud / "portfolio-write-history.json", [[LID, "asking_price"]])
        self.assertEqual(self.apply()["status"], "protected")
        atomic(self.cloud / "portfolio-write-history.json", [])
        legacy = self.cloud / "field-writes"
        legacy.mkdir()
        atomic(legacy / (LID + ".asking_price.json"), {"status": "Submitted"})
        self.assertEqual(self.apply()["status"], "protected")
        self.assertFalse(self.calls)

    def test_existing_morning_job_honors_nightly_blank_write_history(self):
        folder = self.cloud / "portfolio-writes"
        folder.mkdir()
        for observed, expected in (("verified", "noop"), ("submitted", "held"), ("unverified", "held")):
            atomic(folder / (LID + ".asking_price.json"), {"status": observed})
            result = run_original_writer(self.cloud, self.cloud, self.fetch, NOW, self.raw, set(),
                                         lambda *a: self.fail("Unexpected source work"), self.write, atomic)
            self.assertEqual(result, expected)
        self.assertFalse(self.calls)

    def test_historical_offer_never_submits(self):
        for field in ("offer_amount", "offer_amount_at", "stage", "vendor_id", "closing_date"):
            c = {**self.raw, "field": field}
            self.assertEqual(self.apply(candidate=c)["status"], "held")
            with self.assertRaises(ValueError):
                prepare(self.profile, c)
        self.assertFalse(self.calls)

    def test_source_changes_and_contact_changes(self):
        def different_source(fetch, now, c):
            return {**c, "sources": [{**SOURCE, "root_sha256": "b" * 64}]}
        self.assertEqual(self.apply(refresh=different_source)["status"], "held")
        c = prepare(self.profile, self.raw)
        self.profile["lead"]["property_unit"] = "Unit 6"
        self.assertEqual(self.apply(candidate=c)["status"], "held")
        self.assertFalse(self.calls)

    def test_wrong_workspace_or_wrong_source_date_fails(self):
        for changed in ({"url": "https://example.test"}, {"at": "2020-01-01T00:00:00+00:00"}):
            with self.assertRaises(ValueError):
                prepare(self.profile, {**self.raw, "sources": [{**SOURCE, **changed}]})

    def test_seller_report_writes_and_verifies_only_exact_custom_slot(self):
        self.profile["additional_details"] = [{"key": "mortgage", "value": None},
                                              {"key": "property_condition", "value": "protected"}]
        self.profile["lead"]["custom_fields"] = {"property_condition": "protected"}
        value = "Seller-reported mortgage balance of $110,000, reported 2026-12-04."
        c = prepare(self.profile, {**self.raw, "field": "custom_fields.mortgage", "value": value})
        def write(lid, field, value, before):
            req = browser_request(before, c)
            self.assertTrue(browser_guard(self.cloud, req, self.fetch, False))
            self.assertFalse(browser_guard(self.cloud, {**req, "value": value + " modified"}, self.fetch, False))
            self.profile["additional_details"][0]["value"] = value
            self.profile["lead"]["custom_fields"]["mortgage"] = value
            self.assertFalse(browser_guard(self.cloud, req, self.fetch, False))
            return {"submitted": True}
        self.assertEqual(self.apply(candidate=c, write=write)["status"], "verified")
        self.assertEqual(self.profile["additional_details"][1]["value"], "protected")

    def test_custom_value_must_be_a_recognized_seller_report(self):
        for v in ("$110k", "Official payoff $110,000", "Mortgage?"):
            with self.assertRaises(ValueError):
                prepare(self.profile, {**self.raw, "field": "custom_fields.mortgage", "value": v})

    def test_empty_service_editor_can_retry_transport_failure(self):
        no_page = lambda *args: {"state": "held", "submitted": False, "reason": "service browser is in use"}
        self.assertEqual(self.apply(write=no_page)["status"], "retry")
        self.assertEqual(self.apply()["status"], "verified")

    def test_missing_conditional_control_is_a_hold(self):
        c = prepare(self.profile, {**self.raw, "field": "list_price"})
        no_tag = lambda *args: {"state": "held", "submitted": False, "reason": "Leo returned no strong record version"}
        self.assertIn("no strong record version", self.apply(candidate=c, write=no_tag)["reason"])
        self.assertIsNone(self.profile["lead"]["list_price"])
        self.assertFalse(self.calls)

    def test_recover_after_response_loss_without_resubmitting(self):
        def lost(*args):
            self.write(*args)
            raise OSError("connection lost")
        with self.assertRaises(OSError):
            self.apply(write=lost)
        out = recover_pending(self.cloud, self.fetch, NOW, activity_read=lambda *unused: {})
        self.assertEqual([r["status"] for r in out], ["verified"])
        self.assertEqual(self.calls, ["asking_price"])

    def test_uncertain_or_divergent_write_prevents_more_writes(self):
        def unknown(*args):
            self.calls.append("attempt")
            self.profile["owners"] = ["agent2"]
            return {"state": "unverified", "submitted": True}
        self.assertEqual(self.apply(write=unknown)["status"], "unverified")
        self.assertTrue((self.cloud / "portfolio-writes/review-required.json").exists())
        self.assertEqual(self.apply()["status"], "unverified")
        self.assertEqual(self.calls, ["attempt"])


if __name__ == "__main__":
    unittest.main()
