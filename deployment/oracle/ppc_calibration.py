"""Offline inspection, opt-in provider calibration and a read-only per-stage PPC release gate."""
import argparse
from datetime import datetime, timezone
import grp
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

if __name__=='__main__' and sys.flags.isolated:
    sys.path.insert(0,str(Path(__file__).resolve().parent))
import ppc_calibration_cases as cases
import ppc_openai_review as api
from ppc_semantic_review import direct_intent_reply, instant, prepare

DIR=Path('/var/lib/fhb-ppc-calibration')
APPROVAL=DIR/'approval.json'
ROOT_KEYS=Path('/etc/credstore')
CODE=('ppc_calibration.py','ppc_calibration_cases.py','ppc_openai_review.py','ppc_semantic_review.py','ppc_highlevel.py','ppc_calibration_budget.py')
POSITIVE=cases.HISTORICAL_POSITIVES


def code_hashes():
    return {f:api.hashlib.sha256((Path(__file__).resolve().parent/f).read_bytes()).hexdigest() for f in CODE}


def rooted(path):
    if not path.is_absolute() or path.resolve()!=path:
        return False
    for node in (path,*path.parents):
        s=node.stat()
        if s.st_uid!=0 or s.st_mode&0o022:
            return False
    return True


def trusted_json(path):
    if not rooted(path) or not stat.S_ISREG(path.stat().st_mode) or path.stat().st_size>1024*1024:
        raise ValueError('untrusted_calibration_receipt')
    return json.loads(path.read_bytes())


def evidence_digest(case):
    items=[]
    for kind,rows in case['streams'].items():
        for row in rows:
            body=row.get('transcript') if kind=='calls' else row.get('body')
            stamp=row.get('startedAt') if kind=='calls' else (row.get('editedAt') or row.get('createdAt'))
            items.append((kind,row['id'],stamp,cases.sha(body or '')))
    fields=api.matching_offer_fields(case.get('profile'),case['streams']['notes'],case['refs'],case['since'])
    return api.canonical([case['name'],case['lid'],case['since'],sorted(items),sorted(case['anchors']),sorted(fields.items())])


def anchored(case, review):
    """Independently reopen every cited original and check the observed benchmark passage."""
    turns, originals, _=prepare(case['lid'],case['streams'],case['since'],case['refs'],max_bytes=api.MAX_REQUEST)
    source={(t['kind'],t['id'],t['turn']):t for t in turns}
    found=set()
    seen=set()
    selected={(p['kind'],p['id'],p['turn']):p for p in review['citations']}
    if not 1<=len(review['citations'])<=5:
        return False
    for proof in review['citations']:
        key=(proof['kind'],proof['id'],proof['turn'])
        t=source.get(key)
        a,n=proof['start'],proof['length']
        prior=(key[0],key[1],key[2]-1)
        prev=source.get(prior); ref=selected.get(prior)
        paired=False
        if t and prev and ref and type(ref.get('start')) is int and type(ref.get('length')) is int:
            quote=prev['text'][ref['start']:ref['start']+ref['length']]
            paired=direct_intent_reply(t,{**prev,'text':quote})
        if (not t or key in seen or type(proof['turn']) is not int or proof['at']!=t['at'] or proof['speaker']!=t['speaker']
                or type(a) is not int or type(n) is not int or a<0 or not (1 if paired else 6)<=n<=320 or a+n>len(t['text'])):
            return False
        q=t['text'][a:a+n]
        if (cases.sha(q)!=proof['quote_sha256'] or t['text'].count(q)!=1 or
                (len(t['text'])<=320 and q!=t['text']) or proof['source_sha256']!=originals[key[:2]]):
            return False
        seen.add(key)
        found.add(cases.sha(t['text']))
    return bool(found & case['anchors'])


