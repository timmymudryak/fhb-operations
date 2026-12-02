import copy
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deployment" / "oracle"))
import transaction_evidence as evidence

NOW = datetime(2026, 3, 3, 16, tzinfo=timezone.utc)
ORIGINAL = "2026-03-03T07:00:00Z"
LATER = "2026-03-03T09:30:00Z"
ADDRESS = "18 Example Lane, Unit 7, Testville, NC"
PRICE = ADDRESS + " is now live on the MLS at $210,000. MLS #EX12345."
CLOSING = "Seller closing for " + ADDRESS + " is scheduled for 2026-04-02."


class Leo:
    """Only read routes are implemented. Split list results to exercise real cursor handling."""
    def __init__(self):
        self.board = {"a": "transaction", "b": "closed", "c": "dead", "d": "cancelled"}
        self.protected = {"list_price": None, "closing_date": ""}
        self.role, self.side = "realtor", "seller"
        self.mobile = "+12025550101"
        self.messages, self.notes, self.calls, self.docs = [], [], [], []
        self.unit = "7"
        self.requested = []

    def message(self, body=PRICE):
        return {"id": "original", "leadId": "a", "contactId": "professional", "fromE164": self.mobile,
                "toE164": "+12025550102", "conversationId": "thread", "createdAt": ORIGINAL, "body": body,
                "direction": "inbound", "status": "received", "purpose": "manual", "logged": False}

    def permission(self):
        return {**self.message(), "id": "permission", "contactId": "seller", "conversationId": "seller-thread",
                "body": "I authorize the MLS listing of " + ADDRESS + " at $210,000.", "createdAt": "2026-03-02T12:00:00Z",
                "fromE164": "+12025550105"}

    def fetch(self, tool, query):
        self.requested.append((tool, query.copy()))
        lid = query.get("lead_id") or query.get("id")
        if tool == "leo_lead_get":
            return {"lead_id": lid, "lead": {"id": lid, "contact_id": "seller", "property_line1": "18 Example Lane",
                    "property_unit": self.unit, "property_city": "Testville", "property_state": "NC",
                    "property_zip": "00000", **self.protected}, "contact": {"id": "seller"},
                    "board": {"kind": self.board[lid]}, "property_address": ADDRESS,
                    "phones": [{"e164": "+12025550105", "is_primary": True}],
                    "related_contacts": [{"contact_id": "professional", "role": self.role, "side": self.side,
                                          "full_name": "Example Professional"}]}
        if tool == "leo_contact_get":
            return {"contact": {"id": "professional", "fullName": "Example Professional", "contactType": self.role,
                                "phones": [{"e164": self.mobile}]}}
        if tool == "leo_reports_active_deals":
            return {"deals": [{"lead_id": "a"}]}
        if tool == "leo_lead_files_list":
            return {"files": self.docs if lid == "a" else []}
        if tool == "leo_leads_list":
            assert query["archived"] == "any"
            key, values = "leads", [{"id": i, "boardKind": kind} for i, kind in self.board.items()]
        elif tool == "leo_messages_list":
            key, values = "messages", self.messages
        elif tool == "leo_notes_list":
            key, values = "notes", self.notes
        elif tool == "leo_calls_list":
            assert query["include"] == "transcript"
            key, values = "calls", self.calls
        else:
            raise AssertionError("Unexpected tool " + tool)
        if lid and key != "leads":
            values = [v for v in values if v.get("leadId") == lid]
        if "contact_id" in query:
            values = [v for v in values if v.get("contactId") == query["contact_id"]]
        start = int(query.get("cursor", 0))
        return {key: copy.deepcopy(values[start:start + 2]), "next_cursor": str(start + 2) if start + 2 < len(values) else None}


class TransactionEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.leo = Leo()

    def run_scan(self, previous=None):
        return evidence.scan(self.leo.fetch, NOW, previous or {})

    def test_only_confirmed_live_listing_and_idempotent_after_staff_save(self):
        self.leo.messages.extend([self.leo.message(), self.leo.permission()])
        first = self.run_scan()
        self.assertTrue(first["coverage"]["complete"])
        self.assertEqual(first["coverage"]["checked"], 4)
        self.assertEqual([(c["field"], c["value"]) for c in first["candidates"]], [("list_price", 210000)])
        saved = first["candidates"][0]
        self.assertEqual(next(s["at"] for s in saved["sources"] if s["kind"] == "Leo message"), ORIGINAL)
        self.assertEqual(saved["contact_id"], "seller")
        self.assertEqual(saved["professional_contact_id"], "professional")
        self.assertEqual(len(saved["sources"][0]["sha256"]), 64)
        self.assertEqual(first["candidates"], self.run_scan(first)["candidates"])
        self.leo.protected["list_price"] = 210000
        self.assertEqual(self.run_scan(first)["candidates"], [])
        self.assertEqual(self.run_scan(first)["holds"], [])

    def test_rechecks_authority_property_native_value_and_source_hash_before_any_write(self):
        self.leo.messages = [self.leo.message(), self.leo.permission()]
        candidate, = self.run_scan()["candidates"]
        self.assertEqual(evidence.refresh_candidate(self.leo.fetch, NOW, candidate), candidate)
        self.assertIsNone(evidence.refresh_candidate(self.leo.fetch, NOW, {**candidate, "value": 100}))
        self.leo.messages[0]["body"] = self.leo.messages[0]["body"].replace("live", "active")
        self.assertIsNone(evidence.refresh_candidate(self.leo.fetch, NOW, candidate))
        self.leo.messages[0] = self.leo.message()
        self.leo.protected["list_price"] = False
        self.assertIsNone(evidence.refresh_candidate(self.leo.fetch, NOW, candidate))

    def test_no_recent_broker_mls_number_or_specific_owner_permission_no_field(self):
        orig, permit = self.leo.message(), self.leo.permission()
        for messages in [[orig], [orig, {**permit, "body": permit["body"].replace("210,000", "210,500")}],
                         [orig, {**permit, "body": "Sounds good."}], [orig, {**permit, "fromE164": "+12025550110"}],
                         [orig, {**permit, "createdAt": LATER}], [orig, {**permit, "createdAt": "2026-01-02T12:00:00Z"}],
                         [{**orig, "body": PRICE.split(". MLS")[0]}, permit], [{**orig, "createdAt": "2026-03-01T12:00:00Z"}, permit],
                         [orig, permit, {**permit, "id": "revoked", "createdAt": "2026-03-02T19:00:00Z", "body": "Stop."}]]:
            self.leo.messages = messages
            self.assertFalse(self.run_scan()["candidates"], messages)

    def test_zero_false_unavailable_and_populated_conflicts_protected(self):
        self.leo.messages.extend([self.leo.message(), self.leo.permission()])
        for value in (0, False, "unknown", 209000):
            with self.subTest(value=value):
                self.leo.protected["list_price"] = value
                result = self.run_scan()
                self.assertFalse(result["candidates"])
                self.assertIn("protected", result["holds"][0]["reason"])
                self.assertEqual(result["holds"][0]["before"], value)
        del self.leo.protected["list_price"]
        self.assertIn("unavailable", self.run_scan()["holds"][0]["reason"])

    def test_entire_original_exact_address_unit_sender_and_role(self):
        cases = [PRICE.replace("Unit 7", "Unit 70"), PRICE.replace(", Unit 7", ""), PRICE.replace("Testville", "Other City"),
                 "Quoted message: " + PRICE, "Can you confirm " + PRICE, PRICE + " if they agree.",
                 PRICE.replace("is now live", "could be live"), PRICE.replace("210,000", "210,00"), PRICE.replace("210,000", "0")]
        for text in cases:
            with self.subTest(text=text):
                self.leo.messages = [self.leo.message(text)]
                self.assertFalse(self.run_scan()["candidates"])
        for update in [{"fromE164": "+12025550109"}, {"logged": True}, {"leadId": "b"}, {"status": "queued"},
                       {"direction": "outbound"}, {"isOptOut": True}, {"purpose": "automation"}, {"contactId": "seller"},
                       {"conversationId": None}, {"createdAt": "2028-01-01T00:00:00Z"}]:
            self.leo.messages = [{**self.leo.message(), **update}]
            self.assertFalse(self.run_scan()["candidates"], update)
        self.leo.messages = [self.leo.message()]
        self.leo.side = "buyer"
        self.assertFalse(self.run_scan()["candidates"])

    def test_scheduled_seller_closing_is_not_evidence_of_closing_or_funding(self):
        self.leo.role = "title"
        self.leo.messages = [self.leo.message(CLOSING)]
        result = self.run_scan()
        self.assertFalse(result["candidates"])
        row, = result["holds"]
        self.assertIn("schedule only", row["reason"])
        self.assertEqual((row["field"], row["value"]), ("closing_date", "2026-04-02"))
        for text in [CLOSING.replace("04-02", "02-29"), CLOSING.replace("04-02", "03-02"),
                     CLOSING.replace("04-02", "03-03"), CLOSING.replace("Seller", "Buyer"),
                     CLOSING.replace("scheduled", "proposed"), "Wire received. " + CLOSING]:
            self.leo.messages = [self.leo.message(text)]
            self.assertFalse(self.run_scan()["candidates"], text)
        self.leo.messages = [self.leo.message(CLOSING)]
        self.leo.board["a"] = "closed"
        result = self.run_scan()
        self.assertFalse(result["candidates"])
        self.assertIn("Historical", result["holds"][0]["reason"])

    def test_later_context_misfiled_replies_and_competing_values_block(self):
        original = self.leo.message()
        for key, rows in [
            ("messages", [{**original, "id": "change", "body": "Scratch that, the price changed.", "createdAt": LATER}]),
            ("messages", [{**original, "id": "change", "body": PRICE.replace("210,000", "215,000"), "createdAt": LATER}]),
            ("messages", [{**original, "id": "cross", "leadId": "b", "body": "We delisted it", "createdAt": LATER}]),
            ("notes", [{"leadId": "a", "id": "note", "body": "Listing price to be amended", "createdAt": ORIGINAL, "editedAt": LATER}]),
            ("calls", [{"leadId": "a", "id": "call", "transcript": "Agent: We pulled it off the market.", "startedAt": LATER}]),
            ("docs", [{"id": "amend", "name": "listing_amendment.pdf", "created_at": LATER}])]:
            with self.subTest(area=key, rows=rows):
                self.leo = Leo()
                self.leo.messages = [original, self.leo.permission()]
                getattr(self.leo, key).extend(rows)
                result = self.run_scan()
                self.assertFalse(result["candidates"])
                self.assertTrue(any("reconciliation" in r["reason"] for r in result["holds"]))
        self.leo = Leo()
        self.leo.messages = [self.leo.permission(), original, {**original, "id": "earlier", "body": "Was it off the market?", "createdAt": "2026-03-01T08:00:00Z"}]
        self.assertTrue(self.run_scan()["candidates"])

    def test_summary_document_name_or_funds_assertion_only_opens_review_evidence(self):
        self.leo.docs = [{"id": "file", "name": "SIGNED_PURCHASE_AGREEMENT.pdf", "created_at": ORIGINAL}]
        self.leo.calls = [{"id": "call", "leadId": "a", "aiSummary": "closed", "transcript": "Rep: wire received", "startedAt": ORIGINAL}]
        self.leo.notes = [{"id": "note", "leadId": "a", "body": "End-buyer EMD received.", "createdAt": ORIGINAL}]
        result = self.run_scan()
        self.assertTrue(result["coverage"]["complete"])
        self.assertFalse(result["candidates"])
        self.assertEqual({ref["id"] for r in result["holds"] for ref in r["sources"]}, {"note", "call", "file"})
        self.assertEqual(result["coverage"]["source_counts_this_run"]["transcripts"], 1)

    def test_rotation_stable_checkout_and_checkpoint_rollback_on_failure(self):
        with patch.object(evidence, "HISTORY_BATCH", 1):
            first = self.run_scan()
            self.assertEqual(first["cursor"], "b")
            second = self.run_scan(first)
            self.assertEqual(second["cursor"], "c")
            third = self.run_scan(second)
            self.assertEqual(third["cursor"], "d")
            self.assertEqual(third["coverage"]["portfolio_reviewed_to_date"], 4)
            self.leo.messages = [self.leo.message()]
            def fail(tool, args):
                if tool == "leo_notes_list" and args.get("lead_id") == "c":
                    raise RuntimeError("Expected transient read failure")
                return self.leo.fetch(tool, args)
            partial = evidence.scan(fail, NOW, first)
            self.assertFalse(partial["coverage"]["complete"])
            self.assertFalse(partial["candidates"])
            self.assertEqual(partial["cursor"], first["cursor"])
            self.assertEqual(partial["errors"][0]["lead_id"], "c")

    def test_native_active_report_includes_deals_outside_transaction_board_every_day(self):
        def with_other_active(tool, params):
            if tool == "leo_reports_active_deals":
                return {"deals": [{"lead_id": "a"}, {"lead_id": "c"}]}
            return self.leo.fetch(tool, params)
        with patch.object(evidence, "HISTORY_BATCH", 1):
            result = evidence.scan(with_other_active, NOW, {})
        self.assertEqual(result["coverage"]["native_active_deal_report"], 2)
        self.assertEqual(set(result["ledger"]), {"a", "b", "c"})

    def test_incomplete_files_and_repeated_portfolio_cursor_fail_closed(self):
        self.leo.docs = [{"id": str(i), "name": "Document"} for i in range(500)]
        self.assertFalse(self.run_scan()["coverage"]["complete"])
        def repeated(name, params):
            self.assertEqual(name, "leo_leads_list")
            return {"leads": [], "next_cursor": "stuck"}
        result = evidence.scan(repeated, NOW, {})
        self.assertFalse(result["coverage"]["complete"])
        self.assertEqual(result["errors"][0]["area"], "portfolio enumeration")


if __name__ == "__main__":
    unittest.main()
