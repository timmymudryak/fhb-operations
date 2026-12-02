import copy
import runpy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"deployment/oracle"))
from tc_writer import cma_proof, DECISION, eligible


class ScheduledEntryPoint(unittest.TestCase):
    def test_handoff_module_loads_without_starting_a_job(self):
        path = Path(__file__).resolve().parents[1] / "deployment/oracle/operations_dm.py"
        self.assertTrue(callable(runpy.run_path(str(path))["main"]))


class Proof(unittest.TestCase):
    def setUp(self):
        self.profile = {"lead_id":"one","lead":{"tc_assigned_to":"tc"},"related_contacts":[{"role":"realtor","contact_id":"agent"}]}
        self.thread = []
        for n, body in enumerate(["Did you send a CMA yet?", "CMA quick sale $230k, high $270k", "Sent",
                                  "Please confirm receipt when you get email", "Received. We will list at 245,000"]):
            outgoing = n in (0,4)
            self.thread.append({"id":str(n), "leadId":"one", "contactId":"agent", "conversationId":"thread",
                                "body":body, "createdAt":"2026-10-10T18:0%d:00Z"%n,
                                "direction":"outbound" if outgoing else "inbound", "purpose":"manual",
                                "status":"delivered" if outgoing else "received","sentBy":{"id":"tc"} if outgoing else None,
                                "fromE164":"office" if outgoing else "agent", "toE164":"agent" if outgoing else "office"})

    def test_full_chain_in_reverse_api_order(self):
        self.assertEqual(cma_proof(self.profile, self.thread[::-1])["sources"], ["0","1","2","3","4"])

    def test_missing_or_unrelated_evidence(self):
        for i, edits in [(0,{"body":"Send photos?"}), (1,{"body":"I will send a CMA"}), (2,{"body":"Sending soon"}),
                         (3,{"contactId":"another"}), (4,{"sentBy":{"id":"other"}}), (4,{"body":"Received."}),
                         (3,{"conversationId":"elsewhere"}), (2,{"leadId":"another"}), (3,{"toE164":"other"}),
                         (0,{"purpose":"campaign"}), (4,{"logged":True}), (4,{"status":"failed"}),
                         (4,{"createdAt":"2026-10-11T18:04:00Z"})]:
            with self.subTest(i=i, edits=edits):
                rows=copy.deepcopy(self.thread)
                rows[i].update(edits)
                self.assertIsNone(cma_proof(self.profile, rows))

    def test_correction_and_wrong_role(self):
        correction={**self.thread[-1],"body":"Wrong CMA. Disregard.","createdAt":"2026-10-10T19:00:00Z"}
        self.assertIsNone(cma_proof(self.profile,self.thread+[correction]))
        self.profile["related_contacts"][0]["role"]="buyer"
        self.assertIsNone(cma_proof(self.profile,self.thread))

    def test_excluded_categories_and_existing_marks(self):
        for slug in ("backside_psa","photos_and_property_access_ready","funds_received"):
            self.assertFalse(eligible({"type":"novation","steps":{slug:{"completion":None}}},slug))
        for typ,mark in [("historical_structure_unverified",None),("novation",{"done_at":"yesterday"})]:
            self.assertFalse(eligible({"type":typ,"steps":{"welcome_call":{"completion":mark}}},"welcome_call"))
        self.assertIsNone(DECISION.fullmatch("Received. We will list at 245,000 if the CMA arrives."))

class Reconciliation(unittest.TestCase):
    def test_saved_click_is_read_back_without_resubmission(self):
        import json
        import tempfile
        from datetime import datetime, timezone
        from unittest.mock import patch
        import tc_writer
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            user = "11223344-5566-4788-99aa-bbccddeeff00"
            ident = folder/"identity.json"
            ident.write_text(json.dumps({"email":"seat@example.com","id":user}))
            receipt = {"lead":"file","step":"welcome_call","attempted":"2026-10-10T01:00:00Z","state":"Pending"}
            path = folder/"tc-write-receipts.json"
            path.write_text(json.dumps({"file:welcome_call":receipt}))
            now = datetime(2026,10,10,1,1,tzinfo=timezone.utc)
            snapshot = {"files":{"file":{"type":"assignment","steps":{"welcome_call":{"completion":None}}}},
                        "changes":[],"supported_open_steps":{"file:welcome_call":dict(receipt)}}
            native = {"by":user,"at":"2026-10-10T01:00:12Z"}
            def fetch(name,args):
                self.assertEqual(name,"leo_lead_get")
                return {"lead":{"tc_checklist":{"welcome_call":native}}}
            def read(p, default):
                return json.loads(p.read_text()) if p.exists() else default
            def save(p, data):
                p.write_text(json.dumps(data))
            with patch.object(tc_writer,"IDENTITY",ident), patch.object(tc_writer,"run_browser") as submit:
                for _ in range(2):
                    result = tc_writer.maintain(folder,fetch,snapshot,now,read,save)
                    self.assertEqual(result["verified_total"],1)
                    self.assertEqual(result["verified_this_run"],0)
                submit.assert_not_called()
            self.assertEqual(read(path, {})["file:welcome_call"]["native"], native)
