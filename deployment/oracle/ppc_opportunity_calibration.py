"""Authorize Opportunity from the previously funded, independent real call and timing control."""
from datetime import datetime,timezone
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

if __name__=='__main__' and sys.flags.isolated:
    sys.path.insert(0,str(Path(__file__).resolve().parent))
import ppc_calibration as base
import ppc_openai_review as api

STATE=Path('/srv/fhb/system/runtime-state/cloud-jobs/ppc-grading')
RECORD=base.DIR/'opportunity-release.json'
ORIGINAL='401aaf5d7c9da090cff15189bde4b9fd007d6aeba6d39e323a9aa7ceefdd1e50'
FUNDED='81b8a27d90bd797fe09f6554d4fa9d70389627b2b23d8d6603358e75af6de6e8'
FUNDED_FILE='2026-12-08.9b89b8d6510a4b79a6fd41e5111befab.json.age'
CODES=('ppc_opportunity.py','ppc_opportunity_calibration.py','ppc_decisions.py','ppc_release_evidence.py',
       'ppc_outcomes.py','field_evidence.py')
CASE_LABELS=('original_sale_intent_and_deferral','timing_without_intent')


def hashes():
    return {n:hashlib.sha256(Path(__file__).with_name(n).read_bytes()).hexdigest() for n in CODES}


def authorized(context,approval,ordinary,*,path=RECORD):
    denied={'permitted':False,'reason':'Opportunity requires independently verified original seller intent','receipt_sha256':None}
    try:
        record=base.trusted_json(path)
        if (not ordinary['permitted'] or record['context']!=context or record['prior_approval']!=api.canonical(approval)
                or record['base_benchmark']!=ordinary['receipt_sha256'] or record['programs']!=hashes()
                or record['historical_source']!=ORIGINAL or record['independent_original_report']!=FUNDED or not record['approved_at']):
            return denied
        cases=record['cases']
        if (set(cases)!=set(CASE_LABELS) or not all(row.get('independent_reopened') and
                re.fullmatch('[0-9a-f]{64}',row.get('authenticated_receipt','')) for row in cases.values()) or
                cases[CASE_LABELS[0]]['observed']!='Opportunity' or cases[CASE_LABELS[1]]['observed'] is not None):
            return denied
        return {'permitted':True,'reason':'verified_calibration','receipt_sha256':api.canonical(record)}
    except (OSError,KeyError,ValueError,TypeError):
        return denied


def reopened(name,digest):
    raw=subprocess.check_output(['/usr/local/bin/age','-d','-i','/srv/fhb/keys/host-recovery',str(STATE/name)])
    if hashlib.sha256(raw).hexdigest()!=digest:raise ValueError('changed original evidence')
    return json.loads(raw)


def timing_control():
    name='work-pause-without-intent'
    lead=str(uuid.uuid5(uuid.NAMESPACE_URL,'supplement/lead/'+name))
    record={'id':str(uuid.uuid5(uuid.NAMESPACE_URL,'supplement/call/'+name)),'leadId':lead,
            'startedAt':'2026-01-01T00:00:00Z','transcript':"Rep: Can we assume you want to sell just because your shifts have changed?\nSeller: No. The schedule is a separate issue. I have not decided whether to sell the property."}
    return record


def approve():
    from ppc_decisions import classify
    from ppc_release_evidence import independent_outcome,rehydrate,verified_refs
    if os.geteuid()!=0 or not sys.flags.isolated or not base.rooted(Path(__file__).resolve()):
        raise ValueError('trusted operator required')
    context=base.root_reviewer().release_context()
    approval=base.checked_approval(context)
    ordinary=base.authorize_stage('Offer Made - Cold',context=context)
    if not ordinary['permitted']:raise ValueError('base calibration not verified')
    raw=reopened('opportunity-20261201.json.cloud.age',ORIGINAL)
    old=reopened(FUNDED_FILE,FUNDED)
    if old['project']!=context['project'] or old['model']!=context['model'] or len(old['supplement']['reviews'])!=2:
        raise ValueError('prior funded evidence identity changed')
    call,profile=raw['call'],raw['profile']
    grade=json.loads(raw['grade_source']); exported=list(csv.DictReader(io.StringIO(raw['export_source'])))
    if (len(exported)!=1 or exported[0]['stage']!=grade['to'] or grade['to']!='Opportunity' or
            grade['callId']!=call['id'] or grade['leoLeadId']!=call['leadId'] or not base.cases.verified_contact(profile,call)
            or not all(grade.get(k) is True for k in ('phoneEmailMatch','verifiedInFreshExport','verifiedAfterReload'))):
        raise ValueError('historical native readback did not match')
    results={}
    for i,row in enumerate((call,timing_control())):
        lid=row['leadId'];stream={'calls':[row],'notes':[],'messages':[]}
        start=row['startedAt'];refs={('calls',row['id'])}
        old_result=old['supplement']['reviews'][i]
        if not all(old_result.get(k) is True for k in ('source_matches','independently_scored','response_verified','matches_expected_grade')):
            raise ValueError('unscored prior source')
        turns,originals,_=base.prepare(lid,stream,start,refs,max_bytes=api.MAX_REQUEST)
        body,_=api.request_body(turns)
        native=api.wire_scope(body,context['project'],lid,originals)
        review=api.service_ledger('cached',native,context)
        if (not review or not api.verify_provider_receipt(review,context) or api.canonical(review['provider_receipt'])!=old_result['receipt_sha256']
                or review.get('suggested_stage')!=('Opportunity' if i==0 else None) or review.get('status')!=('proposal' if i==0 else 'unresolved')):
            raise ValueError('authentic previous response unavailable')
        if i==0:
            if not verified_refs(profile,stream)==refs or not api.matches_current_request(review,profile,stream,start,refs):
                raise ValueError('normal production request changed')
            cited=rehydrate(review,profile,stream,start)
            deterministic=classify(profile,stream,None,'New PPC Leads',implicit_subject=True)[0]
            if deterministic!='Opportunity' or not independent_outcome('Opportunity',cited,stream,profile,True):
                raise ValueError('normal production Opportunity evidence check did not pass')
        results[CASE_LABELS[i]]={'observed':review.get('suggested_stage'),'independent_reopened':True,
                                'authenticated_receipt':api.canonical(review['provider_receipt']),'source_sha256':originals[('calls',row['id'])]}
    record={'context':context,'prior_approval':api.canonical(approval),'base_benchmark':ordinary['receipt_sha256'],
            'programs':hashes(),'historical_source':ORIGINAL,'independent_original_report':FUNDED,'cases':results}
    if RECORD.exists():
        former=base.trusted_json(RECORD)
        if {k:v for k,v in former.items() if k!='approved_at'}==record:return former
    record['approved_at']=datetime.now(timezone.utc).isoformat()
    base.install_private_json(RECORD,record)
    if not authorized(context,approval,ordinary)['permitted']:raise ValueError('opportunity release readback failed')
    return record

if __name__=='__main__':
    if sys.argv[1:]!=['approve-opportunity']:sys.exit('explicit approval action required')
    print(json.dumps(approve(),sort_keys=True))
