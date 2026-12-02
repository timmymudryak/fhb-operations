import copy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deployment" / "oracle"))
from field_evidence import extract, history_window, refresh_candidate, scan, subject


NOW = datetime(2026, 6, 5, 17, tzinfo=timezone.utc)
AT = "2026-06-05T12:34:00Z"
PHONE = "+12025550110"
LID, CONTACT = "lead-1", "seller-1"


def message(body, mid="m1", stamp=AT):
    return dict(id=mid, leadId=LID, contactId=CONTACT, createdAt=stamp, direction="inbound",
                status="received", isOptOut=False, isReaction=False, logged=False,
                fromE164=PHONE, conversationId="thread", body=body)


def call(transcript):
    return dict(id="c1", leadId=LID, contactId=CONTACT, startedAt=AT, direction="outbound",
                toE164=PHONE, transcript=transcript)


class Fixture:
    def __init__(self):
        self.feeds = {"messages":[message("14 Pine Road. My asking price is $150,000.")],
                      "calls":[call("Rep: Is this your property at 14 Pine Road?\nSeller: My asking price is $150,000.")],
                      "notes":[]}
        self.profile = {"lead_id":LID, "property_address":"14 Pine Rd, Testville, MD", "delivered_at":AT,
                        "phone":PHONE, "contact":{"id":CONTACT}, "phones":[{"e164":PHONE}],
                        "lead":{"id":LID, "contact_id":CONTACT, "property_line1":"14 Pine Road",
                                "property_city":"Testville", "property_state":"MD", "asking_price":None,
                                "property_beds":None,"property_year_built":None, "custom_fields":{},
                                "property_edits":{}, "property_facts":{}},
                        "additional_details":[{"key":"mortgage","value":None}]}
        self.requests=[]

    def fetch(self,name,args):
        self.requests.append((name,args))
        if name=="leo_lead_get":return copy.deepcopy(self.profile)
        if name=="leo_leads_list":return {"leads":[],"next_cursor":None}
        feed=name.split("_")[1]
        return {feed:copy.deepcopy(self.feeds[feed]),"next_cursor":None}

    def scan(self):return scan(self.fetch,NOW,{})


