"""Private source shapes, speaker attribution and citation checks using synthetic originals."""
import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'deployment/oracle'))
import ppc_supplement_cases as sup


def identity():
    lis='00000000-0000-4000-8000-000000000001'
    profile={'lead_id':lis,'lead':{'id':lis,'contact_id':'contact','assigned_to':'operator'},
             'owners':{'acquisitions':{'name':'Andrew Operator','user_id':'operator'}},
             'contact':{'id':'contact','full_name':'Joseph Example','first_name':'Joseph'},
             'phones':[{'e164':'+15550101010'}],'property_street':'123 Example Road'}
    call={'id':'00000000-0000-4000-8000-000000000002','leadId':lis,'contactId':'contact','contactName':'Joseph Example',
          'direction':'outbound','status':'completed','answeredAt':'2026-01-02T00:02:00Z',
          'startedAt':'2026-01-02T00:01:55Z','answeredByUserId':'operator','toE164':'+15550101010',
          'transcript':'Speaker 1: Hello there.\nSpeaker 2: Hey, Joseph. This is Andrew with our team.\nSpeaker 1: I am listening.'}
    note={'id':'00000000-0000-4000-8000-000000000003','leadId':lis,'createdAt':'2026-01-01T00:02:00Z',
          'author':{'userId':'colleague'},'body':'Earlier conversation confirmed 123 Example Road.'}
    return profile,call,[note]


class SupplementalTest(unittest.TestCase):
    def test_number_labels_can_be_reconciled_with_native_parties(self):
        p,c,notes=identity()
        _,roles=sup.party_roles(p,c,notes)
        self.assertEqual(roles,{'Speaker 1':'seller','Speaker 2':'rep'})
        reversed_call={**c,'transcript':c['transcript'].replace('Speaker 1','Temp').replace('Speaker 2','Speaker 1').replace('Temp','Speaker 2')}
        _,reverse=sup.party_roles(p,reversed_call,notes)
        self.assertEqual(reverse,{'Speaker 2':'seller','Speaker 1':'rep'})

    def test_party_phone_property_and_roles_must_be_independently_corroborated(self):
        p,c,notes=identity()
        alterations=[(p,{**c,'answeredByUserId':'other'},notes),(p,{**c,'toE164':'+15550101011'},notes),
                     (p,{**c,'contactName':'Another'},notes),(p,{**c,'contactId':'other'},notes),
                     (p,c,[{**notes[0],'leadId':'different property'}]),(p,c,[{**notes[0],'author':{}}]),
                     (p,{**c,'transcript':c['transcript'].replace('Andrew with','Joseph with')},notes),
                     (p,{**c,'transcript':c['transcript']+'\nSpeaker 3: Third party.'},notes)]
        for profile,call,n in alterations:
            with self.subTest(call=call['id']):
                with self.assertRaises(ValueError):
                    sup.party_roles(profile,call,n)

    def test_no_blanket_mapping_for_numbered_originals(self):
        p,c,notes=identity()
        turns,roles=sup.party_roles(p,c,notes)
        normalized={**c,'transcript':'\n'.join(roles[label].title()+': '+s for label,s in turns)}
        case=sup.baseline.example('synthetic-number-role',normalized,[])
        case.update(mode='native-numbered-call',raw_transcript=c['transcript'],origin_call=c['id'])
        with self.assertRaises(ValueError):
            sup.prepared(case)
        with patch.object(sup,'TRANSCRIPT',sup.baseline.sha(c['transcript'])):
            _,originals,_=sup.prepared(case)
            self.assertEqual(originals['calls',c['id']],sup.baseline.sha(c['transcript']))
            case['streams']['calls'][0]['transcript']+=' unexpected'
            with self.assertRaises(ValueError):
                sup.prepared(case)

    def test_negative_controls_require_true_abstention_and_source(self):
        for c in sup.controls():
            _,_,turns,originals,times=sup.request(c)
            t=turns[1]
            citation={**{k:t[k] for k in ('kind','id','turn','at','speaker')},'quote':t['text']}
            review=sup.semantic.evaluate({'status':'unresolved','reason':'no_supported_outcome','suggested_stage':None,
                                          'citations':[citation]},turns,originals,times)
            self.assertTrue(sup.citation_check(c,review))
            for field,val in [('speaker','rep'),('at','2025-01-01T00:00:00Z'),('source_sha256','0'*64)]:
                bad=copy.deepcopy(review)
                bad['citations'][0][field]=val
                self.assertFalse(sup.citation_check(c,bad))
            self.assertFalse(sup.citation_check(c,{**review,'status':'proposal','reason':'supported','suggested_stage':'Bust'}))

    def test_missing_historical_opportunity_source_is_closed(self):
        with self.assertRaises(ValueError):
            sup.historical_opportunity(b'{"synthetic":true}')


if __name__=='__main__':
    unittest.main()
