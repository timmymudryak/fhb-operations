"""Additional frozen evidence benchmarks. Leaves the first calibration and its paid receipts alone."""
import csv
import io
import json
import re
import subprocess
import tarfile
import uuid

import ppc_calibration_cases as baseline
import ppc_semantic_review as semantic
import ppc_openai_review as api

CALL='c5d75065f74a49e9461a40cbaecf8c463e5461f2bc0e421517515ed9e2f4e0c9'
TRANSCRIPT='07121ef0a5ecd5ff5cc5f657566240fa7f616d81cc96c73c11f9c5c1cf9bb177'
HUMAN_NOTE='74a2e95ae0f15a3b1d7e92d9b936bb2ae25de7f2a305a079ec8f643b2d813c10'
NOTE_BODY='7a92e7bfa09d83694dc278bdd118aa69294ff2c0bf386e393a1c71957fd5ac8c'
COUNTERPARTY='439721f6b4c42d3e995c2bb3af133da93debd6513b2ff8e5fc6b9c28577e4029'
DISPOSITION='6afacbcecdc57dd27812f59a51e86c399168732c37e4d197938fc60119259f88'
MESSAGES={
    'planned-listing':('c0489348d3213e1f5814b07f630d8e6aaab89de9a731520edc2811aa7fbc943d',
                       'e6071e56316ab44fe9a13ed11908baa54b1885c177657b84dc154db83b674a34'),
    'as-is-and-moving':('701050747a937ec38dd024ebce6e3c4f4b8694bfce9364c774edc94b904021e3',
                        '8919dfe5feb10889138b2387d478ce1164a269f4a55b0d5a2c19059846122fd0')}
SUPPLEMENT_RUBRIC="""For this PPC pipeline an unavailable FHB acquisition because the seller actually sold
or committed this same property to a different buyer qualifies as Bust. A rep's suspicion, another
property, a buyer expressing interest, a hypothetical outside offer or an unresolved misunderstanding
does not establish an outside sale. Cite both the counterparty context and the seller's own outcome.
Never treat an anticipated closing date as an FHB closing, transfer of title or funding."""


def frozen():
    receipt=json.loads(baseline.RECEIPT.read_bytes())
    if receipt.get('archive_sha256')!=baseline.ARCHIVE_SHA or receipt.get('source_files')!=37:
        raise ValueError('unknown_source_checkpoint')
    raw=subprocess.check_output(['/usr/local/bin/age','-d','-i','/srv/fhb/keys/host-recovery',str(baseline.ORIGINAL)])
    if api.hashlib.sha256(raw).hexdigest()!=baseline.ARCHIVE_SHA:
        raise ValueError('changed_source_checkpoint')
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        source=json.load(t.extractfile('private/exceptions-recheck/current-source-evidence.json'))['source']
        grades=json.load(t.extractfile('outputs/ppc-exceptions-recheck-2026-12-07/lead-review.json'))
    return source,{r['leoId']:r['to'] for r in grades}


def party_roles(profile,call,notes):
    """Reconcile a numbered rep introduction to the assigned native user, contacted seller and this property."""
    owner=(profile.get('owners') or {}).get('acquisitions') or {}
    if (not baseline.verified_contact(profile,call) or call.get('direction')!='outbound'
            or call.get('status')!='completed' or not call.get('answeredAt') or call.get('voicemail')
            or not owner.get('user_id') or call.get('answeredByUserId')!=owner['user_id']
            or profile['lead'].get('assigned_to')!=owner['user_id']
            or not call.get('contactName') or call['contactName']!=profile['contact'].get('full_name')):
        raise ValueError('numbered_party_attribution_unverified')
    street=(profile.get('property_street') or '').strip().casefold()
    if not street or not any(n.get('leadId')==call['leadId'] and n.get('createdAt','')<call['startedAt'] and
                             (n.get('author') or {}).get('userId') and street in (n.get('body') or '').casefold() for n in notes):
        raise ValueError('numbered_property_attribution_unverified')
    lines=[]
    for raw in call['transcript'].splitlines():
        if not raw.strip():
            continue
        m=re.fullmatch(r'(Speaker [12]):[ \t]*(.+)',raw)
        if not m:
            raise ValueError('numbered_speakers_unverified')
        lines.append((m[1],m[2]))
    roles={speaker for speaker,_ in lines}
    if roles!={'Speaker 1','Speaker 2'}:
        raise ValueError('numbered_speakers_unverified')
    seller_name=(profile['contact'].get('first_name') or '').casefold()
    rep_name=(owner.get('name') or '').split()
    if not rep_name or not seller_name:
        raise ValueError('numbered_party_attribution_unverified')
    rep_name=rep_name[0].casefold()
    intros=[]
    for speaker,text in lines[:4]:
        m=re.fullmatch(r'(?:hey|hi|hello)[, ]+([a-z]{3,})[,.! ]+(?:this is|it is|it.s) ([a-z]{3,}) (?:with|from)(?:\s+.{0,100})?[,.!]?',text,re.I)
        if m:
            other,self_name=(w.casefold() for w in m.groups())
            # Both names must identify distinct, corroborated parties. Nickname prefixes
            # are only accepted where the other verified party could not also match.
            if seller_name.startswith(other) and rep_name.startswith(self_name) and not (
                    seller_name.startswith(self_name) or rep_name.startswith(other)):
                intros.append(speaker)
    if len(intros)!=1:
        raise ValueError('numbered_speaker_introduction_unverified')
    return lines,{role:('rep' if role==intros[0] else 'seller') for role in roles}


