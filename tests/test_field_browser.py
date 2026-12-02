import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from subprocess import CompletedProcess
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"deployment/oracle"))
from field_browser import browser, retryable_presubmit, run, target

LID="84b116bc-93c4-46b9-be9e-ba7892a2d45c"
VALUE="On 2026-11-23, the seller reported that some roof shingles needed repair."
FIELD="custom_fields.property_condition"

def profile():
    return {"lead_id":LID,"property_address":"14 Pine Rd, Testville, MD 20220","phone":"+12025550110",
            "phones":[{"e164":"+12025550110"}],"contact":{"id":"seller"},
            "lead":{"id":LID,"contact_id":"seller","property_line1":"14 Pine Rd","property_city":"Testville",
                    "property_state":"MD","custom_fields":{},"property_edits":{},"asking_price":None},
            "additional_details":[{"key":"property_condition","value":None},{"key":"mortgage","value":None}]}

class TestNativeFieldBrowser(unittest.TestCase):
    def exercise(self, original, snapshots, response, field=FIELD, value=VALUE, mode="write"):
        calls=[];reads=iter(snapshots)
        def fetch(name,args):
            self.assertEqual(name,"leo_lead_get")
            self.assertEqual(args,{"id":LID})
            return next(reads)
        def invoke(request,operation):
            calls.append((request,operation))
            return response
        result=run(LID,field,value,original,mode,fetch=fetch,invoke=invoke,pause=lambda _:None)
        return result,calls

    def test_empty_probe_cannot_submit(self):
        p=profile();out,calls=self.exercise(p,[p],{"state":"open","submitted":False},mode="probe")
        self.assertEqual(out,{"state":"open","submitted":False});self.assertEqual(len(calls),1)

    def test_aliases_zero_and_identity_change_protect_the_record(self):
        p=profile()
        for value in (0,False,"good"):
            other=copy.deepcopy(p);other["lead"]["property_edits"]={"condition":value}
            out,calls=self.exercise(p,[other],{});self.assertEqual(out["state"],"held");self.assertFalse(calls)
        for key in ("property_condition","condition"):
            other=copy.deepcopy(p);other["lead"][key]=False
            out,calls=self.exercise(p,[other],{});self.assertEqual(out["state"],"held");self.assertFalse(calls)
        for prop in ("phone","address","contact"):
            other=copy.deepcopy(p)
            if prop=="phone":other["phones"][0]["bad_at"]="2026-12-01"
            if prop=="address":other["property_address"]="14 Pine Rd Unit B, Testville, MD 20220"
            if prop=="contact":other["contact"]["id"]="another-contact"
            out,calls=self.exercise(p,[other],{});self.assertEqual(out["state"],"held");self.assertFalse(calls)

    def test_opaque_mutation_never_retries_and_matches_independent_reads(self):
        p=profile();saved=copy.deepcopy(p);saved["lead"]["custom_fields"]["property_condition"]=VALUE
        uncertain={"state":"unverified","submitted":True}
        out,calls=self.exercise(p,[p,p,saved],uncertain);self.assertEqual(out,{"state":"verified","submitted":True});self.assertEqual(len(calls),1)
        out,calls=self.exercise(p,[p,p,p,p],uncertain);self.assertEqual(out["state"],"unverified");self.assertEqual(len(calls),1)
        out,calls=self.exercise(p,[saved],{});self.assertEqual(out,{"state":"already_present","submitted":False});self.assertFalse(calls)

    def test_only_proven_pre_entry_browser_failures_can_be_retried(self):
        self.assertTrue(retryable_presubmit("service browser account-ready TimeoutError"))
        self.assertTrue(retryable_presubmit("native editor or current blank could not be verified"))
        for reason in ("service browser native-entry TimeoutError","native submission uncertain","visible value is protected",
                       "native field changed while the editor was open"):
            self.assertFalse(retryable_presubmit(reason))

    def test_tc_shared_profile_lock_contention_is_provably_pre_submit(self):
        with patch("field_browser.run_browser_child",return_value=CompletedProcess([],75,"","")) as invoke:
            out=browser(target(LID,FIELD,VALUE,profile()),"write")
        args=invoke.call_args.args[0]
        self.assertEqual(args[0],"/usr/bin/flock")
        self.assertTrue(any(x.endswith("/tc-submit.lock") for x in args))
        self.assertEqual(out,{"state":"held","submitted":False,"reason":"service browser is in use"})

    def test_limited_to_verified_normal_controls_and_dated_fact_class(self):
        p=profile()
        for field,value in [("list_price",123000),("custom_fields.property_condition","Replace roof"),("custom_fields.mortgage","Official payoff $15000"),("asking_price",False),("property_beds",2)]:
            with self.assertRaises(ValueError):target(LID,field,value,p)
        self.assertEqual(target(LID,"asking_price",125000,p)["value"],"125000")

    def test_changed_visible_value_prevents_typing(self):
        p=profile();out,calls=self.exercise(p,[p],{"state":"held","submitted":False,"reason":"visible value is protected"})
        self.assertEqual(out["state"],"held");self.assertFalse(out["submitted"]);self.assertEqual(len(calls),1)

if __name__=="__main__":unittest.main()
