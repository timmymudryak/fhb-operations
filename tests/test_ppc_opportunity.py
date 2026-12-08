import copy
from datetime import datetime,timedelta,timezone
import hashlib,json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'deployment/oracle'))
from ppc_opportunity import qualification,scheduled_origin
from ppc_highlevel import LOCATION,PIPELINE,Closed,HighLevel
from ppc_nightly_receipt import inspect
from ppc_release_evidence import independent_outcome

NOW=datetime(2026,12,9,5,0,1,tzinfo=timezone.utc)
STAMP='2026-12-09T01:41:00Z'
CREATED='2026-12-09T01:31:00Z'
OLD='2026-12-04T01:31:00Z'
AUDIT=json.loads((ROOT/'deployment/oracle/ppc_workflow_audit.json').read_bytes())
VERSIONS={k:[v[0],'published'] for k,v in AUDIT['workflows'].items()}


class Opportunity(unittest.TestCase):
    def setUp(self):
        self.opp={'status':'open','contactId':'c','locationId':LOCATION,'pipelineId':PIPELINE,'source':'PPC Call','createdAt':CREATED,'lastStageChangeAt':CREATED}
        self.contact={'id':'c','source':'PPC Call','dateAdded':CREATED}
        self.stream={'calls':[],'notes':[],'messages':[{'id':'message','direction':'inbound','createdAt':STAMP}]}
        self.refs=[('seller_text','message')]

    def decide(self,stage='No Contact',prior=(),cfg=None,reviewed=None):
        return qualification(self.opp,self.contact,self.stream,self.refs,stage,prior,cfg or VERSIONS,NOW,reviewed,'lead')

    def test_full_audit_and_real_current_evidence_required(self):
        self.assertTrue(self.decide())
        self.assertFalse(self.decide(stage='Offer Made - Cold'))
        self.assertFalse(self.decide(prior=['Opportunity']))
        self.assertFalse(self.decide(cfg={**VERSIONS,'unexpected':[1,'published']}))
        self.stream['messages'][0]['createdAt']=OLD
        self.assertFalse(self.decide())
        self.stream['messages'][0]['createdAt']=STAMP
        self.stream['messages'][0]['direction']='outbound'
        self.assertFalse(self.decide())

    def test_old_inquiry_can_be_a_current_first_qualification_with_established_history(self):
        self.contact['dateAdded']=self.opp['createdAt']=self.opp['lastStageChangeAt']=OLD
        self.assertTrue(self.decide(stage='Listed'))
        old_contact={'id':'old-call','direction':'inbound','startedAt':'2026-12-05T10:00:00Z'}
        self.stream['calls'].append(old_contact)
        self.assertFalse(self.decide(stage='Listed'))
        self.opp['lastStageChangeAt']='2026-12-05T10:05:00Z'
        reviewed={'lead':'lead','stage':'Listed','through':'2026-12-06T22:10:00Z'}
        self.assertTrue(self.decide(stage='Listed',reviewed=reviewed))
        self.assertFalse(self.decide(stage='Listed',reviewed={**reviewed,'lead':'another'}))
        old_contact['startedAt']='2026-12-07T17:00:00Z'
        self.assertFalse(self.decide(stage='Listed',reviewed=reviewed))

    def test_only_original_nine_pm_timer_with_live_unit_identity(self):
        uid='a'*32
        env={'TRIGGER_UNIT':'fhb-ppc-nightly.timer','TRIGGER_TIMER_REALTIME_USEC':str(int(NOW.timestamp()*1000000)),'INVOCATION_ID':uid}
        self.assertEqual(scheduled_origin(env,NOW,uid)['pacific_day'],'2026-12-08')
        self.assertFalse(scheduled_origin({**env,'TRIGGER_UNIT':'fhb-ppc-nightly.path'},NOW,uid))
        self.assertFalse(scheduled_origin(env,NOW,uid[::-1].replace('a','b')))
        self.assertFalse(scheduled_origin(env,NOW+timedelta(hours=1),uid))
        other=NOW+timedelta(hours=8)
        self.assertFalse(scheduled_origin({**env,'TRIGGER_TIMER_REALTIME_USEC':str(int(other.timestamp()*1000000))},other,uid))
        with self.assertRaises(Closed):HighLevel('test').set_stage('abcdefgh','before123','Opportunity',{'Opportunity':'after1234'})

    def test_receipt_requires_native_readback_and_does_not_count_an_unrelated_pilot(self):
        with tempfile.TemporaryDirectory() as temp:
            f=Path(temp);day='2026-12-08';u='a'*32
            self.assertEqual(inspect(f,day,None)['status'],'no verified timer receipt yet')
            origin={'unit':'fhb-ppc-nightly.timer','invocation':u,'pacific_day':day}
            name=day+'.'+'0'*32+'.json.age';p=f/name;p.write_bytes(b'opaque')
            entry={'receipt':name,'origin':origin['unit'],'invocation':u,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
            (f/'nightly-timer-receipts.json').write_text(json.dumps({day:[entry]}))
            def read(rows):return inspect(f,day,lambda _:json.dumps({'origin':origin,'counts':{},'phase':'pilot','decisions':rows}),True)
            self.assertFalse(read([{'proposed':'Bust','native_write_readback':{'irrelevant':True}}])['passes'][0]['verified_opportunity_updates'])
            before={'pipelineStageId':'new','id':'o','contactId':'c'};after={**before,'pipelineStageId':'op'}
            row={'proposed':'Opportunity','stage':'New PPC Leads','native_write_readback':{
                'requested_fields':{'pipelineStageId':'op'},'qualification':{'processing_day':day},
                'before':before,'after':after,'verified':True,'readback_at':STAMP,'opportunity_id':'o','leo_id':'lead'}}
            self.assertEqual(read([row])['passes'][0]['verified_opportunity_updates'][0]['to_id'],'op')
            row['native_write_readback']['verified']=False
            with self.assertRaises(ValueError):read([row])
