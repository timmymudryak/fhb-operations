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

    def test_subsequent_human_stage_decision_even_one_minute_later_holds(self):
        self.opp['lastStageChangeAt']='2026-12-09T01:42:00Z'
        self.assertIsNone(self.decide())
        self.opp['lastStageChangeAt']=self.opp['createdAt']='2026-12-09T01:42:00Z'
        self.assertIsNotNone(self.decide())

    def test_ad_hoc_invocation_cannot_change_grading_health_or_call_native_systems(self):
        import ppc_nightly as nightly
        with patch.object(nightly,'native_identity',return_value=None),patch.object(nightly,'HighLevel') as vendor,patch.object(nightly,'atomic') as writes:
            nightly.main()
            vendor.assert_not_called()
            writes.assert_not_called()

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
            self.assertTrue(read([row])["passes"][0]["unverified_write_attempts"])

class ScheduledPilot(unittest.TestCase):
    def execute(self,*,global_active=False,semantic=False,reject=False):
        from datetime import datetime as base_datetime
        from unittest.mock import MagicMock
        from uuid import uuid4
        from contextlib import ExitStack
        import ppc_nightly as job
        from test_ppc_nightly import Vendor,reader,sample_profile,customer,LID,CID,PHONE
        class Fixed(base_datetime):
            @classmethod
            def now(cls,tz=None):return NOW
        class Native(Vendor):
            write_origin={'unit':'fhb-ppc-nightly.timer','service':'fhb-ppc-nightly.service','invocation':'3'*32,'pacific_day':'2026-12-08','fired_utc':NOW.isoformat()}
            def __init__(self):
                super().__init__();self.raw.update(createdAt=CREATED,lastStageChangeAt=CREATED)
            def workflows(self):return VERSIONS
            def stages(self):return {**super().stages(),'Opportunity':'opstagenative'}
            def contact(self,cid):return {**customer(),'source':'PPC Call','dateAdded':CREATED}
            def set_stage(self,oid,from_id,to,stages):
                if reject:self.mutations+=1;return
                super().set_stage(oid,from_id,to,stages)
        api=Native();profile=sample_profile();original=reader(profile)
        rows=[]
        def get(endpoint,args):
            if endpoint=='leo_messages_list':return {'messages':[],'next_cursor':None}
            if endpoint=='leo_calls_list':return {'calls':rows,'next_cursor':None}
            return original(endpoint,args)
        def seal(f,d,payload):
            n=d+'.'+uuid4().hex+'.json.age';(f/n).write_text(json.dumps(payload));return n
        with tempfile.TemporaryDirectory() as work, ExitStack() as stack:
            f=Path(work);stack.enter_context(patch.object(job,'datetime',Fixed))
            for k,v in [('archive',seal),('runtime_receipt',lambda:{'commit':'2'*40,'files':{}}),('read_workflow_review',lambda:{}),('opportunity_permission',lambda:'9'*64)]:
                stack.enter_context(patch.object(job,k,v))
            stack.enter_context(patch('ppc_nightly.time.sleep'))
            reviewers=(MagicMock(),MagicMock())
            (f/'baseline.json').write_text(json.dumps({'opportunity00':{'inquiry':CREATED,'stage':'New PPC Leads','lead':LID,'unresolved':True,'through':CREATED}}))
            if global_active:
                r=job.run(api,get,f,NOW,reviewers)
                s=json.loads((f/'state.json').read_bytes());s['pilot']={**s['dry_run'],'opportunity':'different-lead'}
                (f/'state.json').write_text(json.dumps(s))
                self.assertFalse(inspect(f,'2026-12-08',lambda p:p.read_bytes())['passes'][0]['verified_opportunity_updates'])
            rows.append({'id':'nativecall','leadId':LID,'contactId':CID,'direction':'inbound','fromE164':PHONE,
                         'startedAt':STAMP,'answeredAt':STAMP,'transcript':"Rep: Are you still interested in selling 123 Example Road?\nSeller: Yes. I want to sell my house. Please call me back next week."})
            if semantic:
                stack.enter_context(patch.object(job,'classify',return_value=(None,'latest human or seller evidence needs interpretation',[])))
                proposal={'status':'proposal','reason':'supported','suggested_stage':'Opportunity','provider_receipt':{'test':True}}
                approval={'stage':'Opportunity','model':{'test':True},'calibration_sha256':'7'*64,'refs':[('call','nativecall')]}
                stack.enter_context(patch.object(job,'advisory_review',return_value=proposal))
                stack.enter_context(patch.object(job,'approval_for',return_value=approval))
            preview=job.run(api,get,f,NOW,reviewers)
            self.assertTrue(preview['pilot_ready'],preview)
            self.assertEqual(api.mutations,0)
            if reject:
                for _ in range(2):
                    with self.assertRaisesRegex(Closed,'Unverified native stage write'):job.run(api,get,f,NOW,reviewers)
                    self.assertEqual(api.mutations,1)
                self.assertTrue(json.loads((f/'intent.json').read_bytes()))
                return
            job.run(api,get,f,NOW,reviewers)
            self.assertEqual(api.mutations,1)
            s=json.loads((f/'state.json').read_bytes())
            self.assertEqual(s['opportunity_gate']['pilot']['opportunity'],'opportunity00')
            receipt=inspect(f,'2026-12-08',lambda p:p.read_bytes(),True)['passes'][-1]
            self.assertEqual(receipt['verified_opportunity_updates'][0]['to_id'],'opstagenative')
            if global_active:self.assertEqual(s['pilot']['opportunity'],'different-lead')
            job.run(api,get,f,NOW,reviewers);self.assertEqual(api.mutations,1)

    def test_deterministic_candidate_is_rechecked_after_an_unrelated_global_pilot(self):
        self.execute(global_active=True)
    def test_model_global_and_opportunity_preflights_complete_on_second_pass(self):
        self.execute(semantic=True)
    def test_lost_mutation_with_no_confirming_readback_alerts_and_is_never_repeated(self):
        self.execute(reject=True)