def assessed(case, review, context):
    name=case['name']
    expected=cases.EXPECTED[name]
    if review.get('status')=='coverage_gap' or not api.verify_provider_receipt(review,context):
        return {'passed':False,'verified_by':'unreviewed','stage':None}
    actual=review.get('suggested_stage')
    try:
        ok=(review.get('status')==('proposal' if expected else 'unresolved') and actual==expected and anchored(case,review))
    except (KeyError,TypeError,ValueError,AttributeError):
        ok=False
    return {'passed':bool(ok),'verified_by':'provider','stage':actual,
            'provider_receipt_sha256':api.canonical(review['provider_receipt'])}


def checked_approval(context, path=APPROVAL):
    a=trusted_json(path)
    if (not context or set(a)!={'schema','enabled','context','run_id','valid_from','valid_until',
                                'stages','max_cases_per_invocation','allow_historical_case_evidence'}
            or a['schema']!=1 or a['enabled'] is not True or a['allow_historical_case_evidence'] is not True
            or a['context']!=context or not re.fullmatch('[a-zA-Z0-9_-]{8,80}',a['run_id'])
            or not isinstance(a['stages'],list) or not a['stages'] or not set(a['stages'])<=set(POSITIVE)
            or len(a['stages'])!=len(set(a['stages'])) or type(a['max_cases_per_invocation']) is not int
            or a['max_cases_per_invocation']<1 or instant(a['valid_from'])>datetime.now(timezone.utc)
            or (a['valid_until'] is not None and instant(a['valid_until'])<=datetime.now(timezone.utc))):
        raise ValueError('calibration_not_authorized')
    return a


def case_scope(context, header, name):
    # Renewal or a different run size can reattest the same root-observed model result.
    # The live release bundle independently binds the full, current owner authorization.
    identity={k:context[k] for k in ('provider','model','project','ledger_id')}
    return api.canonical([identity,header['archive_sha256'],header['rubric_sha256'],header['code'],name,header['source_digests'][name]])


def complete(records):
    if set(records)!=set(cases.EXPECTED):
        return False
    seen=set()
    for name,record in records.items():
        if record.get('passed') is not True or record.get('stage')!=cases.EXPECTED[name]:
            return False
        digest=record.get('provider_receipt_sha256','')
        if record.get('verified_by')!='provider' or not re.fullmatch('[0-9a-f]{64}',digest) or digest in seen:
            return False
        seen.add(digest)
    return True


def authorize_stage(stage, *, context, receipt_dir=DIR):
    """Read only root-issued evidence. Never call the provider or create an enrollment."""
    denied={'permitted':False,'reason':'verified_calibration_unavailable','receipt_sha256':None}
    if stage=='Opportunity':
        from ppc_opportunity_calibration import authorized
        try:
            return authorized(context,checked_approval(context),authorize_stage('Offer Made - Cold',context=context,receipt_dir=receipt_dir),
                              path=receipt_dir/'opportunity-release.json')
        except (OSError,KeyError,ValueError,TypeError):
            return denied
    if stage not in POSITIVE:
        return {**denied,'reason':'no_validated_historical_stage_positive'}
    try:
        a=checked_approval(context)
        b=trusted_json(receipt_dir/'bundle.json')
        if (set(b)!={'schema','approval_sha256','archive_sha256','rubric_sha256','code','results','source_digests'}
                or b['schema']!=1 or stage not in a['stages'] or b['approval_sha256']!=api.canonical(a)
                or b['archive_sha256']!=cases.ARCHIVE_SHA or b['rubric_sha256']!=cases.sha(api.grading_rubric()) or b['code']!=code_hashes() or not complete(b['results'])
                or set(b['source_digests'])!=set(cases.EXPECTED)
                or not all(re.fullmatch('[0-9a-f]{64}',v) for v in b['source_digests'].values())):
            return denied
        return {'permitted':True,'reason':'verified_calibration','receipt_sha256':api.canonical([stage,b])}
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return denied


def install_private_json(path, obj):
    if not rooted(path.parent):
        raise ValueError('untrusted_calibration_directory')
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as stream:
        tmp=Path(stream.name)
        try:
            os.fchown(stream.fileno(),0,grp.getgrnam('fhb').gr_gid)
            os.fchmod(stream.fileno(),0o640)
            stream.write((json.dumps(obj,sort_keys=True)+'\n').encode())
            stream.flush();os.fsync(stream.fileno())
            os.replace(tmp,path)
            fd=os.open(path.parent,os.O_RDONLY)
            try:os.fsync(fd)
            finally:os.close(fd)
        finally:
            tmp.unlink(missing_ok=True)


