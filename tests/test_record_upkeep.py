import sys
import unittest
from pathlib import Path
from datetime import datetime,timezone
from uuid import UUID
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"deployment/oracle"))
from record_upkeep import reconcile_showing,safe_confirmation,tc_snapshot,tc_evidence,property_zone,fresh_slot
from cris_handoffs import explicit_slot

L="00000000-0000-4000-8000-000000000001"
REF="00000000-0000-4000-8000-000000000002"
SID="00000000-0000-4000-8000-000000000003"
NOW=datetime(2026,12,1,23,tzinfo=timezone.utc)
SLOT={"ref":REF,"zone":"America/New_York","at":"2026-12-02T20:00:00Z","approval":True,"recorded":NOW.isoformat()}

class Upkeep(unittest.TestCase):
    def test_readback_and_retry_do_not_overwrite_manual_change(self):
        records=[]; ledger={}; saves=[]
        def fetch(name,query):return {"showings":records}
        def create(lid,body):
            records.append({**body,"id":SID})
            return {"ok":True,"created":True,"lead_id":lid,"showing_id":SID}
        def run(writer):return reconcile_showing(L,SLOT,fetch,writer,ledger,lambda:saves.append(True),NOW)
        self.assertEqual(run(create),"Verified")
        self.assertEqual(records[0]["showing_at"],"2026-12-02T15:00")
        self.assertEqual(run(None),"Verified")
        records[0]["status"]="declined"
        self.assertIn("Review",run(None))
        records.clear()
        self.assertIn("Review",run(None))

    def test_lost_reply_and_conflicting_showing(self):
        records=[]; ledger={}
        def fetch(*args):return {"showings":records}
        def lost(lid,body):
            records.append({**body,"id":SID})
            raise TimeoutError()
        def run(writer):return reconcile_showing(L,SLOT,fetch,writer,ledger,lambda:None,NOW)
        with self.assertRaises(TimeoutError):run(lost)
        self.assertEqual(run(None),"Verified")
        ledger.clear(); records[0]["status"]="requested"
        self.assertIn("Review",run(None))
        self.assertEqual(len(records),1)

    def test_approval_and_fresh_cancellation(self):
        self.assertTrue(safe_confirmation("Seller confirmed the buyer showing"))
        self.assertFalse(safe_confirmation("Buyer confirmed their lender. Showing tomorrow."))
        self.assertFalse(safe_confirmation("Seller confirmed the showing but cancelled it"))
        self.assertFalse(safe_confirmation("Showing confirmed for inspection",True))
        zone=property_zone({"property_state":"NC"})
        self.assertIsNone(property_zone({"property_state":"FL"}))
        self.assertEqual(explicit_slot("Dec 2 at 3pm",zone,NOW).isoformat(),SLOT["at"].replace("Z","+00:00"))
        self.assertIsNone(explicit_slot("Dec 2 at 3pm or 4pm",zone,NOW))
        body="Seller approved the showing December 2 at 3pm"
        rows={"leo_lead_get":{"lead_id":L,"lead":{"property_state":"NC"},"related_contacts":[],"contact":{"id":"S"}},
              "leo_messages_list":{"messages":[]},"leo_appointments_list":{"appointments":[]},
              "leo_notes_list":{"notes":[{"id":REF,"leadId":L,"body":body,"createdAt":NOW.isoformat()}]}}
        get=lambda n,q:rows[n]
        self.assertTrue(fresh_slot(get,L,SLOT,NOW))
        rows["leo_messages_list"]["messages"].append({"id":"m","leadId":L,"contactId":"S","direction":"inbound","body":"It was called off","createdAt":NOW.isoformat()})
        self.assertFalse(fresh_slot(get,L,SLOT,NOW))

    def test_native_tc_proof_and_unchanged_metadata(self):
        steps=[{"slug":s,"label":s,"active":True} for s in ("welcome_call","property_listed")]
        evidence={"done_at":NOW.isoformat(),"done_by_user_id":"actual-author"}
        deal={"lead_id":L,"address":"Example","deal_type":"assignment","checklist":{"welcome_call":evidence,"old":evidence}}
        board={"deal_types":[{"slug":"assignment","checklist":steps}],"deals":[deal]}
        base=tc_snapshot(board,{},NOW)
        note={"id":REF,"leadId":L,"body":"Listing went live on the MLS."}
        self.assertTrue(tc_evidence(base,{L:[note]},[],NOW))
        note["body"]="Asked if the listing went live on the MLS."
        self.assertFalse(tc_evidence(base,{L:[note]},[],NOW))
        self.assertEqual(base["files"][L]["frozen"],{"old":evidence})
        self.assertEqual(tc_snapshot(board,base,NOW)["changes"],[])
        deal["checklist"]["property_listed"]=evidence
        new=tc_snapshot(board,base,NOW)
        self.assertEqual(new["changes"][0]["after"],evidence)
