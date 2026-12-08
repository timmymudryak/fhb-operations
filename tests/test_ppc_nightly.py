import copy
from datetime import datetime,timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"deployment/oracle"))
from ppc_decisions import classify,identity,protected
from ppc_highlevel import Closed,HighLevel,LOCATION,PIPELINE,hash_value
from ppc_nightly import check_write,reconcile,scope,run,proof,original_inquiry

LID="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
CID="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
DATE="2026-12-07T21:00:00Z"
PHONE="+15552223333"

def sample_profile():
    return {"lead_id":LID,"email":"seller@example.invalid","property_street":"123 Example Rd","contact":{"id":CID},
            "phones":[{"e164":PHONE}],"stage":{"name":"New"},"board":{"kind":"acquisition"},
            "lead":{"id":LID,"contact_id":CID,"property_unit":None}}

def customer():
    return {"id":"contact00","phone":PHONE,"email":"seller@example.invalid","address1":"123 Example Road"}

def message(text="I'm not interested in selling the house."):
    return {"id":"message1","leadId":LID,"contactId":CID,"direction":"inbound","fromE164":PHONE,"body":text,"createdAt":DATE}

def empty():
    return {"notes":[],"calls":[],"messages":[]}

def opp():
    return {"id":"opportunity00","contactId":"contact00","pipelineId":PIPELINE,"locationId":LOCATION,
            "pipelineStageId":"stagestart","updatedAt":DATE,"name":"unit test","status":"open","source":"PPC Call"}

class Vendor:
    def __init__(self):
        self.raw=opp();self.enrollment="test_only";self.mutations=0;self.safe=True;self.lose=False
    def stages(self):
        return {"Under Contract":"stageprotected","New PPC Leads":"stagestart","Not Interested":"stagedest"}
    def inventory(self,*a):return {self.raw["id"]:copy.deepcopy(self.raw)}
    def single_opportunity(self,cid,oid):return len(self.inventory())==1
    def opportunity(self,oid):return copy.deepcopy(self.raw)
    def contact(self,cid):return customer()
    def workflows(self):return {"reviewed":1}
    def harmless(self,*args):return self.safe
    def set_stage(self,oid,f,target,stages):
        self.mutations+=1;self.raw["pipelineStageId"]=stages[target]
        if self.lose:raise TimeoutError()

def reader(pro=None):
    profile=pro or sample_profile()
    def get(endpoint,args):
        if endpoint=="leo_lead_get":return profile
        key=endpoint.removeprefix("leo_").removesuffix("_list")
        if key=="leads": rows=[{"id":LID,"contactId":CID,"contactEmail":"seller@example.invalid","propertyLine1":"123 Example Rd"}]
        elif key=="contacts": rows=[{"id":CID,"phone":PHONE}]
        elif key=="messages": rows=[message()]
        else: rows=[]
        return {key:rows,"next_cursor":None}
    return get