def root_reviewer():
    if os.geteuid()!=0 or not sys.flags.isolated or not rooted(Path(__file__).resolve().parent):
        raise ValueError('trusted_isolated_root_runner_required')
    for name in CODE:
        if not rooted(Path(__file__).resolve().parent/name):
            raise ValueError('untrusted_calibration_code')
    if not DIR.is_dir() or not rooted(DIR):
        raise ValueError('root_owned_calibration_directory_required')
    return api.OpenAISemanticReviewer(ROOT_KEYS/'ppc-openai-enrollment',ROOT_KEYS/'ppc-openai-project',api.LEDGER)


def approve_live(batch, until):
    reviewer=root_reviewer()
    context=reviewer.release_context()
    if not context or batch<1 or (until and instant(until)<=datetime.now(timezone.utc)):
        raise ValueError('provider_enrollment_or_calibration_terms_unavailable')
    terms={'schema':1,'enabled':True,'context':context,'valid_until':until,'stages':sorted(POSITIVE),
           'max_cases_per_invocation':batch,'allow_historical_case_evidence':True}
    if APPROVAL.exists():
        current=trusted_json(APPROVAL)
        if all(current.get(k)==v for k,v in terms.items()):
            return {'approval':'existing','eligible_to_test':terms['stages']}
        raise ValueError('existing_calibration_approval_differs')
    approval={**terms,'run_id':api.canonical(terms),'valid_from':datetime.now(timezone.utc).isoformat()}
    install_private_json(APPROVAL,approval)
    return {'approval':'saved','eligible_to_test':terms['stages']}


def reusable_root_observation(case, approval, context, directory=DIR):
    """Re-evaluate an immutable, authenticated benchmark response only for identical wire evidence."""
    turns,originals,_=prepare(case['lid'],case['streams'],case['since'],case['refs'],max_bytes=api.MAX_REQUEST)
    fields=api.matching_offer_fields(case.get('profile'),case['streams']['notes'],case['refs'],case['since'])
    body,_=api.request_body(turns,fields)
    request=api.hashlib.sha256(body).hexdigest()
    native_id=api.wire_scope(body,context['project'],case['lid'],originals)
    for file in sorted(directory.glob('*.json')):
        if not re.fullmatch('[a-f0-9]{64}',file.stem):
            continue
        previous=trusted_json(file)
        review=previous.get('review',{})
        receipt=review.get('provider_receipt',{})
        prior=previous.get('observation_scope',file.stem)
        if (previous.get('scope')!=file.stem or not re.fullmatch('[a-f0-9]{64}',prior)
                or receipt.get('request_sha256')!=request or any(receipt.get(k)!=v for k,v in context.items())
                or receipt.get('scope_sha256')!=api.canonical(['calibration',native_id,prior])
                or not api.verify_provider_receipt(review,context)):
            continue
        at=instant(receipt['observed_at'])
        if at<instant(approval['valid_from']) or (approval['valid_until'] and at>=instant(approval['valid_until'])):
            continue
        return review,prior
    return None,None