def historical_bust(source,grades):
    matching=[(e,c) for e in source.values() for c in e['calls']['calls'] if baseline.sha(c['id'])==CALL]
    if len(matching)!=1:
        raise ValueError('original_call_not_unique')
    e,call=matching[0]
    notes=e['notes']['notes']
    note=baseline.exact(notes,HUMAN_NOTE)
    if (grades.get(call['leadId'])!='Bust' or baseline.sha(call['transcript'])!=TRANSCRIPT or
            baseline.sha(note['body'])!=NOTE_BODY or not (note.get('author') or {}).get('userId') or
            note.get('leadId')!=call['leadId'] or not note['createdAt']<call['startedAt']):
        raise ValueError('outside_sale_source_or_historical_grade_changed')
    lines,roles=party_roles(e['detail'],call,notes)
    normalized={**call,'transcript':'\n'.join(roles[label].title()+': '+s for label,s in lines)}
    case=baseline.example('confirmed-outside-sale',normalized,[COUNTERPARTY,DISPOSITION],note)
    case['since']=note.get('editedAt') or note['createdAt']
    case.update(expected='Bust',mode='native-numbered-call',raw_transcript=call['transcript'],origin_call=call['id'],
                required=[[('rep',COUNTERPARTY)],[('seller',DISPOSITION)]])
    return case


OPPORTUNITY_SOURCE='401aaf5d7c9da090cff15189bde4b9fd007d6aeba6d39e323a9aa7ceefdd1e50'
OPPORTUNITY_CALL='34f5470bd5804ce1f1e62217f89bedbdf9295af009357cec4359ff3254d9c6c5'
OPPORTUNITY_GRADE='abfbd69e35539782bccad176a28a90e6ae37e8366ce70320935f5264bb13209f'
INTENT_QUESTION='f4fe06190587f0b407457cc45f2924edfdfeb02d0d8d884146b2ecf853a4db3c'
PROPERTY_BACKGROUND='ede043f642f21e706f2a29f0cfc0717ed7940074558dc2e86b6ecae63b4100ab'
CALLBACK='2084a0efdd1eb887907754cfbe78f5943c236709b7774821fe8d2ce72966c8d7'
SHIFT='130b6c3231b7f6c8c8da324bfc56b934fa067ff4a50b1d524473bc23a4e5962f'


def historical_opportunity(raw):
    if api.hashlib.sha256(raw).hexdigest()!=OPPORTUNITY_SOURCE:
        raise ValueError('changed_opportunity_checkpoint')
    record=json.loads(raw)
    call,profile=record['call'],record['profile']
    decision=json.loads(record['grade_source'])
    rows=list(csv.DictReader(io.StringIO(record['export_source'])))
    old='\n'.join(row for row in record['ui_transcript_source'].splitlines() if row.startswith(('Rep:','Seller:')))
    phone=lambda value:re.sub(r'\D','',value).removeprefix('1')
    if (baseline.sha(call['transcript'])!=OPPORTUNITY_CALL or old.strip()!=call['transcript'].strip() or
            baseline.sha(record['grade_source'])!=OPPORTUNITY_GRADE or len(rows)!=1 or decision.get('to')!='Opportunity'
            or not all(decision.get(k) is True for k in ('verifiedAfterReload','verifiedInFreshExport','phoneEmailMatch'))
            or rows[0]['stage']!=decision['to'] or rows[0]['Opportunity ID']!=decision['ghlOpportunityId']
            or phone(rows[0]['phone'])!=phone(call['toE164']) or decision['leoLeadId']!=call['leadId']
            or decision['callId']!=call['id'] or not baseline.verified_contact(profile,call)
            or call.get('answeredByUserId')!=(profile['owners']['acquisitions'] or {}).get('user_id')
            or call['durationSec']!=360 or call.get('status')!='completed' or not call.get('answeredAt')):
        raise ValueError('unverified_historical_opportunity')
    def canonical_street(text):
        text=re.sub(r'\bsouth\b','s',text.casefold())
        return re.sub(r'\broad\b','rd',text)
    if not profile.get('property_street') or canonical_street(profile['property_street']) not in canonical_street(call['transcript']):
        raise ValueError('opportunity_property_unverified')
    c=baseline.example('affirmative-intent-variable-shifts',call,[INTENT_QUESTION,PROPERTY_BACKGROUND,CALLBACK,SHIFT])
    c.update(expected='Opportunity',mode='native-role-labeled-call',
             required=[[('rep',INTENT_QUESTION)],[('seller',PROPERTY_BACKGROUND)],[('seller',CALLBACK),('seller',SHIFT)]])
    return c