class PPC(unittest.TestCase):
    def test_identity_requires_two_and_rejects_unit_conflict(self):
        p=sample_profile();self.assertTrue(identity(customer(),p))
        for c in ({**customer(),"address1":"123 Example Rd Unit B"},{**customer(),"email":"another@example.invalid"},{**customer(),"phone":""}):
            self.assertFalse(identity(c,p))
    def test_signed_file(self):
        p=sample_profile();p["lead"]["contract_date"]="2026-12-01";self.assertTrue(protected(p))
        p=sample_profile();p["board"]["kind"]="dispositions";self.assertTrue(protected(p))
    def test_verified_seller_callback_without_offer_is_an_opportunity(self):
        from ppc_outcomes import postponed_intent
        subject='123 Example Rd'
        rows=[('rep','Are you still interested in selling 123 Example Road?'),
              ('seller',"Yes. I'm swamped today. Can you call me back next week?")]
        self.assertTrue(postponed_intent(rows,subject))
        self.assertTrue(postponed_intent([('rep', "You're looking to sell a property on 123 Example Road?"),('seller','Yeah.'),
            ('rep','Maybe we could schedule it when you have time.'),('seller','I can give you a call back when I got, uh, time.')],subject))
        self.assertTrue(postponed_intent([('seller',"I want to sell my house. Please call me next week.")],subject,True))
        for changed in (rows[:1]+[('seller','I am busy today, please call me next week.')],
                        [('rep',"Could you refer a neighbor?"),rows[-1]],
                        rows+[('seller','I already sold it.')],
                        [('rep','Are you still interested in selling 456 Different Rd?'),rows[-1]],
                        rows+[('seller','If my sister agrees to sell.')],
                        [('seller','My neighbor wants to sell next week.')]):
            self.assertFalse(postponed_intent(changed,subject,True))
        p=sample_profile();streams=empty();streams["calls"]=[{"id":"original-call","leadId":LID,"contactId":CID,"direction":"inbound","fromE164":PHONE,"startedAt":DATE,
            "transcript":"Rep: "+rows[0][1]+"\nSeller: "+rows[1][1]}]
        self.assertEqual(classify(p,streams,None,"New PPC Leads")[0],"Opportunity")
        p["lead"].update(offer_amount="250000",offer_amount_at=DATE)
        self.assertIsNone(classify(p,streams,None,"Offer Made - Cold")[0])
        p["lead"].update(offer_amount=None,offer_amount_at=None)
        streams["messages"]=[{**message("We changed our minds."),"createdAt":"2026-12-08T00:00:00Z"}]
        self.assertIsNone(classify(p,streams,None,"New PPC Leads")[0])

    def test_outcomes_and_conflicting_later_event(self):
        p=sample_profile();s=empty();s["messages"]=[message()];self.assertEqual(classify(p,s,None,"New PPC Leads")[0],"Not Interested")
        s["messages"].append({**message("I changed my mind"),"createdAt":"2026-12-08T00:00:00Z","id":"later"})
        self.assertIsNone(classify(p,s,None,"New PPC Leads")[0])
    def test_condition_or_unidentified_author_not_actionable(self):
        p=sample_profile();s=empty();s["messages"]=[message("I don't want to sell unless you pay $660k.")]
        s["notes"]=[{"id":"note","body":"Dead, Spam","kind":"text","leadId":LID,"author":None,"createdAt":DATE}]
        self.assertIsNone(classify(p,s,None,"New PPC Leads")[0])
    def test_retained_baseline_does_not_generate_badge(self):
        s=empty();s["messages"]=[message()];dt=datetime(2026,12,8,tzinfo=timezone.utc)
        self.assertEqual(classify(sample_profile(),s,dt,"Listed")[0],"Listed")
    def test_official_api_single_mutation(self):
        api=HighLevel("unused",write_origin={"unit":"test-timer"})
        with patch.object(api,"_call") as call:
            api.set_stage("opportunity00","stage0001","Not Interested",{"Not Interested":"deststage","Under Contract":"protect123"})
            call.assert_called_once_with("/opportunities/opportunity00",stage="deststage")
            with self.assertRaises(Closed):api.set_stage("opportunity00","protect123","Not Interested",{"Not Interested":"deststage","Under Contract":"protect123"})
    def test_published_unknown_trigger_holds(self):
        api=HighLevel("unused")
        with patch.object(api,"_call",return_value={"workflowId":"workflow0","status":"published","definition":{"version":1,"triggers":[{"type":"pipeline_stage_changed"}]}}):
            self.assertFalse(api.harmless({"workflow0":[1,DATE]}, {}, ("before","after")))
    def test_stale_review_is_invalid(self):
        api=HighLevel("unused");review={"location":LOCATION,"pipeline":PIPELINE,"cleared_stage_routes":[["one","two"]],"published":{"workflow0":[1,DATE]},"reviewed_at":DATE,"evidence_sha256":"bad"}
        with patch.object(api,"_call",return_value={"workflowId":"workflow0","status":"published","definition":{"version":1,"triggers":[{"type":"unknown"}]}}):
            self.assertFalse(api.harmless({"workflow0":[2,DATE]},review,("one","two")))
    def test_end_to_end_idempotent_lost_ack_and_protected(self):
        for lost,protected_gh,protected_leo,unsafe in ((False,False,False,False),(True,False,False,False),(False,True,False,False),(False,False,True,False),(False,False,False,True)):
            with self.subTest(lost=lost,protected_gh=protected_gh,protected_leo=protected_leo,unsafe=unsafe),tempfile.TemporaryDirectory() as td:
                folder=Path(td);api=Vendor();api.lose=lost;api.safe=not unsafe
                p=sample_profile();now=datetime(2026,12,8,tzinfo=timezone.utc)
                if protected_leo:p["stage"]["name"]="Under Contract"
                if protected_gh:api.raw["pipelineStageId"]="stageprotected"
                (folder/"baseline.json").write_text(json.dumps({"opportunity00":{"inquiry":DATE,"stage":"New PPC Leads","lead":LID,"unresolved":True,"through":"2026-12-07T20:00:00Z"}}))
                def seal(f,day,value):
                    name=day+"."+uuid4().hex+".json.age"
                    (f/name).write_bytes(json.dumps(value).encode())
                    return name
                with patch("ppc_nightly.archive",side_effect=seal),patch("ppc_nightly.read_workflow_review",return_value={}),patch("ppc_nightly.runtime_receipt",return_value={"commit":"a"*40,"files":{}}):
                    first=run(api,reader(p),folder,now)
                    self.assertEqual(first["phase"],"dry_run");self.assertEqual(api.mutations,0)
                    second=run(api,reader(p),folder,now)
                    self.assertEqual(second["phase"],"pilot")
                    third=run(api,reader(p),folder,now)
                    if not (protected_gh or protected_leo or unsafe):self.assertEqual(third["phase"],"active")
                self.assertEqual(api.mutations,0 if protected_gh or protected_leo or unsafe else 1)
                self.assertEqual(second["new_or_changed"],0)
                if unsafe:self.assertEqual((first["source_holds"],first["open"]),(1,0))
    def test_live_pinned_revision_and_google_conversion(self):
        api=HighLevel("unused")
        audited=json.loads((ROOT/"deployment/oracle/ppc_workflow_audit.json").read_text())
        v={i:[a[0],DATE] for i,a in audited["workflows"].items()}
        for dest in ("Offer Made - Cold","Offer Made - Warm","Offer Made - Hot","Opportunity","Under Contract"):
            self.assertFalse(api.harmless(v,{},("New PPC Leads",dest)))
        self.assertTrue(api.harmless(v,{},("New PPC Leads","Not Interested")))
        v["8a0ba82a-d322-4f25-9fb4-ba7d0257a194"][0]+=1
        with patch.object(api,"_call",return_value={"workflowId":"unknown","status":"published","definition":{}}):
            self.assertFalse(api.harmless(v,{},("New PPC Leads","Not Interested")))
    def test_contact_response_is_minimized(self):
        api=HighLevel("unused")
        with patch.object(api,"_call",return_value={"contact":{**customer(),"locationId":LOCATION,"irrelevant_private_field":"drop"}}):
            self.assertNotIn("irrelevant_private_field",api.contact("contact00"))
    def test_updated_transcript_changes_event_hash(self):
        from ppc_nightly import events
        record={"id":"call1","leadId":LID,"contactId":CID,"transcript":None}
        def source(endpoint,args):
            k=endpoint.removeprefix("leo_").removesuffix("_list")
            return {k:[record] if k=="calls" else [],"next_cursor":None}
        before=hash_value(events(source,LID));record["transcript"]="Seller: I don't want to sell."
        self.assertNotEqual(hash_value(events(source,LID)),before)
    def test_missing_or_tampered_dry_receipt_blocks_promotion(self):
        import hashlib
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);name="2026-12-07."+"a"*32+".json.age";(base/name).write_bytes(b"test")
            rec={"sha256":hashlib.sha256(b"test").hexdigest(),"receipt":name,"environment":"env"}
            self.assertTrue(proof(base,rec,"env"));self.assertFalse(proof(base,rec,"rotated"))
            (base/name).write_bytes(b"changed")
            self.assertFalse(proof(base,rec,"env"))
    def test_original_inquiry_does_not_use_new_opportunity_for_old_contact(self):
        self.assertIsNone(original_inquiry({**opp(),"createdAt":DATE},{"dateAdded":"2026-06-01T10:00:00Z","source":"PPC Call"}))
        self.assertIsNone(original_inquiry({**opp(),"createdAt":DATE},{"dateAdded":DATE,"source":"organic"}))
        self.assertIsNotNone(original_inquiry({**opp(),"createdAt":DATE},{"dateAdded":DATE,"source":"PPC Call"}))
    def test_owner_view_escapes_evidence_and_no_private_fields_in_alert(self):
        from ppc_owner import render
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)
            (d/"state.json").write_text(json.dumps({"phase":"dry_run","last_scan":DATE,"receipt":"test-receipt"}))
            (d/"unresolved.json").write_text(json.dumps({"open":{"opportunity0":{"reason":"<script>bad</script>","leo_id":LID}}}))
            body=render(d);self.assertIn("&lt;script&gt;",body);self.assertNotIn("<script>",body);self.assertIn("https://leo.sm3marketing.com/leads/"+LID,body)
    def test_human_reviewed_exception_needs_new_evidence(self):
        cutoff=datetime(2026,12,8,tzinfo=timezone.utc);s=empty();s["messages"]=[message()]
        self.assertIsNone(classify(sample_profile(),s,cutoff,"New PPC Leads",True)[0])
        self.assertEqual(classify(sample_profile(),s,cutoff,"New PPC Leads",True,{"message1"})[0],"Not Interested")
        s["messages"].append({**message("I changed my mind"),"id":"m2","createdAt":"2026-12-07T22:10:00Z"})
        self.assertIsNone(classify(sample_profile(),s,cutoff,"New PPC Leads",True,{"message1"})[0])
    def test_address_and_unit_native_format(self):
        p=sample_profile();p.update(property_city="Charlotte",property_state="NC",property_postal_code="28202")
        self.assertTrue(identity({**customer(),"address1":"123 Example Road, Charlotte, North Carolina 28202, USA"},p))
        self.assertFalse(identity({**customer(),"address1":"123 Example Road, Charlotte, NC 28105, USA"},p))
        p["lead"]["property_unit"]="B"
        self.assertFalse(identity({**customer(),"address1":"123 Example Rd Apt A, Charlotte, NC"},p))
    def test_spoken_roles_and_third_party_sale(self):
        from ppc_outcomes import turns,outside_sale
        words="Speaker 2: This is Ben with Fast Home Buyer.\nSpeaker 1: Hello.\nSpeaker 2: You were under contract with another company.\nSpeaker 1: Yes, we already sold the house and we already moved out."
        self.assertTrue(outside_sale(turns(words),allow_implicit_subject=True))
        self.assertFalse(outside_sale(turns(words.replace("This is Ben with Fast Home Buyer.","Hello.")),allow_implicit_subject=True))
        self.assertFalse(outside_sale(turns(words+"\nSpeaker 1: Actually that contract fell through."),allow_implicit_subject=True))
    def test_human_offer_receipt_must_match_qualified_original(self):
        from ppc_outcomes import documented_rejection
        p=sample_profile();p["lead"].update(temperature="cold",offer_amount_at=DATE,offer_type="novation",offer_amount="120000.00")
        note="Offer way off from what she'd want - novation $120K - she wants $140K"
        self.assertTrue(documented_rejection(note,p))
        self.assertFalse(documented_rejection(note+" hypothetical",p))
        self.assertFalse(documented_rejection(note.replace("$120K","$100K"),p))
    def test_timing_inquiry_with_identified_rep(self):
        p=sample_profile();s=empty()
        s["messages"]=[message('I need to know what "as is" offers would look like and want time to arrange where I am moving.')]
        s["notes"]=[{"id":"note","leadId":LID,"kind":"text","author":{"userId":"real-member"},"body":"Cold, Not ready","createdAt":"2026-12-07T22:00:00Z"}]
        self.assertEqual(classify(p,s,None,"New PPC Leads")[0],"Opportunity")
    def test_negation_qualification_referral_and_subject_switch_abstain(self):
        from ppc_outcomes import outside_sale
        from ppc_decisions import note_target
        profile=sample_profile()
        for note in (
                "Dead, underwriting: Seller does not owe too much. Price is too high.",
                "Dead, FHB Passed: Not poor condition, needs price review.",
                "Dead, FHB Passed: Owner might owe too much.",
                "Dead, underwriting: My other property is underwater.",
                "Dead, opted out: My mother opted out.",
                "Dead, spam: not spam.",
                "Dead, not selling: Actually selling the other house."):
            with self.subTest(note=note):self.assertIsNone(note_target(note,profile))
        self.assertEqual(note_target("Dead, underwriting: Seller owes too much.",profile),"Owes Too Much")
        self.assertEqual(note_target("Dead, FHB Passed: The property is commercial.",profile),"Bust")
        prompt=("rep","You were under contract with another company.")
        for words in (
                "I already sold my house to another company last year. I am calling about my other property that I still want to sell.",
                "I already sold my house to another company. My other house is for sale.",
                "Hypothetically, I already sold my house to another company.",
                "I did not sell it. I already sold my mother's property to another company.",
                "I already sold my house to another company. We met at 902 Another Road."):
            with self.subTest(words=words):
                self.assertFalse(outside_sale([prompt,("seller",words)],"123 Example Rd",True))
        self.assertFalse(outside_sale([("seller","I already sold my house to another company.")],"123 Example Rd"))

    def test_disambiguate_same_number_or_rep_personal_sale(self):
        from ppc_outcomes import outside_sale
        sold=("seller","We already sold our house to another company.")
        self.assertFalse(outside_sale([("rep","I own 123 Redwood Road."),sold],"123 Birch Rd",True))
        self.assertFalse(outside_sale([("rep","I was under contract with another company."),sold],"123 Birch Rd",True))
        self.assertFalse(outside_sale([("rep","You were under contract with another company."),sold],"123 Birch Rd",False))
        self.assertTrue(outside_sale([("rep","I am following up on 123 Birch Road."),sold],"123 Birch Rd"))

    def test_only_explicit_owner_question_or_conflicting_primary_outcomes_are_owner_decisions(self):
        p=sample_profile();s=empty()
        s["messages"]=[message("I might sell later. Call me back in the spring.")]
        self.assertEqual(classify(p,s,None,"New PPC Leads")[1],"latest human or seller evidence needs interpretation")
        s["notes"]=[{"id":"n","leadId":LID,"kind":"text","author":{"userId":"rep"},"body":"Tim, can you decide whether to pursue? Seller wants a full retail exit.","createdAt":"2026-12-07T22:00:00Z"}]
        self.assertIn("requested Tim's decision",classify(p,s,None,"New PPC Leads")[1])
        s["notes"][0]["body"]="Dead, spam";s["messages"]=[{**message(),"createdAt":"2026-12-07T22:00:00Z"}]
        self.assertIn("Same-time primary sources disagree",classify(p,s,None,"New PPC Leads")[1])

    def test_second_contact_opportunity_outside_cohort_prevents_edit(self):
        api=HighLevel("unused")
        with patch.object(api,"_call",return_value={"opportunities":[opp(),{**opp(),"id":"priorcontract"}],"meta":{"total":2}}) as call:
            self.assertFalse(api.single_opportunity("contact00","opportunity00"))
            self.assertNotIn("date",call.call_args.kwargs["params"])

    def test_native_address_country_zip_and_direction_without_ignoring_unit(self):
        from ppc_decisions import addresses,clean_address
        p=sample_profile();p.update(property_street="123 Example Road S W, Charlotte, NC 28202, USA",property_city="Charlotte",property_state="NC",property_postal_code="28202")
        self.assertIn(clean_address("123 Example Rd SW, Charlotte NC 28202-1000"),addresses(p))
        self.assertIn(clean_address("123 Example Rd SW"),addresses(p))
        self.assertNotIn(clean_address("124 Example Rd SW"),addresses(p))
        self.assertNotIn(clean_address("123 Example Rd NE"),addresses(p))
    def test_only_exact_previously_evidenced_email_disagreement_is_reusable(self):
        import hashlib
        p=sample_profile();c={**customer(),"email":"alternate@example.invalid"}
        def sha(x):return hashlib.sha256(x.encode()).hexdigest()
        b={"ghl_contact":c["id"],"leo_lead":LID,"leo_contact":CID,"source_phone_sha":sha("5552223333"),
           "reviewed_email_variance":{"ghl_email":sha(c["email"]),"leo_email":sha(p["email"]),"native_street":sha("123 example rd")}}
        self.assertTrue(identity(c,p,b,DATE,True))
        self.assertFalse(identity(c,p,b,DATE,False))
        self.assertFalse(identity({**c,"email":"changed@example.invalid"},p,b,DATE,True))
        self.assertFalse(identity({**c,"address1":"125 Example Road"},p,b,DATE,True))

    def test_original_inbound_call_minute_corroborates_only_the_verified_old_phone(self):
        from ppc_nightly import match_seller
        import hashlib
        p=sample_profile();p["lead"]["created_at"]="2026-12-08T12:00:00Z"
        c={**customer(),"email":"","address1":""}
        b={"ghl_contact":c["id"],"leo_lead":LID,"leo_contact":CID,"source_phone_sha":hashlib.sha256(b"5552223333").hexdigest()}
        call={"id":"inbound","leadId":LID,"contactId":CID,"direction":"inbound","fromE164":PHONE,"startedAt":"2026-12-07T21:00:32Z"}
        def read(kind,args):return {"calls":[call],"next_cursor":None}
        self.assertEqual(match_seller(read,c,p,b,DATE,True,"PPC Call"),(None,"inbound"))
        self.assertIsNotNone(match_seller(read,c,p,b,DATE,True,"Home Page Survey")[0])
        call["fromE164"]="+15554445555"
        self.assertIsNotNone(match_seller(read,c,p,b,DATE,True,"PPC Call")[0])

    def test_original_native_call_crossing_minute_requires_all_pinned_ids_and_dates(self):
        from ppc_nightly import match_seller
        import hashlib
        p=sample_profile();p["lead"]["created_at"]="2026-12-07T20:59:11.250Z"
        c={**customer(),"email":"","address1":""}
        original="2026-12-07T21:00:25Z"
        call={"id":"archived-call","leadId":LID,"contactId":CID,"direction":"inbound","fromE164":PHONE,
              "startedAt":"2026-12-07T20:59:11.140Z"}
        binding={"ghl_contact":c["id"],"leo_lead":LID,"leo_contact":CID,"source_phone_sha":hashlib.sha256(b"5552223333").hexdigest(),
                 "original_inbound_call":{"id":call["id"],"at":call["startedAt"],"native_created":p["lead"]["created_at"],"opportunity_created":original}}
        def read(kind,args):return {"calls":[call],"next_cursor":None}
        self.assertEqual(match_seller(read,c,p,binding,original,True,"PPC Call",original),(None,call["id"]))
        for edited in ({"id":"replacement"},{"at":"2026-12-07T20:59:20Z"},{"native_created":None},{"opportunity_created":None}):
            changed={**binding,"original_inbound_call":{**binding["original_inbound_call"],**edited}}
            self.assertIsNotNone(match_seller(read,c,p,changed,original,True,"PPC Call",original)[0])
        self.assertIsNotNone(match_seller(read,c,p,binding,original,False,"PPC Call",original)[0])

    def test_semantic_proposal_cannot_release_a_stage_or_owner_alert(self):
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td);api=Vendor();base=reader();now=datetime(2026,12,8,tzinfo=timezone.utc)
            (folder/"baseline.json").write_text(json.dumps({"opportunity00":{"inquiry":DATE,"stage":"New PPC Leads","lead":LID,"unresolved":True,"through":"2026-12-07T20:00:00Z"}}))
            def unknown(endpoint,args):
                if endpoint=="leo_messages_list":return {"messages":[message("Maybe call Friday.")],"next_cursor":None}
                return base(endpoint,args)
            def seal(f,day,value):
                name=day+"."+uuid4().hex+".json.age";(f/name).write_bytes(json.dumps(value).encode());return name
            advice={"status":"proposal","reason":"supported","suggested_stage":"Not Interested","citations":[]}
            with patch("ppc_nightly.archive",side_effect=seal),patch("ppc_nightly.read_workflow_review",return_value={}),patch("ppc_nightly.advisory_review",return_value=advice),patch("ppc_nightly.runtime_receipt",return_value={"commit":"a"*40,"files":{}}):
                for j in range(2):report=run(api,unknown,folder,now)
            self.assertEqual(api.mutations,0);self.assertEqual(report["new_or_changed"],0)
            state=json.loads((folder/"state.json").read_bytes())
            self.assertEqual(state["advisory_proposals"]["opportunity00"],advice)
            self.assertEqual(state["dry_run"]["eligible"],{})

    def test_model_correction_has_its_own_no_write_preflight_and_verified_pilot(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td);api=Vendor();base=reader();now=datetime(2026,12,8,tzinfo=timezone.utc)
            (folder/"baseline.json").write_text(json.dumps({"opportunity00":{"inquiry":DATE,"stage":"New PPC Leads","lead":LID,"unresolved":True,"through":"2026-12-07T20:00:00Z"}}))
            def unknown(endpoint,args):
                return {"messages":[message("Unstructured test input")],"next_cursor":None} if endpoint=="leo_messages_list" else base(endpoint,args)
            def seal(f,day,value):
                name=day+"."+uuid4().hex+".json.age";(f/name).write_bytes(json.dumps(value).encode());return name
            advice={"status":"proposal","reason":"supported","suggested_stage":"Not Interested","citations":[],"provider_receipt":{"fixture":True}}
            gate={"stage":"Not Interested","model":{"model":"fixture"},"calibration_sha256":"a"*64,"refs":[("seller_text","message1")]}
            reviewers=(SimpleNamespace(unavailable="not_enrolled"),SimpleNamespace(release_context=lambda:{"fixture":True}))
            with patch("ppc_nightly.archive",side_effect=seal),patch("ppc_nightly.read_workflow_review",return_value={}),patch("ppc_nightly.advisory_review",return_value=advice),patch("ppc_nightly.approval_for",return_value=gate),patch("ppc_openai_review.verify_provider_receipt",return_value=True,create=True),patch("ppc_nightly.runtime_receipt",return_value={"commit":"a"*40,"files":{}}):
                run(api,unknown,folder,now,reviewers);self.assertEqual(api.mutations,0)
                state=json.loads((folder/"state.json").read_bytes());sg=next(iter(state["semantic_gates"].values()))
                self.assertTrue(sg["dry_run"]["eligible"]);self.assertNotIn("pilot",sg)
                run(api,unknown,folder,now,reviewers);self.assertEqual(api.mutations,1)
                state=json.loads((folder/"state.json").read_bytes());sg=next(iter(state["semantic_gates"].values()))
                self.assertEqual(sg["pilot"]["opportunity"],"opportunity00")
                run(api,unknown,folder,now,reviewers);self.assertEqual(api.mutations,1)

    def test_mislabeled_rep_or_voicemail_cannot_be_seller_testimony(self):
        from ppc_outcomes import turns
        self.assertFalse(turns("Rep: Hi.\nSeller: This is Ben with Fast Home Buyer."))
        self.assertFalse(turns("Rep: Hello?\nSeller: Please leave a message after the tone."))

    def test_incomplete_census_rejected(self):
        api=HighLevel("unused")
        with patch.object(api,"_call",return_value={"opportunities":[opp()],"meta":{"total":2}}):
            with self.assertRaises(Closed):api.inventory(0,1)
    def test_reconcile_preserves_contact_fields(self):
        api=Vendor();before=api.raw.copy();before.pop("pipelineStageId");before.pop("updatedAt")
        api.raw.update(pipelineStageId="stagedest",name="changed during write")
        self.assertNotEqual(reconcile(api,"opportunity00",{"stage_id":"stagedest","before":before}),"verified")

if __name__=="__main__":unittest.main()
