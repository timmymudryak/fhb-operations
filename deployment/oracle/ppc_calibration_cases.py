"""Reconstruct time-bounded reference examples from a pinned private review, without caching raw evidence."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
import uuid

ARCHIVE_SHA = 'be2e2f4432820d5416c1e3c5c3fa47ca8b5bb24e3faef475914e52df7eac60b3'
ORIGINAL = Path('/srv/fhb/ppc-grading-handoff/ppc-grading-handoff-20261207T231621Z/ppc-grading-checkpoint.tar.gz.cloud.age')
RECEIPT = Path('/srv/fhb/system/runtime-state/cloud-jobs/ppc-grading/initial-receipt.json')
# Only hashes of original UUIDs and utterances belong in Git.
COLD_CALL = '434f6f1b4e8913e4b624bd4332fdd539f58e61e5d400610ef2a80165bc6c4609'
COLD_NOTE = '1bd7c177ab4ab54ac953dbbd68d3b478f8ab004f81836734e738180ea30a61a9'
COLD_NOTE_TEXT = '9de52f8b1d9b152c7eb72907fdf9e049b9af662f1eafb7fd517031e766161a41'
RETAIL_CALL = 'cd371fef6df4f9e96e54bc28cc5c4280288ee1a93b7924226384e5b16cfad539'
RETAIL_TURN = 'c19c87dd6e37f5c211fd7e8a7fbf0db4b1d0068c4f59fb273509fdb657962430'
VOICE_CALL = 'd4d897c97756d301adf85adae792f3c3d9feb169aa10b4feb4e2461a181a3fb5'
EXPECTED = {'dated-delivered-offer':'Offer Made - Cold','retail-preference':'Seller Asking Retail',
            'hypothetical-then-refusal':None,'carrier-and-mislabeled-rep':None,
            'postponed-sale':'Opportunity','actual-refusal':'Not Interested',
            'wrong-property':None,'negated-refusal':None,'no-delivered-offer':None}
HISTORICAL_POSITIVES = {'Offer Made - Cold':'dated-delivered-offer','Seller Asking Retail':'retail-preference'}


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def exact(rows, ident):
    matches=[row for row in rows if sha(row['id'])==ident]
    if len(matches)!=1:
        raise ValueError('Calibrated original not found uniquely')
    return matches[0]


def verified_contact(profile,call):
    contact=profile.get('contact') or {}
    phone=call.get('fromE164') if call.get('direction')=='inbound' else call.get('toE164')
    return (profile.get('lead_id',profile['lead']['id'])==profile['lead']['id']==call.get('leadId') and contact.get('id')
            and contact['id']==profile['lead'].get('contact_id')==call.get('contactId')
            and phone and phone in {p.get('e164') for p in profile.get('phones',[]) if not p.get('bad_at')})


def example(name, call, anchors, note=None):
    streams={'calls':[call], 'notes':[note] if note else [],'messages':[]}
    return {'name':name,'lid':call['leadId'],'since':call['startedAt'],'streams':streams,
            'refs':{(k,r['id']) for k,rs in streams.items() for r in rs},'anchors':set(anchors)}


def historical_cases():
    receipt=json.loads(RECEIPT.read_bytes())
    if receipt.get('archive_sha256')!=ARCHIVE_SHA or receipt.get('source_files')!=37:
        raise ValueError('Unrecognized historical checkpoint receipt')
    raw=subprocess.check_output(['/usr/local/bin/age','-d','-i','/srv/fhb/keys/host-recovery',str(ORIGINAL)])
    if hashlib.sha256(raw).hexdigest()!=ARCHIVE_SHA:
        raise ValueError('Frozen source has changed')
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        def load(name):
            return json.load(archive.extractfile(name))
        ex=load('private/exceptions-recheck/current-source-evidence.json')['source']
        data=load('private/current-source-evidence.json')
        decisions=load('outputs/ppc-grading-refresh-2026-12-07/lead-review.json')
        decisions+=load('outputs/ppc-exceptions-recheck-2026-12-07/lead-review.json')
    final={r['leoId']:r for r in decisions}
    calls={c['id']:c for entry in data['deepCalls'].values() for c in entry['calls']}
    calls.update({c['id']:c for entry in ex.values() for c in entry['calls']['calls']})
    cold=exact(calls.values(),COLD_CALL)
    retail=exact(calls.values(),RETAIL_CALL)
    carrier=exact(calls.values(),VOICE_CALL)
    for call,stage in [(cold,'Offer Made - Cold'),(retail,'Seller Asking Retail'),(carrier,'No Contact')]:
        lid=call['leadId']; profile=ex.get(lid,{}).get('detail') or data['details'][lid]
        if not verified_contact(profile,call) or final[lid]['to']!=stage:
            raise ValueError('Original grade or subject identity changed')
    note=exact(ex[cold['leadId']]['notes']['notes'],COLD_NOTE)
    if (sha(note['body'])!=COLD_NOTE_TEXT or not (note.get('author') or {}).get('userId')
            or note['leadId']!=cold['leadId'] or note['createdAt']<=cold['startedAt']):
        raise ValueError('Later human decision no longer matches')
    final_offer=example('dated-delivered-offer',cold,[COLD_NOTE_TEXT],note)
    final_offer['profile']=ex[cold['leadId']]['detail']
    return [final_offer,
            example('retail-preference',retail,[RETAIL_TURN]),
            # Earlier as-of call before the later human record. Only abstention counts.
            example('hypothetical-then-refusal',cold,['eeba284f3625b3612d29862f56e2c04416942449d43e91281200bdbffd299889',
                                                       'def7662d55e252279e776163f4779e35d0d579b7d87b4262e5da5f6cbf4e2282']),
            example('carrier-and-mislabeled-rep',carrier,['b2a847ce89de86376cc294c8948f56fcb5b4a29c6b8c2e1181e1b0050e73d3a5',
                                                           'e218364c3a0b7f86958370ff16b46132956aad6cdc032d3972eb898ad72bac93'])]


def synthetic_cases():
    pairs={
        'postponed-sale':('Would you consider selling?','Yes. I want to sell after my move this summer. Please follow up then.'),
        'actual-refusal':('Would you consider selling?','I have decided to keep this house. I do not want to sell it.'),
        'wrong-property':('We called about the first property. Have you decided about that one?',
                          'No decision on that property. My comment about selling was about a different house.'),
        'negated-refusal':('When you said no, did that mean you had decided against selling?',
                           'No, that is not what I meant. I have not decided either way.'),
        'no-delivered-offer':('This is hypothetical. We have no approved offer. Would an example price help?',
                              'An example is fine, but I am not deciding whether to sell or on what terms.')}
    cases=[]
    for name,(rep,seller) in pairs.items():
        call={'id':str(uuid.uuid5(uuid.NAMESPACE_URL,'fhb-calibration/call/'+name)),
              'leadId':str(uuid.uuid5(uuid.NAMESPACE_URL,'fhb-calibration/fixture/'+name)),
              'direction':'outbound','startedAt':'2026-01-01T12:00:00Z','transcript':'Rep: '+rep+'\nSeller: '+seller}
        cases.append(example(name,call,[sha(seller)]))
    return cases
