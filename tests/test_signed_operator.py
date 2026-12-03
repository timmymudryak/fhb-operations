"""Exercise the same decision admission and recovery used by the Nucleus reviewer."""
from contextlib import ExitStack
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"outputs/FHB Operations Studio/engine"))
import signed_desk
import signed_operator
from deal_evidence import captured_record,fingerprint,ownership_current,record_index,TIM_LEO_ID
from run import read_json,save_json


class Review(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        root=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.work=root/"runtime"/"signed-desk"
        self.history=root/"decisions"
        for module in (signed_desk,signed_operator):
            stack.enter_context(patch.object(module,"WORK",self.work))
            stack.enter_context(patch.object(module,"STATE",self.work.parent))
        stack.enter_context(patch.object(signed_desk,"DECISIONS",self.history))
        stack.enter_context(patch.object(signed_operator,"publish"))
        self.render=stack.enter_context(patch.object(signed_desk,"render_deals",return_value="published"))
        self.key=str(uuid4())
        self.ref=str(uuid4())
        stamp="2026-11-28T18:00:00Z"
        facts={"deal":{"address":"Practice property","stage":"Signed"},"texts":[
            {"id":self.ref,"createdAt":stamp,"body":"The lender needs the corrected rider."},
            {"id":str(uuid4()),"createdAt":stamp,"body":"Account number 123456789"}]}
        feeds={k:{"sha256":fingerprint(v)} for k,v in facts.items()}
        check={"schema":1,"complete":True,"fingerprint":fingerprint(feeds),"feeds":feeds,"record_index":record_index(facts,self.key)}
        census={"captured_at":stamp,"deals":[{"id":self.key,"address":"Practice property","parked":False}],
                "tasks":[{"lead_id":self.key,"title":"Follow up with seller/agent"}],"deal_evidence":{self.key:check}}
        save_json(self.work.parent/"sources/leo.json",census)
        save_json(self.work/"review-input.json",{"captured_at":stamp,"cases":{self.key:facts},"changes":{self.key:[]}})
        row={"lead_id":self.key,"route":"Cris intervention","action":"Obtain the lender's written clearance.",
             "fingerprint":check["fingerprint"],"checkpoint":"Before the target closing","proof":"Written funding release.",
             "basis":"The lender requested a corrected rider.","waiting_on":"Lender","escalation":"Different price needs Tim.",
             "references":[{"type":"texts","id":self.ref,"at":stamp}]}
        self.payload={"operator":{"id":"reviewer","name":"Practice Reviewer"},"request_id":str(uuid4()),"decision":row}

    def test_private_excerpts_and_signed_in_reviewer(self):
        self.assertEqual(len(signed_operator.queue()["cases"]),1)
        detail=signed_operator.queue(self.key)
        self.assertNotIn("123456789",str(detail))
        self.assertTrue(any("corrected rider" in (r["excerpt"] or "") for r in detail["sources"]))
        first=signed_operator.save(self.payload)
        self.assertEqual(first["verified"],1)
        self.assertEqual(signed_operator.queue()["cases"],[])
        saved=signed_desk.reviewed()[self.key]
        self.assertEqual(saved["owner"],"Cris Santos")
        self.assertEqual(saved["reviewed_by"],{"id":"reviewer","name":"Practice Reviewer"})
        self.assertEqual(signed_operator.save(self.payload),first)
        self.assertEqual(self.render.call_count,1)
        self.payload["decision"]["action"]="A different action"
        with self.assertRaisesRegex(ValueError,"different decision"):signed_operator.save(self.payload)

    def test_optional_visibility_preserves_seller_and_rejects_unsubstantiated_tim(self):
        row=self.payload['decision']
        row.update(route='Waiting on third party',owner='Seller',tim_visibility='Tim may review the denied access if he chooses.')
        self.assertTrue(ownership_current(row))
        row['additional']=[{'route':'Tim decision','owner':'Tim Mudryak','action':'Decide the access route.',
                            'checkpoint':'Before scheduling','proof':'Written decision.'}]
        self.assertFalse(ownership_current(row))
        with self.assertRaisesRegex(ValueError,'his own dated'):
            signed_operator.save(self.payload)
        row['additional']=[]
        row['owner']='Tim'
        with self.assertRaisesRegex(ValueError,'his own dated'):
            signed_operator.save(self.payload)
        row['owner']='Seller'
        signed_operator.save(self.payload)
        saved=signed_desk.reviewed()[self.key]
        self.assertEqual((saved['owner'],saved['tim_visibility'],saved['additional']),('Seller',row['tim_visibility'],[]))

    def test_verified_voluntary_choice_can_be_recorded_as_a_secondary_decision(self):
        row=self.payload['decision']
        ref=row['references'][0]
        original="I'll handle the lender negotiation."
        native={'id':self.ref,'createdAt':ref['at'],'body':original,'sentBy':{'id':TIM_LEO_ID},
                'direction':'outbound','purpose':'manual','logged':False,'isReaction':False}
        fields=('id','createdAt','body')
        source=captured_record('texts',native,fields)
        self.assertEqual(source['tim_statements'],[original])
        for changes in ({'sentBy':{'id':'rep'}},{'body':'Cris says '+original},{'logged':True},
                        {'body':"I'll handle it if the seller calls."},{'direction':'inbound'},{'purpose':'campaign'}):
            self.assertNotIn('tim_statements',captured_record('texts',{**native,**changes},fields))
        row['additional']=[{'route':'Tim decision','owner':'Tim Mudryak','action':'Take the lender negotiation.',
                            'checkpoint':'Before closing','proof':'Written lender response.',
                            'tim_opt_in':{**ref,'quote':original}}]
        with self.assertRaisesRegex(ValueError,'original does not verify'):
            signed_operator.save(self.payload)
        saved=read_json(self.work/'review-input.json')
        saved['cases'][self.key]['texts'][0]=source
        save_json(self.work/'review-input.json',saved)
        signed_operator.save(self.payload)
        reviewed=signed_desk.reviewed()[self.key]
        self.assertTrue(ownership_current(reviewed))
        self.assertEqual(reviewed['additional'][0]['tim_opt_in'],{**ref,'quote':original})

    def test_retries_a_partial_publication_once(self):
        self.render.side_effect=[RuntimeError("n8n unavailable"),"recovered"]
        with self.assertRaises(RuntimeError):signed_operator.save(self.payload)
        self.assertEqual(len(list(self.history.glob("*.json"))),1)
        self.assertNotEqual(read_json(self.work/"review-input.json")["cases"],{})
        self.assertEqual(signed_operator.save(self.payload)["run"],"recovered")
        self.assertEqual(signed_operator.save(self.payload)["run"],"recovered")
        self.assertEqual(self.render.call_count,2)
        self.assertEqual(len(list(self.history.glob("*.json"))),1)

    def test_stale_or_unrelated_sources_leave_the_case_open(self):
        self.payload["decision"]["references"][0]["id"]=str(uuid4())
        with self.assertRaises(ValueError):signed_operator.save(self.payload)
        self.payload["decision"]["references"][0]["id"]=self.ref
        self.payload["decision"]["fingerprint"]="previous"
        with self.assertRaises(ValueError):signed_operator.save(self.payload)
        self.assertEqual(len(signed_operator.queue()["cases"]),1)
        self.assertFalse(list(self.history.glob("*.json")))