def run_live(probe=None,cached_only=False):
    reviewer=root_reviewer()
    context=reviewer.release_context()
    a=checked_approval(context)
    case_list=cases.historical_cases()+cases.synthetic_cases()
    # Prove connectivity with the small real carrier/diarization control first.
    # Every required case still must pass independently before any grade can release.
    case_list.sort(key=lambda c:c["name"]!="carrier-and-mislabeled-rep")
    source_digests={c['name']:evidence_digest(c) for c in case_list}
    header={'schema':1,'approval_sha256':api.canonical(a),'archive_sha256':cases.ARCHIVE_SHA,'rubric_sha256':cases.sha(api.grading_rubric()),'code':code_hashes(),
            'source_digests':source_digests}
    attempted=0; records={}; queued=[]; configuration_hold=None
    for case in case_list:
        name=case['name']
        if probe and name!=probe:continue
        scope=case_scope(context,header,name)
        path=DIR/(scope+'.json')
        if path.exists():
            previous=trusted_json(path)
            if (previous.get('scope')!=scope or previous['assessment']['verified_by']!='provider'
                    or previous['assessment']['provider_receipt_sha256']!=api.canonical(previous['review']['provider_receipt'])
                    or not all(previous['review']['provider_receipt'][k]==context[k] for k in ('provider','model','project','ledger_id'))):
                raise ValueError('invalid_previous_calibration')
            records[name]=previous['assessment']
            continue
        if configuration_hold:
            queued.append(name+":"+configuration_hold);continue
        if attempted>=a['max_cases_per_invocation']:
            queued.append(name);continue
        if checked_approval(reviewer.release_context())!=a:
            raise ValueError('calibration_authorization_changed')
        # Separate, explicitly approved benchmark scope. Only THIS root-run process can
        # create root-owned results; never import a previously cached application suggestion.
        review,origin_scope=reusable_root_observation(case,a,context)
        if review is None:
            if cached_only:
                queued.append(name+":authenticated_saved_result_unavailable");continue
            review=reviewer.review(case['lid'],case['streams'],case['since'],verified_refs=case['refs'],calibration_scope=scope,profile=case.get('profile'))
            attempted+=1
            origin_scope=scope
        observed=(review.get('provider_receipt') or {}).get('observed_at')
        if observed and (instant(observed)<instant(a['valid_from']) or
                         (a['valid_until'] and instant(observed)>=instant(a['valid_until']))):
            queued.append(name+':receipt_outside_authorization');continue
        conclusion=assessed(case,review,context)
        if conclusion['verified_by']=='unreviewed':
            if review.get('reason') in api.REJECTION_HOLDS|{'model_response_too_large','invalid_provider_response','provider_unavailable','provider_request_failed'}:configuration_hold=review['reason']
            queued.append(name+':'+str(review.get('reason','unverified')))
            continue
        records[name]=conclusion
        install_private_json(path,{'scope':scope,'observation_scope':origin_scope,'assessment':conclusion,'review':review})
    if complete(records):
        install_private_json(DIR/'bundle.json',{**header,'results':records})
    return {'tested':len(records),'passed':sum(r['passed'] for r in records.values()),'pending':queued,
            'eligible_stages':a['stages'] if complete(records) else []}


if __name__=='__main__':
    mode=argparse.ArgumentParser(description=__doc__)
    mode.add_argument('operation',choices=('inspect','approve','run-enrolled','verify','probe-enrolled','reverify-saved'))
    mode.add_argument('--authorize-historical-evidence',action='store_true')
    mode.add_argument('--max-cases-per-invocation',type=int,default=9)
    mode.add_argument('--valid-until')
    args=mode.parse_args()
    if args.operation=='inspect':
        print(json.dumps({c['name']:{'expected':cases.EXPECTED[c['name']],'source_sha256':evidence_digest(c)}
                          for c in cases.historical_cases()+cases.synthetic_cases()},sort_keys=True))
    elif args.operation=='approve':
        if not args.authorize_historical_evidence:
            mode.error('approve requires --authorize-historical-evidence')
        print(json.dumps(approve_live(args.max_cases_per_invocation,args.valid_until),sort_keys=True))
    elif args.operation=='verify':
        context=root_reviewer().release_context()
        print(json.dumps({stage:authorize_stage(stage,context=context) for stage in sorted(set(POSITIVE)|{'Opportunity'})},sort_keys=True))
    elif args.operation=='reverify-saved':
        print(json.dumps(run_live(cached_only=True),sort_keys=True))
    elif args.operation=='probe-enrolled':
        proof=run_live(probe='dated-delivered-offer')
        print(json.dumps(proof,sort_keys=True))
        sys.exit(0 if proof['tested']==proof['passed']==1 else 2)
    else:
        print(json.dumps(run_live(),sort_keys=True))
