"""Native citation rehydration and separate stage release safeguards."""
from copy import deepcopy
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'deployment/oracle'))
from ppc_budget_snapshot import snapshot
from ppc_decisions import seller_target
from ppc_release_evidence import approval_for, independent_outcome, rehydrate, verified_refs
from ppc_semantic_review import evaluate, prepare

LEAD = '00000000-0000-4000-8000-000000000001'
CALL = '00000000-0000-4000-8000-000000000002'
PERSON = '00000000-0000-4000-8000-000000000003'
PHONE = '+12025550108'
AT = '2026-01-02T14:00:00Z'
SINCE = '2026-01-01T00:00:00Z'
DECISION = 'I have decided to keep my house.'
PROFILE = {'lead_id':LEAD, 'lead':{'id':LEAD,'contact_id':PERSON},
           'contact':{'id':PERSON}, 'phones':[{'e164':PHONE}]}


def example(extra=''):
    streams = {'calls':[{'id':CALL, 'leadId':LEAD, 'contactId':PERSON, 'direction':'inbound',
                         'fromE164':PHONE, 'startedAt':AT, 'transcript':
                         'Rep: What are your plans for this property?\nSeller: '+DECISION+extra}],
               'messages':[], 'notes':[]}
    turns, originals, times = prepare(LEAD,streams,SINCE,verified_refs(PROFILE,streams))
    answer = {'status':'proposal', 'reason':'supported', 'suggested_stage':'Not Interested',
              'citations':[{'kind':'calls','id':CALL,'at':AT,'turn':1,'speaker':'seller','quote':DECISION}]}
    return streams, evaluate(answer, turns, originals, times)


class ReleaseEvidenceTest(unittest.TestCase):
    def test_native_revalidation_covers_alternative_wording(self):
        stream, result = example()
        cited = rehydrate(result, PROFILE, stream, SINCE)
        self.assertIsNone(seller_target(DECISION))
        self.assertTrue(independent_outcome('Not Interested', cited, stream, PROFILE, True))
        self.assertIsNone(approval_for(result, PROFILE, stream, SINCE, True, None))
        result['provider_receipt'] = {'response_id':'made_up'}
        self.assertIsNone(approval_for(result, PROFILE, stream, SINCE, True, None))

    def test_changed_offsets_speaker_or_event_are_held(self):
        stream, result = example()
        for patch in ({'quote_sha256':'a'*64}, {'source_sha256':'b'*64}, {'start':3},
                      {'at':'2026-01-03T14:00:00Z'}, {'speaker':'rep'}):
            changed = deepcopy(result)
            changed['citations'][0].update(patch)
            try:
                cited = rehydrate(changed, PROFILE, stream, SINCE)
            except ValueError:
                cited = []
            self.assertEqual(cited, [])
        stream['calls'][0]['contactId'] = CALL
        with self.assertRaises(ValueError):
            rehydrate(result, PROFILE, stream, SINCE)

    def test_later_reversal_or_other_property_invalidates_the_decision(self):
        for extra in ("\nSeller: But I'd accept your offer.", "\nRep: Are you calling about your other house?"):
            stream, result = example(extra)
            cited = rehydrate(result, PROFILE, stream, SINCE)
            self.assertFalse(independent_outcome('Not Interested', cited, stream, PROFILE, True))
        stream, result = example()
        cited = rehydrate(result, PROFILE, stream, SINCE)
        cited.append({'at':'2026-01-03T14:00:00Z','id':PERSON,'kind':'notes',
                      'speaker':'human_note','text':'The owner called again today and is considering the offer.'})
        self.assertFalse(independent_outcome('Not Interested', cited, stream, PROFILE, True))

    def test_different_named_address_and_unit_do_not_bind_to_subject(self):
        exact = {**PROFILE, 'lead':{**PROFILE['lead'],'property_line1':'505 Example Rd','property_unit':'A'}}
        for label, expected in [('505 Example Road unit A',True),('505 Example Road unit B',False),('505 Other Road unit A',False)]:
            stream, _ = example()
            call=stream['calls'][0]
            call['transcript']=call['transcript'].replace('this property',label)
            args=prepare(LEAD,stream,SINCE,verified_refs(exact,stream))
            payload={'status':'proposal','reason':'supported','suggested_stage':'Not Interested','citations':[
                {'kind':'calls','id':CALL,'at':AT,'turn':1,'speaker':'seller','quote':DECISION}]}
            cited=rehydrate(evaluate(payload,*args),exact,stream,SINCE)
            self.assertEqual(independent_outcome('Not Interested',cited,stream,exact,True),expected)

    def test_retail_requires_explicit_price_basis_on_subject(self):
        stream, result = example()
        cited = rehydrate(result, PROFILE, stream, SINCE)
        for line, expected in [
                ('We will only accept full market value for our house.', True),
                ('I would list it at retail if you offered less.', False),
                ('My neighbor will only accept full market value.', False),
                ('I do not need full retail value for my house.', False)]:
            item = {**cited[0], 'text':line}
            self.assertEqual(independent_outcome('Seller Asking Retail', [item], stream, PROFILE, True), expected)

    def test_database_backup_is_consistent_and_keeps_old_good_copy_on_failure(self):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            snapshot(folder)
            self.assertEqual(list(folder.iterdir()), [])
            dbpath = folder/'openai-budget.sqlite'
            dbpath.touch(mode=0o600)
            with sqlite3.connect(dbpath) as db:
                db.execute("CREATE TABLE enrollment(id TEXT)")
                db.execute("CREATE TABLE sends(receipt TEXT)")
                db.execute("INSERT INTO sends VALUES('bounded')")
            snapshot(folder)
            backup = folder/'openai-budget.verified.sqlite'
            with sqlite3.connect(backup) as read:
                self.assertEqual(read.execute("SELECT receipt FROM sends").fetchall(), [('bounded',)])
            dbpath.chmod(0o644)
            with self.assertRaises(ValueError):
                snapshot(folder)
            self.assertTrue(backup.exists())
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)


if __name__ == '__main__':
    unittest.main()
