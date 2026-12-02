import copy
import sys
import unittest
from datetime import datetime,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"deployment/oracle"))
from showing_outcomes import matching,proof,trusted,maintain
from tc_writer import contemporaneous

class ShowingOutcomes(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,2,18,0,tzinfo=timezone.utc)
        self.provider={"contact":"p","from":"provider","to":"office","conversation":"thread"}
        base={"contactId":"p","fromE164":"provider","toE164":"office","conversationId":"thread","direction":"inbound","status":"received"}
        self.confirm={**base,"id":"c","createdAt":"2026-11-30T19:00:00Z","body":"SHOWING CONF Tue 12/1 4:30P-5:15\r\n12 Pine Road, Sample\r\nInfo: https://home.appt.show/abc"}
        self.done={**base,"id":"d","createdAt":"2026-12-01T23:00:00Z","body":"The agent indicated that their Tue, 12/1 4:30 PM Showing on your property is finished. More info https://home.appt.show/xyz"}
        self.rows=[self.confirm,self.done]
        self.board={"deals":[{"lead_id":"l","address":"12 Pine Rd, Sample, MN 55001"}]}
        self.show={"id":"s","lead_id":"l","showing_at":"2026-12-01T16:30","status":"approved","note":None,"platform":None}
        self.seller={"id":"r","leadId":"l","contactId":"seller","direction":"outbound","status":"delivered","createdAt":"2026-11-30T20:00:00Z","body":"We have a showing for Tuesday, December 1, 2026 4:30 PM - 5:15 PM"}
        self.profile={"lead_id":"l","lead":{"property_line1":"12 Pine Rd","property_city":"Sample","property_state":"MN"},"contact":{"id":"seller"}}
    def fetch(self,name,args):
        return {"leo_lead_get":self.profile,"leo_lead_showings_list":{"showings":[self.show]},"leo_messages_list":{"messages":[self.seller],"next_cursor":None}}[name]
    def make(self):return proof(self.fetch,self.board,self.rows,self.done,self.provider,self.now)
    def test_exact_match_and_provenance(self):
        self.assertTrue(trusted(self.done,self.provider));self.assertFalse(trusted({**self.done,"logged":True},self.provider))
        self.assertEqual(self.make()[3],["c","d","r"]);self.assertEqual(set(self.make()[2]),{"platform","note"})
    def test_ambiguous_platform_and_units(self):
        self.rows.append({**self.confirm,"body":self.confirm["body"].replace("12 Pine","13 Pine")})
        self.assertIsNone(self.make());self.rows.pop()
        self.profile["lead"]["property_unit"]="4A";self.assertIsNone(self.make())
    def test_existing_or_contradictory(self):
        for field,value in (("status","declined"),("note","human entry"),("notes",[{"id":"one"}]),("platform","Other")):
            with self.subTest(field=field):
                old=copy.deepcopy(self.show);self.show[field]=value;self.assertIsNone(self.make());self.show=old
        self.seller["contactId"]="different";self.assertIsNone(self.make())
    def test_late_seller_contradiction_holds_write_and_flags_existing_one(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        late = {**self.seller, "id": "denial", "direction": "inbound", "status": "received",
                "createdAt": "2026-12-02T00:00:00Z", "body": "They were turned away."}
        seller_rows = [self.seller, late]
        def fetch(name, args):
            if name == "leo_messages_list":
                return {"messages": self.rows if "contact_id" in args else seller_rows, "next_cursor": None}
            return self.fetch(name, args)
        self.assertIsNone(proof(fetch, self.board, self.rows, self.done, self.provider, self.now))
        for changes in ({"contactId":"other"}, {"leadId":"other"}, {"logged":True}, {"createdAt":"2026-11-29T20:00:00Z"}):
            seller_rows[1] = {**late, **changes}
            self.assertIsNotNone(proof(fetch, self.board, self.rows, self.done, self.provider, self.now))
        seller_rows[1] = late
        entry = {"lead":"l","showing":"s","before":self.show,"state":"Verified"}
        book = {"d": entry}
        with TemporaryDirectory() as tmp, patch("showing_outcomes.update") as writer:
            for _ in range(2):
                result = maintain(Path(tmp), fetch, self.board, self.now,
                                  lambda p, default: self.provider if "provider" in p.name else book,
                                  lambda p, data: None)
                self.assertEqual(result["review"], 1)
            self.assertEqual(entry["review_sources"], ["denial"])
            writer.assert_not_called()

    def test_historical_ticks_and_date_boundaries(self):
        for stamp,allow in [("2026-12-02T17:54:00Z",True),("2026-12-01T18:00:00Z",False),("2026-12-02T18:30:00Z",False),(None,False)]:
            self.assertEqual(contemporaneous(stamp,self.now,{"property_state":"MN"}),allow)
        self.assertFalse(contemporaneous("2026-12-02T05:58:00Z",datetime(2026,12,2,6,5,tzinfo=timezone.utc),{"property_state":"MN"}))