class TestFields(unittest.TestCase):
    def test_verified_ask_replay_and_changed_latest_price(self):
        x=Fixture();s=x.scan();self.assertTrue(s["coverage"]["complete"])
        cand,=s["candidates"];self.assertEqual(cand["value"],150000)
        self.assertEqual({r["type"] for r in cand["sources"]},{"calls","messages"})
        self.assertEqual(refresh_candidate(x.fetch,NOW,cand),cand)
        self.assertTrue(all(q.get("lead_id")==LID for name,q in x.requests[-4:] if name!="leo_lead_get"))
        forged={**cand,"value":22222};self.assertIsNone(refresh_candidate(x.fetch,NOW,forged))
        x.feeds["messages"].append(message("Actually, my bottom line is $170k.","m2","2026-06-05T13:00:00Z"))
        self.assertIsNone(refresh_candidate(x.fetch,NOW,cand))

    def test_false_and_zero_are_protected(self):
        for val in [False,0,100000,"150000.00"]:
            x=Fixture();x.profile["lead"]["asking_price"]=val
            self.assertFalse(x.scan()["candidates"])
        x=Fixture();x.profile["lead"]["property_edits"]["asking_price"]=0
        self.assertFalse(x.scan()["candidates"])

    def test_only_verified_primary_seller_and_exact_unit(self):
        x=Fixture();x.feeds["calls"][0]["contactId"]="agent"
        self.assertFalse(x.scan()["candidates"])
        x=Fixture();x.feeds["messages"][0]["fromE164"]="+12025550111"
        self.assertFalse(x.scan()["candidates"])
        x=Fixture();x.profile["lead"]["property_unit"]="4B"
        self.assertFalse(x.scan()["candidates"])
        self.assertTrue(subject(x.profile,"This is 14 Pine Road, unit 4B."))
        self.assertFalse(subject(x.profile,"At 14 Pine Road, unit 4C."))
        self.assertFalse(subject(x.profile,"14 Pine Road unit 4B and 11 Elm Road"))

    def test_only_seller_turns_and_human_note_corroboration(self):
        x=Fixture();x.feeds["calls"]=[call("Rep: 14 Pine Road. My asking price is $150,000.\nSeller: Who is this?")]
        self.assertFalse(x.scan()["candidates"])
        x.feeds["notes"]=[dict(id="n1",leadId=LID,kind="text",createdAt=AT,author={"id":"employee"},
                               body="14 Pine Road\nAsking price: $150,000")]
        self.assertEqual(x.scan()["candidates"][0]["value"],150000)
        x.feeds["notes"][0]["body"]="AI summary\n"+x.feeds["notes"][0]["body"]
        self.assertFalse(x.scan()["candidates"])

    def test_mortgage_not_payoff_and_parcel_must_agree(self):
        x=Fixture();x.feeds["messages"]=[message("14 Pine Road. My mortgage balance is $55,000.")]
        x.feeds["calls"]=[call("Rep: 14 Pine Road?\nSeller: Our mortgage balance is $55,000.")]
        c,=x.scan()["candidates"]
        self.assertEqual(c["field"],"custom_fields.mortgage")
        self.assertIn("$55,000.00",c["value"])
        x.profile["additional_details"][0]["value"]=False
        self.assertFalse(x.scan()["candidates"])
        x=Fixture();x.feeds["messages"]=[message("14 Pine Road. It has 3 bedrooms.")];x.feeds["calls"]=[]
        owner={"match":"matched","source":"BatchData","at":AT,"beds":3,"details":{"apn":"test parcel"}}
        x.profile["lead"]["property_facts"]={"owner":owner}
        c,=x.scan()["candidates"];self.assertEqual(c["field"],"property_beds")
        owner["listingDetails"]={"beds":4}
        self.assertIsNone(refresh_candidate(x.fetch,NOW,c))

    def test_address_in_earlier_same_thread_only(self):
        x=Fixture();x.feeds["messages"]=[message("14 Pine Road.",mid="address",stamp="2026-06-05T10:00:00Z"),message("My asking price is $150,000.")]
        c,=x.scan()["candidates"]
        self.assertIn("same_conversation_address_source",next(r for r in c["sources"] if r["type"]=="messages"))
        x.feeds["messages"].insert(1,message("I also own 27 Walnut Drive.",mid="new-address",stamp="2026-06-05T11:00:00Z"))
        self.assertFalse(x.scan()["candidates"])

    def test_incomplete_scan_does_not_advance_cursor(self):
        x=Fixture()
        for bad in ("missing","repeated"):
            def broken(name,args):
                if name=="leo_calls_list":
                    return {"calls":[]} if bad=="missing" else {"calls":[],"next_cursor":"bad"}
                return x.fetch(name,args)
            r=scan(broken,NOW,{"cursor":AT})
            self.assertFalse(r["coverage"]["complete"]);self.assertEqual(r["cursor"],AT)

    def test_archived_uw_only_corroborates_matched_direct_event(self):
        x=Fixture();x.feeds["calls"]=[]
        root="1780657200.000001";reply="1780662810.000001"
        msg={"ts":reply,"user":"U09KEPCUTB3","text":"asking $150k"}
        archive={LID:[dict(lead_id=LID,contact_id=CONTACT,phone=PHONE,channel="C0B92TL2H2S",
                           address=x.profile["property_address"],thread_ts=root,
                           messages=[{"ts":root,"user":"U09KEPCUTB3","text":x.profile["property_address"]},msg])]}
        c,=scan(x.fetch,NOW,{},underwriting=archive)["candidates"]
        self.assertIn("slack_underwriting",[r["type"] for r in c["sources"]])
        self.assertEqual(c,refresh_candidate(x.fetch,NOW,c,underwriting=archive))
        msg["text"]="asking $145k"
        self.assertIsNone(refresh_candidate(x.fetch,NOW,c,underwriting=archive))
        x.feeds["messages"]=[]
        self.assertFalse(scan(x.fetch,NOW,{},underwriting=archive)["candidates"])

    def test_short_seller_answer_requires_the_unambiguous_prior_question(self):
        x=Fixture()
        x.feeds["calls"]=[call("Rep: Are we discussing 14 Pine Road?\nSeller: Yes.\nRep: What is your asking price?\nSeller: $150,000.")]
        self.assertEqual(x.scan()["candidates"][0]["value"],150000)
        x.feeds["calls"]=[call("Rep: Is that for 14 Pine Road?\nSeller: Yes.\nRep: What is your loan balance?\nSeller: $150,000.")]
        self.assertFalse(x.scan()["candidates"])
        self.assertFalse(subject(x.profile,"14 Pine Road, Othercity, NY 10001"))
        self.assertFalse(subject(x.profile,"14 Pine Road #8B"))

    def test_historical_checkpoint_requires_real_named_originals_and_native_blank(self):
        lid="84b116bc-93c4-46b9-be9e-ba7892a2d45c"
        x=Fixture();x.profile["lead_id"]=x.profile["lead"]["id"]=lid
        x.profile["additional_details"].append({"key":"property_condition","value":None})
        x.feeds["messages"]=[]
        x.feeds["calls"]=[{**call("Rep: This is for 14 Pine Road?\nSeller: Yes, a few shingles are missing."),"leadId":lid}]
        root="1780657200.000001";ref="1780662810.000001"
        slack={lid:[dict(lead_id=lid,contact_id=CONTACT,phone=PHONE,channel="C0B92TL2H2S",
                    address=x.profile["property_address"],thread_ts=root,
                    messages=[{"ts":root,"user":"U09KEPCUTB3","text":x.profile["property_address"]},
                              {"ts":ref,"user":"U09KEPCUTB3","text":"The roof has a few shingles that need to be replaced."}])]}
        entry={"lead_id":lid,"since":"2026-05-15T00:00:00Z","witnesses":[{"type":"calls","id":"c1"},{"type":"slack_underwriting","id":ref}]}
        seed={"version":1,"records":[entry]}
        def go():return scan(x.fetch,NOW,{},underwriting=slack,replay=seed)
        c,=go()["candidates"];self.assertEqual(c["value"],"On 2026-06-05, the seller reported that some roof shingles needed repair.")
        self.assertEqual(c,refresh_candidate(x.fetch,NOW,c,underwriting=slack))
        entry["witnesses"][0]["id"]="c9";self.assertFalse(go()["candidates"]);entry["witnesses"][0]["id"]="c1"
        x.profile["lead"]["property_edits"]["condition"]="light repairs"
        self.assertFalse(go()["candidates"])
        entry["value"]="unverified";self.assertFalse(go()["coverage"]["complete"])

    def test_completed_or_hypothetical_shingle_damage_is_not_applied(self):
        for text in ["A few shingles are missing but I already repaired them.","There are no missing shingles.",
                     "Suppose some shingles were missing."]:
            self.assertNotIn(("property_condition","Some roof shingles need repair."),extract(text,NOW.year))

    def test_historical_trip_resumes_next_day(self):
        no_seeds={"version":1,"records":[]};calls=[]
        def fetch(name,args):
            calls.append(args)
            return {"leads":[],"next_cursor":"second-page"}
        one=history_window(fetch,NOW,{},no_seeds)
        self.assertEqual(history_window(fetch,NOW,{"historical":one},no_seeds),one)
        history_window(fetch,NOW+timedelta(days=1),{"historical":one},no_seeds)
        self.assertEqual(len(calls),2);self.assertEqual(calls[1]["cursor"],"second-page")
        self.assertEqual(calls[0]["archived"],"any")

    def test_no_implicit_price_or_incomplete_subject_facts(self):
        for phrase in ["I want $150k net","We are asking $100k to $115k","It has 4",
                       "My asking price is $4k if you close Friday","My official payoff is $50,000",
                       "Sold for $150,000","cash offer $50,000","It was built in 2028"]:
            self.assertEqual(extract(phrase,NOW.year),[],phrase)


if __name__=="__main__":unittest.main()
