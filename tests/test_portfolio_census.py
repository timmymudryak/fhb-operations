"""Check census changes across pagination and protect private contact fields."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from portfolio_census import capture, contact_profile


class PortfolioCensus(unittest.TestCase):
    def test_summary_omits_a_real_phone_without_exposing_contact_details(self):
        summary = {"id": "contact", "kind": "buyer", "email": None, "phone": None}
        profile = contact_profile({"contact": {"id": "contact", "contactType":"buyer",
            "email":"buyer@example.org", "phones":[{"e164":"+12025550145", "isPrimary":True}]}}, summary)
        self.assertTrue(profile["email"])
        self.assertFalse(profile["listPhone"])
        self.assertEqual(profile["phones"]["count"],1)
        saved=json.dumps(profile)
        self.assertNotIn("buyer@example.org",saved)
        self.assertNotIn("2025550145",saved)

    def test_new_contact_during_scan_is_read_before_publication(self):
        one = "10000000-0000-4000-8000-000000000001"
        two = "10000000-0000-4000-8000-000000000002"
        first = {"id":one,"kind":"buyer","updatedAt":"2026-10-01"}
        second = {"id":two,"kind":"title","updatedAt":"2026-10-02"}
        changes = iter([[second], []])
        visited = []
        def fetch(name, args):
            if name == "leo_contacts_list":
                return {"contacts":next(changes) if "updated_since" in args else [first],"next_cursor":None}
            self.assertEqual(name, "leo_contact_get")
            visited.append(args["id"])
            return {"contact":{"id":args["id"],"phones":[]}}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            output = root/"census.json"
            capture("contacts",output,root/"private",fetch)
            result=json.loads(output.read_text())
            self.assertEqual(set(visited),{one,two})
            self.assertEqual(result["changedPerPass"],[1,0])
            self.assertEqual({r["id"] for r in result["profiles"]},{one,two})


if __name__ == "__main__":
    unittest.main()
