"""Synthetic local-only acceptance cases for the optional advisory reviewer."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'deployment/oracle'))
import ppc_semantic_review as semantic

LEAD = '00000000-0000-4000-8000-000000000001'
CALL = '00000000-0000-4000-8000-000000000002'
NOTE = '00000000-0000-4000-8000-000000000003'
AT = '2026-01-02T14:00:00Z'
SINCE = '2026-01-01T00:00:00Z'
REP = 'What sort of timeline would work best for you?'
SELLER = 'I would like to sell after I finish moving this summer.'
STREAMS = {'calls':[{'id':CALL, 'leadId':LEAD, 'startedAt':AT,'direction':'outbound',
                     'transcript':'Rep: '+REP+'\nSeller: '+SELLER}], 'notes':[], 'messages':[]}
REFS = {('calls', CALL)}
ENROLL = {'schema':1,'enabled':True,'engine':'oracle-local','model':'fhb-local','max_files':1}
CITATION = {'kind':'calls','id':CALL,'at':AT,'turn':1,'speaker':'seller','quote':SELLER}
ANSWER = {'status':'proposal','reason':'supported','suggested_stage':'Opportunity','citations':[CITATION]}


def response(payload):
    return {'model':'fhb-local','choices':[{'finish_reason':'stop','message':{'role':'assistant','content':json.dumps(payload)}}]}


class SemanticTest(unittest.TestCase):
    def enrolled(self, cfg=ENROLL):
        with tempfile.TemporaryDirectory() as base:
            path = Path(base)/'enrollment.json'
            path.write_text(json.dumps(cfg))
            path.chmod(0o600)
            return semantic.SemanticReviewer.from_enrollment(path)

    def run_review(self, answer=ANSWER, streams=STREAMS, refs=REFS):
        with patch.object(semantic,'local_completion',return_value=response(answer)) as call:
            report=self.enrolled().review(LEAD,streams,SINCE,verified_refs=refs)
        return report,call

    def test_default_and_unapproved_provider_cannot_use_transport(self):
        with tempfile.TemporaryDirectory() as base, patch.object(semantic,'local_completion') as call:
            off = semantic.SemanticReviewer.from_enrollment(Path(base)/'absent')
            self.assertEqual(off.review(LEAD,STREAMS,SINCE,verified_refs=REFS)['reason'],'not_enrolled')
            for change in ({'url':'https://example.invalid'}, {'enabled':False}, {'max_files':5}, {'model':'other'}):
                report=self.enrolled({**ENROLL,**change}).review(LEAD,STREAMS,SINCE,verified_refs=REFS)
                self.assertEqual(report['status'],'coverage_gap')
            call.assert_not_called()

    def test_advice_has_reopenable_exact_proof_and_no_raw_customer_text(self):
        report,call=self.run_review()
        self.assertEqual(report['status'],'proposal')
        proof=report['citations'][0]
        self.assertEqual((proof['id'],proof['turn'],proof['speaker']), (CALL,1,'seller'))
        self.assertEqual(proof['quote_sha256'],semantic.fingerprint(SELLER))
        self.assertEqual(proof['source_sha256'],semantic.fingerprint(STREAMS['calls'][0]['transcript']))
        self.assertNotIn(SELLER,json.dumps(report))
        data=json.loads(call.call_args.args[0])
        self.assertEqual((data['model'],data['max_tokens']),('fhb-local',512))
        self.assertNotIn('tools',data)

    def test_unresolved_requires_valid_support_and_is_different_from_coverage_gap(self):
        result,_=self.run_review({'status':'unresolved','reason':'hypothetical_only','suggested_stage':None,'citations':[CITATION]})
        self.assertEqual(result['status'],'unresolved')
        for change in ({'speaker':'rep'},{'id':NOTE},{'at':SINCE},{'turn':False},{'quote':SELLER[4:]},
                       {'quote':'a fabricated commitment'},{'quote':SELLER,'extra':'stage-change'}):
            result,_=self.run_review({**ANSWER,'citations':[{**CITATION,**change}]})
            self.assertEqual(result['status'],'coverage_gap')
        for stage in ('Under Contract','Closed','Closed & Funded','Offer Made - Hot'):
            result,_=self.run_review({**ANSWER,'suggested_stage':stage})
            self.assertEqual(result['status'],'coverage_gap')

    def test_verified_newer_human_decision_must_be_cited(self):
        streams=copy.deepcopy(STREAMS)
        streams['notes']=[{'id':NOTE,'leadId':LEAD,'createdAt':'2026-01-04T10:00:00Z','body':'Seller has now declined.',
                           'author':{'userId':'00000000-0000-4000-8000-000000000004'}}]
        result,_=self.run_review(streams=streams,refs=REFS|{('notes',NOTE)})
        self.assertEqual(result['status'],'coverage_gap')

    def test_gaps_and_bounds_never_start_a_model_request(self):
        for edit, reason in [({'transcript':'Speaker 1: I might sell.'},'unverified_transcript_speaker'),
                             ({'transcript':'Rep: Are you interested?'},'seller_voice_missing'),
                             ({'transcript':None,'answeredAt':AT},'existing_transcript_missing'),
                             ({'transcript':'Seller: '+'a'*17000},'source_window_exceeds_budget'),
                             ({'leadId':NOTE},'incomplete_identity_or_source_scope')]:
            streams=copy.deepcopy(STREAMS)
            streams['calls'][0].update(edit)
            result,call=self.run_review(streams=streams)
            self.assertEqual(result['reason'],reason)
            call.assert_not_called()
        result,call=self.run_review(refs=set())
        self.assertEqual(result['reason'],'incomplete_identity_or_source_scope')
        call.assert_not_called()

    def test_transport_uses_only_fixed_loopback_and_refuses_redirects(self):
        with patch.object(semantic.http.client,'HTTPConnection') as factory:
            connection=factory.return_value
            reply=connection.getresponse.return_value
            reply.status=302
            with self.assertRaisesRegex(ValueError,'local_engine_unavailable'):
                semantic.local_completion(b'{}')
            factory.assert_called_once_with('127.0.0.1',5796,timeout=20)
            connection.request.assert_called_once_with('POST','/v1/chat/completions',b'{}',{'Content-Type':'application/json'})
            reply.read.assert_not_called()
            connection.close.assert_called_once()

    def test_unavailable_or_truncated_response_never_retries_or_discloses_it(self):
        reviewer=self.enrolled()
        with patch.object(semantic,'local_completion',side_effect=TimeoutError('private details here')) as call:
            self.assertEqual(reviewer.review(LEAD,STREAMS,SINCE,verified_refs=REFS)['reason'],'local_engine_unavailable')
            self.assertEqual(reviewer.review(LEAD,STREAMS,SINCE,verified_refs=REFS)['reason'],'run_budget_exhausted')
            self.assertEqual(call.call_count,1)
        with patch.object(semantic,'local_completion',return_value={'model':'fhb-local','choices':[{'finish_reason':'length'}]}):
            self.assertEqual(self.enrolled().review(LEAD,STREAMS,SINCE,verified_refs=REFS)['reason'],'incomplete_model_response')


if __name__=='__main__':
    unittest.main()
