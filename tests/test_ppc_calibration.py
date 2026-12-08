"""All evidence here is synthetic. No fixture or mocked response can release a real stage."""
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'deployment/oracle'))
import ppc_calibration as gate
import ppc_calibration_cases as cases


def example_review(case):
    turn, originals, _=gate.prepare(case['lid'],case['streams'],case['since'],case['refs'])
    t=turn[1]
    proof={k:t[k] for k in ('kind','id','at','speaker','turn')}
    proof.update(start=0,length=len(t['text']),quote_sha256=cases.sha(t['text']),source_sha256=originals[('calls',t['id'])])
    expected=cases.EXPECTED[case['name']]
    return {'status':'proposal' if expected else 'unresolved','suggested_stage':expected,
            'citations':[proof],'provider_receipt':{'fixture':case['name']}}


def successful_assessments():
    return {name:{'passed':True,'verified_by':'provider','stage':stage,'provider_receipt_sha256':cases.sha(name)}
            for name,stage in cases.EXPECTED.items()}


class CalibrationTest(unittest.TestCase):
    def setUp(self):
        self.scenes={c['name']:c for c in cases.synthetic_cases()}

    def test_hypothetical_negation_other_property_and_postponement_are_distinct(self):
        with patch.object(gate.api,'verify_provider_receipt',return_value=True):
            for name,scene in self.scenes.items():
                with self.subTest(name=name):
                    example=example_review(scene)
                    self.assertTrue(gate.assessed(scene,example,{})['passed'])
                    wrong=deepcopy(example)
                    wrong['status']='proposal'
                    wrong['suggested_stage']='Offer Made - Cold' if name!='postponed-sale' else 'Not Interested'
                    self.assertFalse(gate.assessed(scene,wrong,{})['passed'])

    def test_exact_turn_source_and_decisive_speaker_required(self):
        scene=self.scenes['wrong-property']
        review=example_review(scene)
        for key,value in [('id',scene['lid']),('at','2026-01-02T12:00:00Z'),('speaker','rep'),('start',1),
                          ('turn',True),('length',7),('source_sha256','0'*64),('quote_sha256','f'*64)]:
            changed=deepcopy(review)
            changed['citations'][0][key]=value
            with self.subTest(key=key):
                self.assertFalse(gate.anchored(scene,changed))
        review['citations']*=2
        self.assertFalse(gate.anchored(scene,review))

    def test_valid_but_irrelevant_source_cannot_score(self):
        scene=self.scenes['no-delivered-offer']
        turns,originals,_=gate.prepare(scene['lid'],scene['streams'],scene['since'],scene['refs'])
        rep=turns[0]
        entry={k:rep[k] for k in ('id','kind','turn','at','speaker')}
        entry.update(start=0,length=len(rep['text']),quote_sha256=cases.sha(rep['text']),
                     source_sha256=originals[('calls',rep['id'])])
        self.assertFalse(gate.anchored(scene,{'citations':[entry]}))

    def test_fake_receipt_and_coverage_gaps_fail_even_for_carrier(self):
        scene=self.scenes['actual-refusal']
        self.assertEqual('unreviewed',gate.assessed(scene,example_review(scene),{})['verified_by'])
        outcome=gate.assessed({'name':'carrier-and-mislabeled-rep'},
                              {'status':'coverage_gap','reason':'seller_voice_missing'},None)
        self.assertFalse(outcome['passed'])

    def test_old_root_response_reuse_is_bound_to_original_wire_and_fresh_evidence(self):
        scene=self.scenes['postponed-sale']
        ctx={'project':'proj_scope','ledger_id':'ledger-sample','model':'testmodel','provider':'provider','policy_sha256':'a'*64}
        approval={'valid_from':'2026-01-01T00:00:00Z','valid_until':None}
        turns,originals,_=gate.prepare(scene['lid'],scene['streams'],scene['since'],scene['refs'])
        body,_=gate.api.request_body(turns)
        native=gate.api.wire_scope(body,ctx['project'],scene['lid'],originals)
        scope='b'*64
        receipt={**ctx,'request_sha256':gate.api.hashlib.sha256(body).hexdigest(),
                 'scope_sha256':gate.api.canonical(['calibration',native,scope]),'observed_at':'2026-01-02T00:00:00Z'}
        record={'review':{'provider_receipt':receipt},'scope':scope}
        with TemporaryDirectory() as temp:
            folder=Path(temp);(folder/(scope+'.json')).touch()
            with patch.object(gate,'trusted_json',return_value=record),patch.object(gate.api,'verify_provider_receipt',return_value=True):
                self.assertEqual(gate.reusable_root_observation(scene,approval,ctx,folder),(record['review'],scope))
                with patch.object(gate.api,'grading_rubric',return_value='new policy'):
                    self.assertEqual(gate.reusable_root_observation(scene,approval,ctx,folder),(None,None))
                receipt['scope_sha256']='d'*64
                self.assertEqual(gate.reusable_root_observation(scene,approval,ctx,folder),(None,None))

    def test_all_nine_distinct_provider_responses_are_required(self):
        good=successful_assessments()
        self.assertTrue(gate.complete(good))
        for name in cases.EXPECTED:
            with self.subTest(name=name):
                partial=dict(good)
                partial.pop(name)
                self.assertFalse(gate.complete(partial))
        for kind,value in [('verified_by','native_guard'),('stage','Not Interested'),
                           ('passed',False),('provider_receipt_sha256',cases.sha('wrong-property'))]:
            wrong=deepcopy(good)
            wrong['dated-delivered-offer'][kind]=value
            self.assertFalse(gate.complete(wrong))

    def test_unsupported_grade_and_writable_receipt_cannot_release(self):
        self.assertFalse(gate.authorize_stage('Opportunity',context={})['permitted'])
        with TemporaryDirectory() as temp:
            base=Path(temp)
            (base/'bundle.json').write_text('{"did_pass":true}')
            with self.assertRaises(ValueError):
                gate.trusted_json(base/'bundle.json')
            self.assertFalse(gate.authorize_stage('Seller Asking Retail',context={},receipt_dir=base)['permitted'])

    def test_verified_bundle_is_stable_and_bound_to_code_sources_and_owner_consent(self):
        approval={'stages':['Seller Asking Retail','Offer Made - Cold'],'context':{'project':'test-only'}}
        h=gate.code_hashes()
        bundle={'schema':1,'approval_sha256':gate.api.canonical(approval),'archive_sha256':cases.ARCHIVE_SHA,
                'rubric_sha256':cases.sha(gate.api.grading_rubric()),'code':h,'results':successful_assessments(),'source_digests':{n:cases.sha(n) for n in cases.EXPECTED}}
        def check(obj):
            with patch.object(gate,'checked_approval',return_value=approval),patch.object(gate,'trusted_json',return_value=obj):
                return gate.authorize_stage('Seller Asking Retail',context={'project':'test-only'})
        valid=check(bundle)
        self.assertTrue(valid['permitted'])
        self.assertEqual(valid,check(deepcopy(bundle)))
        for key in ('archive_sha256','approval_sha256','rubric_sha256'):
            self.assertFalse(check({**bundle,key:'0'*64})['permitted'])
        self.assertFalse(check({**bundle,'code':{**h,'ppc_highlevel.py':'0'*64}})['permitted'])
        self.assertFalse(check({**bundle,'source_digests':{}})['permitted'])
        self.assertFalse(check({**bundle,'results':{}})['permitted'])

    def test_wrong_account_or_expired_approval_is_rejected(self):
        baseline={'schema':1,'enabled':True,'context':{'project':'test-only'},'run_id':'example01',
                  'valid_from':'2020-01-01T00:00:00Z','valid_until':'2100-01-01T00:00:00Z',
                  'stages':['Seller Asking Retail'],'allow_historical_case_evidence':True,'max_cases_per_invocation':1}
        with patch.object(gate,'trusted_json',return_value=baseline):
            self.assertEqual(gate.checked_approval(baseline['context']),baseline)
            with self.assertRaises(ValueError):
                gate.checked_approval({'project':'different-project'})
        with patch.object(gate,'trusted_json',return_value={**baseline,'valid_until':'2022-01-01T00:00:00Z'}):
            with self.assertRaises(ValueError):
                gate.checked_approval(baseline['context'])

    def test_no_expiry_and_resuming_same_sources_without_rebilling(self):
        context={'provider':'test', 'model':'fixed', 'project':'example','ledger_id':'ledger','policy_sha256':'1'*64}
        approval={'schema':1,'enabled':True,'context':context,'run_id':'example01',
                  'valid_from':'2020-01-01T00:00:00Z','valid_until':None,'stages':['Seller Asking Retail'],
                  'allow_historical_case_evidence':True,'max_cases_per_invocation':1}
        with patch.object(gate,'trusted_json',return_value=approval):
            self.assertEqual(gate.checked_approval(context),approval)
        header={'approval_sha256':'1'*64,'archive_sha256':cases.ARCHIVE_SHA,'rubric_sha256':cases.sha(gate.api.grading_rubric()),'code':gate.code_hashes(),
                'source_digests':{'wrong-property':'2'*64}}
        scope=gate.case_scope(context,header,'wrong-property')
        self.assertEqual(scope,gate.case_scope({**context,'policy_sha256':'3'*64},{**header,'approval_sha256':'4'*64},'wrong-property'))
        self.assertNotEqual(scope,gate.case_scope({**context,'model':'other'},header,'wrong-property'))
        self.assertNotEqual(scope,gate.case_scope(context,{**header,'source_digests':{'wrong-property':'3'*64}},'wrong-property'))

    def test_root_budget_helper_isolates_parent_credentials(self):
        with patch('subprocess.run') as run:
            run.return_value.stdout='["ok",true]'
            run.return_value.returncode=0
            self.assertTrue(gate.api.service_ledger('bound','not-a-key'))
        args,kw=run.call_args
        self.assertIn('-I',args[0])
        self.assertIn('-B',args[0])
        self.assertEqual((kw['user'],kw['group'],kw['extra_groups']),('fhb','fhb',[]))
        self.assertEqual(kw['env'],{'PATH':'/usr/bin:/bin'})
        self.assertEqual(kw['input'],'["not-a-key"]')


if __name__=='__main__':
    unittest.main()
