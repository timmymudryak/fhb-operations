import copy
from datetime import datetime,timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"deployment/oracle"))
from ppc_decisions import classify,identity,protected
from ppc_highlevel import Closed,HighLevel,LOCATION,PIPELINE,hash_value
from ppc_nightly import check_write,reconcile,scope,run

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
        self.raw=opp();self.mutations=0;self.safe=True;self.lose=False
    def stages(self):
        return {"Under Contract":"stageprotected","New PPC Leads":"stagestart","Not Interested":"stagedest"}
    def inventory(self,*a):return {self.raw["id"]:copy.deepcopy(self.raw)}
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
        api=HighLevel("unused")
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
                (folder/"baseline.json").write_text(json.dumps({"opportunity00":{"inquiry":DATE,"stage":"New PPC Leads","lead":LID,"unresolved":True,"through":DATE}}))
                with patch("ppc_nightly.archive",return_value="receipt.age"),patch("ppc_nightly.read_workflow_review",return_value={}):
                    first=run(api,reader(p),folder,now);second=run(api,reader(p),folder,now)
                self.assertEqual(api.mutations,0 if protected_gh or protected_leo or unsafe else 1)
                self.assertEqual(second["new_or_changed"],0)
                if unsafe:self.assertEqual(first["open"],1)
    def test_incomplete_census_rejected(self):
        api=HighLevel("unused")
        with patch.object(api,"_call",return_value={"opportunities":[opp()],"meta":{"total":2}}):
            with self.assertRaises(Closed):api.inventory(0,1)
    def test_reconcile_preserves_contact_fields(self):
        api=Vendor();before=api.raw.copy();before.pop("pipelineStageId");before.pop("updatedAt")
        api.raw.update(pipelineStageId="stagedest",name="changed during write")
        self.assertNotEqual(reconcile(api,"opportunity00",{"stage_id":"stagedest","before":before}),"verified")

if __name__=="__main__":unittest.main()
