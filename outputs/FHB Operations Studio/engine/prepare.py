import collections
import csv
from decimal import Decimal
import json
import re
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

from paths import FOUNDATION, STATE, vault
from deal_evidence import changes_since_review,evidenced_tim_choice,ownership_current,read_decisions,review_instant

def rows(db, sql): return [dict(r) for r in db.execute(sql)]
def cents(n): return int(Decimal(str(n)) * 100)
def quarter(month): return month[:4]+' Q'+str((int(month[5:7])-1)//3+1)

def intake_records(v, signed=None):
    accepted = set()
    if signed is None:
        source = STATE / "sources/leo.json"
        if source.exists():
            census = json.loads(source.read_text())
            if census.get("schema") == 1 and census.get("complete") is True:
                signed = signed_packet(census)
    if signed:
        for deal in [*signed["deals"], *signed["outsideDeals"]]:
            review = deal.get("actionReview") or {}
            check = deal.get("evidenceCheck") or {}
            if (not check.get("complete") or not review.get("fingerprint") or review.get("schema") != check.get("schema")
                    or review["fingerprint"] != check.get("fingerprint") or review.get("monitoring") == "released"
                    or not ownership_current(review) or (review.get("review_after") and
                    review_instant(review["review_after"]) <= datetime.now(timezone.utc))):
                continue
            for action in [review, *(review.get("additional") or [])]:
                if evidenced_tim_choice(action, review.get("references", [])):
                    accepted.add((deal["id"], action["action"].strip()))

    records=[]
    folder = v/'FHB Operations/Inbox/Handoffs'
    for p in sorted(folder.glob('*.md')):
        fields, _ = parse_note(p)
        supplied=fields.get('checkpoint','')
        if supplied:
            try: date.fromisoformat(supplied)
            except ValueError: supplied='Invalid date'
        source = fields.get('source','')
        leads = set(re.findall(r'https://leo\.sm3marketing\.com/leads/([0-9a-fA-F-]{36})(?=[/?#\s)\]]|$)', source))
        next_action = fields.get('next_action','').strip()
        accepted_here = len(leads) == 1 and (next(iter(leads)), next_action) in accepted
        records.append(dict(timAccepted=accepted_here,link='[['+p.relative_to(v).with_suffix('').as_posix()+'|'+p.stem+']]',owner=fields.get('owner',''),
                            action=fields.get('next_action',''),evidence=fields.get('source',''),due=supplied,
                            status=fields.get('status','').lower(),decision=fields.get('decision_for','')))
    return records

def parse_note(path):
    text=path.read_text(encoding='utf-8')
    if not text.startswith('---\n'): return {},text
    head,sep,body=text[4:].partition('\n---\n')
    if not sep: return {},text
    fields={}
    for line in head.splitlines():
        k,sep,s=line.partition(':')
        if not sep or not re.fullmatch(r'[a-zA-Z_]+',k): continue
        s=s.strip()
        if s.startswith('"') and s.endswith('"'):
            try:s=json.loads(s)
            except ValueError:s=s[1:-1]
        elif s.startswith("'") and s.endswith("'"):s=s[1:-1].replace("''","'")
        fields[k]=s.strip() if isinstance(s,str) else ''
    return fields,body

def reviewed_tasks(foundation):
    """A later review supersedes only the exact task IDs it checked."""
    base=sorted((foundation/'evidence/task-reviews').glob('*.json'))
    updates=sorted((foundation/'evidence/operations-task-updates').glob('*.json'))
    paths=base[-1:]+updates
    if not paths:return None
    from datetime import date, datetime, timezonetime
    documents=[json.loads(p.read_text()) for p in paths]
    documents.sort(key=lambda d:datetime.fromisoformat(d['rechecked_at'].replace('Z','+00:00')),reverse=True)
    seen=set()
    cases=[]
    for doc in documents:
        for case in doc['cases']:
            remaining=[]
            for task in case['tasks']:
                key=(case['lead_id'],task['id'])
                if key not in seen:
                    remaining.append({k:task.get(k) for k in ('id','title','owners','due_at')})
                    seen.add(key)
            if remaining:
                cases.append(dict(lead_id=case['lead_id'],bucket=case['bucket'],title=case['title'],
                                  action=case['action'],condition=case.get('condition',''),tasks=remaining,
                                  reviewedAt=doc['rechecked_at']))
    return dict(at=documents[0]['rechecked_at'],cases=cases)

def signed_packet(leo):
    if leo.get('schema')!=1 or leo.get('complete') is not True:raise ValueError('A complete Leo census is required')
    sr=max((FOUNDATION/'evidence/signed-deal-reviews').glob('*.json'),key=lambda p:p.name,default=None)
    reviewed=json.loads(sr.read_text()) if sr else {'cases':[],'rechecked_at':None}
    by_id={r['lead_id']:dict(bucket=r['bucket'],action=r['action']) for r in reviewed['cases']}
    history={}
    action_records = read_decisions(FOUNDATION/'evidence/signed-next-actions',history)
    def with_evidence(row):
        prior=action_records.get(row['id'])
        checked=leo.get('deal_evidence',{}).get(row['id'])
        return dict(row,review=by_id.get(row['id']),
                    actionReview={k:v for k,v in prior.items() if k!='record_index'} if prior else None,
                    evidenceCheck={k:v for k,v in checked.items() if k!='record_index'} if checked else None,
                    changedRecords=changes_since_review(prior or {},checked or {}))
    deals = [with_evidence(row) for row in leo['deals']]
    outside = [with_evidence(row) for row in leo.get('previously_reviewed_outside',[])]
    return dict(captured=leo['captured_at'],captureStarted=leo.get('started_at'),reviewAt=reviewed['rechecked_at'],
                tasks=leo['tasks'],deals=deals,outsideDeals=outside,signedHistory=list(history.values()))

def packet(leo,batch,now,source_mode):
    if leo.get('schema')!=1 or leo.get('complete') is not True: raise ValueError('A complete Leo census is required')
    db=sqlite3.connect((FOUNDATION/'FHB.sqlite').resolve().as_uri()+'?mode=ro',uri=True)
    db.row_factory=sqlite3.Row
    try:
        db.execute('BEGIN')
        v=vault()
        streets={r['lead_id']:', '.join(s for s in (r['street'],r['city'],r['state']) if s) for r in db.execute('select lead_id,street,city,state from leads')}
        info=json.loads((FOUNDATION/'Verification.json').read_text())
        cap=FOUNDATION/'captures'/info['capture']
        fin=json.loads((cap/'finance.json').read_text())
        periods=fin['period']; scope=json.loads((FOUNDATION/'evidence/2026-11-27/scope.json').read_text())
        totals=dict(revenue=cents(fin['totals']['revenue']),expenses=cents(fin['totals']['expense']),profit=cents(fin['totals']['profit_before_unresolved']))
        qs={}
        for r in db.execute('select * from company_profit order by month'):
            label=quarter(r['month']); q=qs.setdefault(label,dict(quarter=label,revenue=0,expenses=0,profit=0,tim=0,cris=0))
            for k,col in [('revenue','revenue_cents'),('expenses','expense_cents'),('profit','profit_cents')]: q[k]+=r[col]
        if any(sum(q[k] for q in qs.values())!=totals[k] for k in totals):raise ValueError('Monthly and published P&L totals differ')
        for r in db.execute('select owner,accounting_date,allocated_cents from owner_allocations join ledger_components using(component_id)'):
            who={'Tim Mudryak':'tim','Cris Santos':'cris'}.get(r['owner'])
            if who: qs[quarter(r['accounting_date'])][who]+=r['allocated_cents']
            elif r['allocated_cents']: raise ValueError('Unassigned owner distribution requires a separate column')
        cats=collections.defaultdict(lambda:[0,0,0,0])
        for r in db.execute('select category,accounting_date,expense_cents from ledger_components where expense_cents != 0'):
            if r['accounting_date'][:4]!=periods[0][:4]: raise ValueError('Expense category view expects a single accounting year')
            cats[r['category']][int(quarter(r['accounting_date'])[-1])-1]+=r['expense_cents']
        if sum(sum(values) for values in cats.values())!=totals['expenses']:raise ValueError('Expense categories do not tie')
        finance=dict(period=periods,basis=fin['basis'],totals=totals,quarters=[qs[k] for k in sorted(qs)],
                     categories=[dict(category=k,quarters=a) for k,a in sorted(cats.items(),key=lambda p:-sum(p[1]))],
                     controls=db.execute('SELECT count(*) from controls').fetchone()[0],qboThrough=fin['qbo']['through_date'],
                     qboProfit=cents(fin['qbo']['profit']),deltaDescription='The working ledger includes the selected later entries described above.')
        ads=rows(db,'select period,start_date,end_date,cost_cents,impressions,clicks,conversion_hundredths from ad_reports order by start_date')
        campaigns=rows(db,'select period,campaign,cost_cents,clicks,conversion_hundredths from campaign_spend order by period,cost_cents desc,campaign')
        for window in ads:
            detail=[r for r in campaigns if r['period']==window['period']]
            # Campaign line amounts are rounded independently by the source.
            for field in ['cost_cents','conversion_hundredths']:
                if not detail or abs(sum(x[field] for x in detail)-window[field])>max(1,len(detail)/2): raise ValueError('Campaign detail differs from source window: '+field)
        marketing=dict(periods=ads,campaigns=campaigns,scopeDate=scope['date'],matches=rows(db,'select result,count(*) as n from ppc_inquiries group by result order by n desc'))
        signed=signed_packet(leo)
        deals=signed['deals']
        task_review=reviewed_tasks(FOUNDATION)
        by_addr={r['id']:r['address'] for r in deals}
        tasks=[dict(t,address=by_addr.get(t['lead_id']) or streets.get(t['lead_id'])) for t in leo['tasks']]
        return dict(schema=1,batch=batch,prepared=now,captured=leo['captured_at'],captureStarted=leo.get('started_at'),sourceMode=source_mode,
                    reviewAt=signed['reviewAt'],taskReview=task_review,tasks=tasks,deals=deals,outsideDeals=signed['outsideDeals'],signedHistory=signed['signedHistory'],finance=finance,marketing=marketing,
                    intake=intake_records(v,signed),gaps=rows(db,'select topic,coverage,next_evidence from gaps'),
                    foundation=(FOUNDATION/'Start Here.html').as_uri())
    finally:
        db.close()

def ai_input(batch,now):
    v=vault();p=v/'FHB Operations/Inbox/AI work request.md';fields,body=parse_note(p)
    prompt=body.split('<!-- request -->',1)[-1].strip()
    if not prompt:raise ValueError('Write a question in AI work request.')
    if len(prompt)>2800:raise ValueError('The local question exceeds 2,800 characters. Use a shorter request.')
    sources=[]
    for key in ('source_one','source_two'):
        name=fields.get(key,'').removeprefix('[[').removesuffix(']]')
        if not name:continue
        root=v/'FHB Operations';hits=[n for d in ('Playbooks','Reference') for n in (root/d).glob('*.md') if n.stem==name]
        if len(hits)!=1:raise ValueError('Source note not found in Playbooks or Reference: '+name)
        _,s=parse_note(hits[0]);sources.append(dict(label='S'+str(len(sources)+1),name=name,text=s[:3200],excerpt=len(s)>3200))
    if not sources:raise ValueError('Select at least one playbook or reference in AI work request.')
    return dict(batch=batch,prepared=now,question=prompt,sources=sources)
