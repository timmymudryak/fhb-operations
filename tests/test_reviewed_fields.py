import copy
import hashlib
import json
from pathlib import Path
import os
import sys
import types
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"deployment/oracle"))
import reviewed_fields as rf
import field_browser as browser
from test_field_browser import profile, LID

class ReviewedTest(unittest.TestCase):
    def setup_rows(self):
        p=profile();p['owners']={'acquisitions':{'user_id':'primary'}};owner=rf.canonical(p['owners'])
        for f,label in rf.LABELS.items():
            key=f.split('.')[1];rows=[r for r in p['additional_details'] if r['key']==key]
            if not rows:p['additional_details'].append({'key':key,'label':label,'value':None})
            else:rows[0]['label']=label
        second='5557c4b0-2b1a-46e1-9dbb-77dd576b515e'
        slots=[]
        for lid in (LID,second):
            for f in rf.LABELS:
                r={'lead_id':lid,'contact_id':'seller','address':p['property_address'],'phone':p['phone'],'field':f,'value':'A dated reviewed value.',
                   'before':None,'event_at':'2026-12-02T00:00:00Z','call':{'original_sha256':'original','started_at':'2026-12-02T00:00:00Z','ranges':[[1,2]]},
                   'slack':{'refs':[{'ts':'a'}]}}
                r['fingerprint_sha256']=rf.canonical(r);slots.append(r)
        return p,slots,owner

    def test_only_six_exact_values_and_current_owners_are_accepted(self):
        p,rows,owner=self.setup_rows()
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)
            f=directory/'reviewed-six-native-text-fields.json';f.write_text(json.dumps({'schema':1,'rows':rows}));f.chmod(0o600)
            with patch.object(rf,'folder',return_value=directory),patch.object(rf,'PACKAGE_HASH',rf.sha(f.read_bytes())),patch.object(rf,'OWNER_HASH',{'original':owner}):
                self.assertEqual(rf.load(),rows)
                r=next(x for x in rows if x['field']=='custom_fields.reason_for_selling');fp=r['fingerprint_sha256']
                req=browser.target(LID,r['field'],r['value'],p,review_fp=fp)
                self.assertEqual(req['label'],'Reason for selling');self.assertEqual(browser.native_state(req,p),'blank')
                other=copy.deepcopy(p);other['owners']['acquisitions']['user_id']='another'
                self.assertNotEqual(browser.native_state(req,other),'blank')
                other=copy.deepcopy(p);other['additional_details'][-1]['value']=False
                self.assertNotEqual(browser.native_state(req,other),'blank')
                with self.assertRaises(ValueError):browser.target(LID,r['field'],'unreviewed',p,review_fp=fp)
                with self.assertRaises(ValueError):browser.target(LID,r['field'],r['value'],p)
                with self.assertRaises(ValueError):rf.row_for(LID,r['field'],r['value'],rows[-1]['fingerprint_sha256'])
                f.write_bytes(f.read_bytes()+b' ');self.assertRaises(ValueError,rf.load)

    def test_every_named_original_is_checked_including_a_second_call(self):
        case={"call":{"id":"first"},"additional_call":{"id":"second"}}
        with patch.object(rf,"link_profile"),patch.object(rf,"verify_slack"),patch.object(rf,"verify_call") as check:
            rf.prove(case,{},None)
            self.assertEqual([tuple(inv.args) for inv in check.call_args_list],[(case,None),(case,None,case["additional_call"])])

    def test_fresh_full_slack_thread_rejects_edits_and_new_replies_before_form_entry(self):
        witness={"ts":"1.1","user":"person","text":"original receipt"}
        thread={"lead_id":LID,"address":"14 Pine Rd","contact_id":"p","phone":"+12025550110",
                "channel":"C0B92TL2H2S","thread_ts":"1.1","messages":[witness]}
        mod=types.SimpleNamespace(for_lead=lambda _: [thread],folder=lambda:Path("/private-test"),
            client=lambda _:lambda *_:None,key_from_file=lambda _:"fake",KEY=Path("/fake"))
        row={k:thread[k] for k in ("lead_id","address","contact_id","phone")}
        row["slack"]={"thread_ts":"1.1","channel":thread["channel"],"archive_sha256":"a","refs":[
            {"ts":"1.1","user":"person","sha256":rf.sha(witness["text"].encode())}]}
        with patch.dict(sys.modules,underwriting_slack=mod),patch.object(rf,"private",return_value=b'{"threads":{"1.1":{"sha256":"a"}}}'):
            mod.all_messages=lambda *_:[dict(witness)]
            rf.verify_slack(row)
            mod.all_messages=lambda *_:[{**witness,"text":"changed"}]
            self.assertRaises(ValueError,rf.verify_slack,row)
            mod.all_messages=lambda *_:[witness,{"ts":"1.2","user":"person","text":"new condition"}]
            self.assertRaises(ValueError,rf.verify_slack,row)

    def test_original_artifacts_are_private_and_a_protected_native_field_is_not_disguised_as_expected(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'proof';p.write_bytes(b'abc');p.chmod(0o644)
            self.assertRaises(ValueError,rf.private,p)
            p.chmod(0o600);self.assertEqual(rf.private(p),b'abc')
        before=profile();after=copy.deepcopy(before);after['lead']['custom_fields']={'mortgage':'dated, reviewed'}
        self.assertTrue(rf.unchanged(before,after,'custom_fields.mortgage'))
        after['lead']['asking_price']=0;self.assertFalse(rf.unchanged(before,after,'custom_fields.mortgage'))

if __name__=='__main__':unittest.main()
