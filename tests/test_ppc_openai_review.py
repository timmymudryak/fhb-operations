"""Offline acceptance for the explicitly authorized, bounded API path. No real keys or API calls."""
import concurrent.futures
import copy
import hashlib
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'deployment/oracle'))
import ppc_openai_enroll as enrollment
import ppc_openai_review as api
from test_ppc_semantic_review import AT, CALL, LEAD, SINCE, STREAMS, REFS, SELLER


class ProviderTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.key=self.root/'credential'
        self.policy=self.root/'enrollment.json'
        self.ledger=self.root/'budget.sqlite'
        self.reviewer=api.OpenAISemanticReviewer(self.policy,self.key,self.ledger)

    def enable(self,daily_calls=2,cents=50):
        self.key.write_text('sk-proj-' + 'synthetic_fixture_value_only')
        self.key.chmod(0o600)
        ident=enrollment.initialize_ledger(self.ledger)
        end=(datetime.now(timezone.utc)+timedelta(hours=12)).isoformat()
        enrollment.enroll('proj_synthetic_only',daily_calls,cents,end,ident,monthly_limit_cents=5000,policy_path=self.policy,key_path=self.key)
        return json.loads(self.policy.read_bytes())

    def run_review(self,streams=STREAMS):
        return self.reviewer.review(LEAD,streams,SINCE,verified_refs=REFS)

    def answer(self,selector='E1T1P0'):
        obj={'status':'proposal','reason':'supported','suggested_stage':'Opportunity','citations':[selector]}
        return {'model':api.MODEL,'status':'completed','output':[{'type':'message','status':'completed','role':'assistant',
                'content':[{'type':'output_text','text':json.dumps(obj)}]}]}

    def test_large_reasoning_envelope_is_bounded_separately_from_decision_text(self):
        from unittest.mock import MagicMock
        obj=self.answer()
        obj['id']='resp_offline'
        obj['output'].insert(0,{'type':'reasoning','encrypted_content':'x'*(api.MAX_REPLY+1200)})
        with patch.object(api.http.client,'HTTPSConnection') as conn:
            reply=conn.return_value.getresponse.return_value
            reply.status=200
            reply.getheader.return_value='req_offline'
            reply.read.return_value=json.dumps(obj).encode()
            self.assertEqual(api.send(b'{}','fake','test').payload['id'],'resp_offline')
            reply.read.assert_called_with(api.MAX_TRANSPORT_REPLY+1)
            reply.read.return_value=b'x'*(api.MAX_TRANSPORT_REPLY+1)
            with self.assertRaisesRegex(ValueError,'model_response_too_large'):
                api.send(b'{}','fake','test')
        obj['output'][1]['content'][0]['text']='x'*(api.MAX_REPLY+1)
        with self.assertRaisesRegex(ValueError,'model_response_too_large'):
            api.provider_answer(obj,{})

    def test_unenrolled_expired_missing_key_and_unsafe_files_make_no_call(self):
        with patch.object(api,'send') as send:
            self.assertEqual(self.run_review()['reason'],'not_enrolled')
            conf=self.enable()
            self.key.chmod(0o644)
            self.assertEqual(self.run_review()['status'],'coverage_gap')
            self.key.unlink()
            self.assertEqual(self.run_review()['reason'],'project_key_missing')
            conf['expires_utc']='2020-01-01T00:00:00Z'
            self.policy.write_text(json.dumps(conf))
            self.assertEqual(self.run_review()['reason'],'expired_enrollment')
            send.assert_not_called()

    def test_stateless_tool_free_request_and_local_evidence_rehydration(self):
        self.enable()
        streams=copy.deepcopy(STREAMS)
        streams['calls'][0]['transcript']=streams['calls'][0]['transcript'].replace('timeline','timeline, test@example.invalid, (202) 555-0141')
        with patch.object(api,'send',return_value=self.answer()) as send:
            outcome=self.run_review(streams)
        self.assertEqual(outcome['status'],'proposal')
        self.assertEqual(outcome['citations'][0]['id'],CALL)
        self.assertNotIn(SELLER,json.dumps(outcome))
        raw,k,pr=send.call_args.args
        for private in (CALL,LEAD,'test@example.invalid','555-0141','sk-proj-'):
            self.assertNotIn(private.encode(),raw)
        payload=json.loads(raw)
        self.assertEqual((payload['tools'],payload['tool_choice'],payload['store'],payload['background']),([],'none',False,False))
        self.assertEqual(payload['text']['format']['type'],'json_schema')
        self.assertIs(payload['text']['format']['strict'],True)
        self.assertEqual(payload['text']['format']['schema']['additionalProperties'],False)
        self.assertEqual(payload['model'],api.MODEL)
        self.assertLessEqual(len(raw),api.MAX_REQUEST)

    def test_segments_preserve_native_words_and_refuse_redacted_or_duplicate_evidence(self):
        text=('The owner has asked for a later discussion. '*8) + 'Unique decisive statement about the sale.'
        mixed='A'*309+' '+'testing.long.subject+name@example.invalid'+' '+'B'*280
        inputs=[{'kind':'calls','id':CALL,'at':AT,'turn':i,'speaker':'seller','text':v} for i,v in
                enumerate([text,'Noted.',mixed,'Yes.'])]
        raw, choices=api.request_body(inputs)
        packet=json.loads(json.loads(raw)['input'])
        rows=packet['events'][0]['passages']
        self.assertNotIn('example.invalid',raw.decode())
        self.assertNotIn('testing.long.subject',raw.decode())
        self.assertNotIn(None,choices)
        for selector,source in choices.items():
            self.assertLessEqual(len(source['quote']),320)
            self.assertEqual(inputs[source['turn']]['text'].count(source['quote']),1)
        self.assertEqual(''.join(r[2] for r in rows if r[0] and r[0].startswith('E1T0')),text)
        self.assertEqual(rows[-1],[None,'seller','Yes.'])
        forged=self.answer('E1T1P0')
        payload=forged['output'][0]['content'][0]
        answer=json.loads(payload['text'])
        answer['citations']=['E1T1P0','E1T1P0']
        payload['text']=json.dumps(answer)
        with self.assertRaisesRegex(ValueError,'invalid_model_evidence'):
            api.provider_answer(forged,choices)

    def test_short_sale_intent_reply_requires_its_exact_adjacent_question(self):
        self.enable(daily_calls=6,cents=300)
        streams=copy.deepcopy(STREAMS)
        src=streams['calls'][0]
        src['transcript']='Rep: Are you still interested in selling this property?\nSeller: Yeah.'
        response=self.answer()
        content=response['output'][0]['content'][0]
        answer=json.loads(content['text'])
        with patch.object(api,'send',return_value=response):
            self.assertEqual(self.run_review(streams)['reason'],'invalid_model_evidence')
        src['transcript']+='\nRep: Thanks for explaining.'
        answer['citations']=['E1T0P0','E1T1P0']
        content['text']=json.dumps(answer)
        with patch.object(api,'send',return_value=response):
            self.assertEqual(self.run_review(streams)['status'],'proposal')
        src['transcript']='Rep: Did you submit a form?\nSeller: Yeah.'
        with patch.object(api,'send',return_value=response):
            self.assertEqual(self.run_review(streams)['reason'],'invalid_model_evidence')
        src['transcript']='Rep: If it were your property, would you be interested in selling?\nSeller: Yes.'
        with patch.object(api,'send',return_value=response):
            self.assertEqual(self.run_review(streams)['reason'],'invalid_model_evidence')

    def test_structured_offer_context_requires_an_exact_contemporaneous_human_record(self):
        note={'id':'original-note','leadId':LEAD,'createdAt':AT,'author':{'userId':'original-author'},
              'body':'Cash offer of $142K fell short. Seller requires a higher net price.'}
        profile={'lead_id':LEAD,'lead':{'id':LEAD,'offer_amount':'142000.00','offer_type':'cash',
                'offer_amount_at':AT,'temperature':'cold'}}
        refs={('notes','original-note')}
        def matches(n, p=profile):
            return api.matching_offer_fields(p,[n],refs,SINCE)
        fields=matches(note)
        self.assertEqual(fields[('notes','original-note')]['offer_amount'],'142000.00')
        for change in [{'author':{}},{'leadId':'other-id'},{'createdAt':'2026-01-02T12:02:00Z'},
                       {'body':'A different cash offer of $143K was too low.'},
                       {'body':'Proposed cash offer of $142K.'},{'body':'Another buyer offered cash of $142K.'}]:
            self.assertEqual(matches({**note,**change}),{})
        self.assertEqual(api.matching_offer_fields(profile,[note],set(),SINCE),{})
        self.assertEqual(api.matching_offer_fields(profile,[note],refs,'2026-02-01T00:00:00Z'),{})
        self.assertEqual(api.matching_offer_fields({**profile,'lead_id':'other-id'},[note],refs,SINCE),{})

    def test_old_wire_rubric_cannot_back_a_current_native_grade(self):
        from ppc_semantic_review import prepare
        turns,_,_=prepare(LEAD,STREAMS,SINCE,REFS)
        hashed=hashlib.sha256(api.request_body(turns)[0]).hexdigest()
        proof={'provider_receipt':{'request_sha256':hashed}}
        profile={'lead_id':LEAD}
        self.assertTrue(api.matches_current_request(proof,profile,STREAMS,SINCE,REFS))
        with patch.object(api,'grading_rubric',return_value='replacement rubric'):
            self.assertFalse(api.matches_current_request(proof,profile,STREAMS,SINCE,REFS))

    def test_reused_evidence_not_billed_on_timeout_or_later_process(self):
        self.enable()
        with patch.object(api,'send',side_effect=TimeoutError('private-example')) as send:
            self.assertEqual(self.run_review()['reason'],'provider_unavailable')
            fresh=api.OpenAISemanticReviewer(self.policy,self.key,self.ledger)
            self.assertEqual(fresh.review(LEAD,STREAMS,SINCE,verified_refs=REFS)['reason'],'already_reserved')
            self.assertEqual(send.call_count,1)

    def test_parallel_jobs_cannot_exceed_daily_quota_and_budget_failure_is_closed(self):
        cfg=self.enable(daily_calls=1,cents=20)
        def attempt(i):
            try:
                api.reserve(self.ledger,cfg,str(i),2000)
                return 'sent'
            except ValueError as error:
                return str(error)
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            results=list(pool.map(attempt,range(6)))
        self.assertEqual(results.count('sent'),1)
        self.assertEqual(results.count('daily_budget_exhausted'),5)
        self.ledger.unlink()
        with patch.object(api,'send') as send:
            self.assertEqual(self.run_review()['reason'],'budget_ledger_unavailable')
            send.assert_not_called()

    def test_price_ceiling_protects_before_request_even_with_calls_remaining(self):
        self.enable(cents=1)
        with patch.object(api,'send') as send:
            self.assertEqual(self.run_review()['reason'],'daily_budget_exhausted')
            self.assertEqual(sqlite3.connect(self.ledger).execute('select count(*) from sends').fetchone()[0],0)
            send.assert_not_called()

    def test_tool_refusal_forged_quote_and_false_approval_are_rejected(self):
        self.enable()
        reply=self.answer()
        reply['output'].append({'type':'function_call'})
        with patch.object(api,'send',return_value=reply):
            self.assertEqual(self.run_review()['reason'],'invalid_provider_response')
        with self.assertRaises(ValueError):
            api.provider_answer({'status':'incomplete','output':[]},{})
        refusal=self.answer()
        refusal['output'][0]['content']=[{'type':'refusal','refusal':'no'}]
        with self.assertRaises(ValueError):
            api.provider_answer(refusal,{'E1':('calls',CALL)})
        modified=copy.deepcopy(STREAMS)
        modified['calls'][0]['transcript']+='\nRep: Understood.'
        with patch.object(api,'send',return_value=self.answer('Entirely invented statement')):
            self.assertEqual(self.run_review(modified)['reason'],'invalid_model_evidence')
        conf=json.loads(self.policy.read_bytes())
        conf['allow_private_transcript_text']=False
        self.policy.write_text(json.dumps(conf))
        with patch.object(api,'send') as send:
            self.assertEqual(self.run_review()['reason'],'invalid_enrollment')
            send.assert_not_called()

    def test_unusable_funded_response_keeps_audit_and_reservation_but_no_grade(self):
        self.enable()
        wire=self.answer('unavailable-source-selector')
        wire.update(id='resp_invalid_evidence',usage={'input_tokens':321,'output_tokens':23})
        receipt=api.TransportResponse(wire,'req_invalid_evidence','f'*64,datetime.now(timezone.utc).isoformat())
        with patch.object(api,'send',return_value=receipt):
            self.assertEqual(self.run_review()['reason'],'invalid_model_evidence')
        with sqlite3.connect(self.ledger) as db:
            self.assertEqual(db.execute('select count(*) from sends').fetchone()[0],1)
            detail=json.loads(db.execute('select detail_json from unaccepted_responses').fetchone()[0])
            self.assertEqual(detail['usage'],wire['usage'])
            self.assertEqual(detail['validation_step'],'response_shape_and_native_selectors')
            self.assertNotIn('unavailable-source-selector',json.dumps(detail))
            self.assertFalse(db.execute("select 1 from sqlite_schema where name='successful'").fetchone())

    def test_durable_monthly_limit_and_verified_response_receipt_cache(self):
        cfg=self.enable(daily_calls=500,cents=5000)
        cfg.update(expires_utc=None,monthly_limit_cents=1000)
        self.policy.write_text(json.dumps(cfg))
        ctx=self.reviewer.release_context()
        self.assertEqual(ctx['project'],cfg['project'])
        with patch.object(api,'send',return_value=self.answer()):
            plain=self.run_review()
        self.assertNotIn('provider_receipt',plain)
        altered=copy.deepcopy(STREAMS)
        altered['calls'][0]['transcript']+='\nRep: Understood.'
        wire=self.answer()
        wire['id']='resp_offline_fixture'
        transport=api.TransportResponse(wire,'req_offline_fixture','a'*64,datetime.now(timezone.utc).isoformat())
        with patch.object(api,'send',return_value=transport) as simulated:
            first=self.run_review(altered)
            second=self.run_review(altered)
            self.assertEqual(first,second)
            self.assertEqual(simulated.call_count,1)
        self.assertTrue(api.verify_provider_receipt(first,ctx,self.ledger))
        tampered=copy.deepcopy(first)
        tampered['suggested_stage']='Listed'
        self.assertFalse(api.verify_provider_receipt(tampered,ctx,self.ledger))
        cfg['monthly_limit_cents']=1
        self.policy.write_text(json.dumps(cfg))
        altered['calls'][0]['transcript']+='\nSeller: Correct.'
        with patch.object(api,'send') as no_call:
            self.assertEqual(self.run_review(altered)['reason'],'monthly_budget_exhausted')
            no_call.assert_not_called()

    def test_explicit_credential_rejection_releases_only_the_proven_unbillable_request(self):
        self.enable()
        with patch.object(api,"send",side_effect=api.DefiniteRejection("provider_permission_rejected")) as rejected:
            self.assertEqual(self.run_review()["reason"],"provider_permission_rejected")
            self.assertEqual(self.run_review()["reason"],"provider_permission_rejected")
            self.assertEqual(rejected.call_count,1)
        with sqlite3.connect(self.ledger) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM sends").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM rejections").fetchone()[0],1)
            db.execute("UPDATE rejections SET retry_after=0")
        with patch.object(api,"send",side_effect=TimeoutError()) as interrupted:
            self.assertEqual(self.run_review()["reason"],"provider_unavailable")
            self.assertEqual(self.run_review()["reason"],"already_reserved")
            self.assertEqual(interrupted.call_count,1)

    def test_newly_diagnosed_credit_outage_is_held_and_reported_once(self):
        from ppc_provider_health import material
        from unittest.mock import Mock
        self.ledger=self.root/"openai-budget.sqlite"
        self.reviewer=api.OpenAISemanticReviewer(self.policy,self.key,self.ledger)
        self.enable()
        response=Mock(status=429)
        response.read.return_value=b'{"error":{"code":"credit_balance_exhausted","message":"not retained"}}'
        response.getheader.side_effect=lambda name:None
        error=api.rejected_response(response)
        self.assertEqual(str(error),"provider_quota_unavailable")
        with patch.object(api,"send",side_effect=error) as transport:
            for attempt in range(2):
                self.assertEqual(self.run_review()["reason"],"provider_quota_unavailable")
            self.assertEqual(transport.call_count,1)
        first=material(self.root)
        self.assertIsNotNone(first)
        self.assertEqual(first,material(self.root))
        with sqlite3.connect(self.ledger) as db:
            seen,again=db.execute("SELECT at,retry_after FROM rejections").fetchone()
            self.assertGreaterEqual(again-seen,21600)
        self.assertNotIn("not retained",str(first))

    def test_fixed_tls_endpoint_does_not_follow_redirect_or_echo_provider_body(self):
        with patch.object(api.http.client,'HTTPSConnection') as https:
            conn=https.return_value
            conn.getresponse.return_value.status=307
            with self.assertRaisesRegex(ValueError,'provider_request_failed'):
                api.send(b'{}','fixture','proj_synthetic_only')
            https.assert_called_once_with('api.openai.com',443,timeout=25)
            self.assertEqual(conn.request.call_args.args[:3],('POST','/v1/responses',b'{}'))
            conn.getresponse.return_value.read.assert_not_called()
            conn.close.assert_called_once()


if __name__=='__main__':
    unittest.main()