def controls():
    cases=[]
    for name,rep,seller in [
            ('unconfirmed-outside-offer','Did you sign with the other buyer?',
             'I only have an example offer. I never agreed to it and have not decided whether to sell.'),
            ('work-pause-without-intent','Can we assume you want to sell just because your shifts have changed?',
             'No. The schedule is a separate issue. I have not decided whether to sell the property.'),
            ('different-property-outside-sale','Is our acquisition property the one you said you sold?',
             'No. I sold another house to someone else. I have made no decision about the house you called about.')]:
        call={'id':str(uuid.uuid5(uuid.NAMESPACE_URL,'supplement/call/'+name)),
              'leadId':str(uuid.uuid5(uuid.NAMESPACE_URL,'supplement/lead/'+name)),
              'startedAt':'2026-01-01T00:00:00Z','transcript':'Rep: '+rep+'\nSeller: '+seller}
        c=baseline.example(name,call,[baseline.sha(seller)])
        c.update(expected=None,mode='synthetic-call',required=[[('seller',baseline.sha(seller))]])
        cases.append(c)
    return cases


def prepared(case):
    turns,originals,times=semantic.prepare(case['lid'],case['streams'],case['since'],case['refs'],max_bytes=api.MAX_REQUEST)
    if case['mode']=='native-numbered-call':
        # Only the speaker prefixes were projected. The original native text remains the
        # source of truth for full-source hashes, turn numbering and every quoted word.
        original=case['raw_transcript']
        if baseline.sha(original)!=TRANSCRIPT:
            raise ValueError('changed_native_transcript')
        key=('calls',case['origin_call'])
        lines=[s.split(':',1)[1].lstrip(' \t') for s in original.splitlines() if s.strip()]
        unchanged=[t['text'] for t in turns if (t['kind'],t['id'])==key]
        if unchanged!=lines:
            raise ValueError('changed_native_transcript_turns')
        originals[key]=baseline.sha(original)
    return turns,originals,times


def request(case):
    turns,originals,times=prepared(case)
    raw,lookup=api.request_body(turns)
    obj=json.loads(raw)
    if case['name'] in {'confirmed-outside-sale','different-property-outside-sale','unconfirmed-outside-offer'}:
        obj['instructions']+='\n'+SUPPLEMENT_RUBRIC
    else:
        obj['instructions']+='\nFor Opportunity, cite the seller’s affirmative interest or property-specific conversation and the specific reason timing was deferred. A busy schedule alone is not seller interest.'
    body=json.dumps(obj,ensure_ascii=False,separators=(',',':')).encode()
    if len(body)>api.MAX_REQUEST:
        raise ValueError('source_window_exceeds_budget')
    return body,lookup,turns,originals,times


def citation_check(case,review):
    """Independently reconstruct exact source, role, date, quote and all pivotal context."""
    try:
        turns,originals,times=prepared(case)
        lookup={(t['kind'],t['id'],t['turn']):t for t in turns}
        verified=[]
        cited=set()
        for proof in review['citations']:
            t=lookup[proof['kind'],proof['id'],proof['turn']]
            a,n=proof['start'],proof['length']
            if type(a) is not int or type(n) is not int or a<0 or n<6 or a+n>len(t['text']):
                return False
            quote=t['text'][a:a+n]
            verified.append({**{k:proof[k] for k in ('kind','id','at','turn','speaker')},'quote':quote})
            cited.add((t['speaker'],baseline.sha(t['text'])))
        payload={k:review[k] for k in ('status','reason','suggested_stage')}
        answer=semantic.evaluate({**payload,'citations':verified},turns,originals,times)
        return (review['suggested_stage']==case['expected'] and review['status']==('proposal' if case['expected'] else 'unresolved')
                and review['citations']==answer['citations'] and
                all(any(item in cited for item in group) for group in case['required']))
    except (ValueError,KeyError,IndexError,AttributeError,TypeError):
        return False


def message_witnesses(source,grades):
    """Inspect separate evidence coverage. Never count a message as a call or release a stage."""
    output={}
    for name,(expected_id,digest) in MESSAGES.items():
        hits=[(e,m) for e in source.values() for m in e['messages']['messages'] if baseline.sha(m['id'])==expected_id]
        if len(hits)!=1:
            raise ValueError('historical_message_not_unique')
        e,m=hits[0];p=e['detail'];calls=e['calls']['calls']
        if (grades.get(m['leadId'])!='Opportunity' or not p.get('property_street') or
                m['leadId']!=p['lead']['id'] or m.get('contactId')!=p['contact']['id']
                or m.get('direction')!='inbound' or m.get('fromE164') not in {x.get('e164') for x in p['phones'] if not x.get('bad_at')}
                or baseline.sha(m['body'])!=digest or not m.get('createdAt')):
            raise ValueError('historical_message_or_party_changed')
        output[name]={'mode':'native-seller-message','grade':'Opportunity','source_sha256':digest,
                      'native_at':m['createdAt'],'existing_transcripts':sum(bool(c.get('transcript')) for c in calls),
                      'answered_missing_transcript':sum(bool(c.get('answeredAt')) and not c.get('transcript') for c in calls)}
    return output
