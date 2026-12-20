"""FHB read-only route policy. There is deliberately no inference or actions client."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time

HERE = Path(__file__).resolve().parent
P = json.loads((HERE/'policy.json').read_text())
LANES = P['lanes']
POLICY = hashlib.sha256((HERE/'policy.json').read_bytes()).hexdigest()
BUILD = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
SOURCES = P['receipt_inputs']
SAFE = dict(provider_calls=0, input_tokens=0, cached_tokens=0, output_tokens=0,
            model_returned=None, billed_usd=0, business_writes=0, notifications=0)
if P['mode'] != 'observe-only' or P['allow_inference'] is not False or P['maximum_attempts'] != 2:
    raise RuntimeError('unsupported policy')

def decision(task, quality, data, inputs, *, available=(), remaining=None, reserve=None,
             guaranteed=False, surface='oracle', prior=None):
    """A recommendation only. A timeout has unknown completion, so never retry it."""
    out = dict(version=P['version'], mode=P['mode'], task=task if task in P['tasks'] else 'unknown',
               selection=None, lane=None, recommended=None, eligible=False, **SAFE)
    def end(reason, **kw):
        return dict(out,reason=reason,**kw)
    if task not in P['tasks'] or quality not in ('routine','review','critical'):
        return end('unknown_task_or_quality')
    if surface not in ('oracle','n8n','codex') or data not in ('aggregate','synthetic','private','public'):
        return end('unsupported_surface_or_data')
    if type(inputs) is not int or inputs<0:
        return end('invalid_size')
    lane=P['tasks'][task]
    if lane=='rules':
        if quality!='routine' or data not in ('aggregate','synthetic'):
            return end('monitor_accepts_aggregate_only')
        return end('fixed_counter_checks_sufficient',lane='rules',selection='local-rules',eligible=True)
    if quality=='critical': lane='complex'
    if quality=='review' and lane=='read': lane='work'
    if lane=='read' and inputs>LANES[lane]['input_ceiling']: lane='work'
    if inputs>LANES[lane]['input_ceiling']: return end('reduce_context_first')
    first=lane
    reason='task_and_quality'
    if prior is not None:
        if not isinstance(prior,dict) or prior.get('lane')!=first or type(prior.get('attempts')) is not int or prior['attempts']!=1:
            return end('fallback_bound')
        if prior.get('status') not in ('validation_failure','unavailable'):
            return end('ambiguous_or_terminal_no_replay')
        lane=LANES[first]['next']
        if not lane: return end('fallback_bound')
        reason='validated_failure_one_fallback'
    if lane is not None and LANES[lane]['model'] not in available and prior is None:
        if LANES[lane]['next']:
            nextlane=LANES[lane]['next']
            if LANES[nextlane]['model'] in available:
                lane=nextlane
                reason='unavailable_one_fallback'
    if inputs>LANES[lane]['input_ceiling']: return end('reduce_context_first')
    model=LANES[lane]['model']
    out.update(lane=lane,recommended=model,route_reason=reason)
    if data=='private' and surface!='codex': return end('private_provider_not_authorized_for_pilot')
    if model not in available: return end('model_availability_unverified')
    if guaranteed is not True or type(remaining) is not int or type(reserve) is not int or reserve<=0:
        return end('no_proven_included_only_capacity')
    if remaining<reserve: return end('budget_exhausted')
    return end('shadow_only_no_provider',selection=model)

def stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat()
def valid(ok):
    if not ok: raise ValueError('invalid input')
def integer(d,k):
    n=d[k]
    valid(type(n) is int and 0<=n<=10**12)
    return n
def fixed(path,limit):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        valid(stat.S_ISREG(os.fstat(f.fileno()).st_mode))
        value=f.read(limit+1)
    valid(0<len(value)<=limit)
    return value
def unique(items):
    d=dict(items);valid(len(d)==len(items));return d
def when(s):
    valid(isinstance(s,str) and s.endswith(('Z','+00:00')) and len(s)<40)
    return dt.datetime.fromisoformat(s.replace('Z','+00:00'))

def classify(job, r, now):
    valid(job in SOURCES and type(r) is dict and r['ok'] is True)
    finish=when(r['finished'])
    valid(0<=(now-finish).total_seconds()<=SOURCES[job]['ttl'])
    valid(0<=(finish-when(r['started'])).total_seconds()<200)
    if job=='n8n':
        seq=r['execution']
        valid(type(seq) is str and re.fullmatch('[1-9][0-9]{0,18}',seq))
        q=r['learning']
        counters={k:integer(q,k) for k in ('notes','procedures','pending_events','verified_events','events','conflicts','changed')}
        valid(counters['notes']>0 and counters['procedures']>0)
        valid(counters['pending_events']+counters['verified_events']==counters['events'])
        status='review_counts' if counters['pending_events'] or counters['conflicts'] else ('refreshed' if counters['changed'] else 'unchanged')
    else:
        seq=r['started']
        valid(not r.get('audio_failed') and not r.get('general_failed'))
        counters={s+'_'+k:integer(r[s],k) for s in ('general','audio') for k in ('open_holds','added','held','deferred','blobs')}
        counters['file_queue_due']=integer(r,'file_queue_due')
        counters['missing_audio']=integer(r['audio'],'missing_audio')
        status='holds_or_queue' if any(n for k,n in counters.items() if not k.endswith(('_added','_blobs'))) else 'no_reported_backlog'
    return seq,status,counters

def observe(job,source,note,dbpath,now):
    start=time.monotonic_ns()
    cfg=SOURCES[job]
    v=fixed(note,65536)
    valid(hashlib.sha256(v).hexdigest()==cfg['sha256'] and cfg['anchor'].encode() in v)
    data=fixed(source,8192)
    r=json.loads(data,object_pairs_hook=unique)
    seq,outcome,counters=classify(job,r,now)
    plan=decision('monitor','routine','aggregate',0,surface=job)
    valid(plan['selection']=='local-rules' and plan['eligible'])
    receipt=dict(plan,job=job,source_event=seq,source_end=r['finished'],observed=stamp(),
                 invocation=os.getenv('INVOCATION_ID','offline'),policy_sha=POLICY,code_sha=BUILD,
                 evidence_sha=cfg['sha256'],source_sha=hashlib.sha256(data).hexdigest(),counts=counters,
                 result=outcome,elapsed_us=(time.monotonic_ns()-start)//1000)
    con=sqlite3.connect(dbpath,timeout=2)
    try:
        with con:
            con.execute('CREATE TABLE IF NOT EXISTS observed(job TEXT, seq TEXT, finished TEXT, hash TEXT, data TEXT, PRIMARY KEY(job,seq))')
            con.execute('BEGIN IMMEDIATE')
            old=con.execute('SELECT hash FROM observed WHERE job=? AND seq=?',(job,seq)).fetchone()
            if old:
                valid(old[0]==receipt['source_sha'])
                return dict(job=job,result='replay_suppressed',**SAFE)
            last=con.execute('SELECT seq,finished FROM observed WHERE job=? ORDER BY rowid DESC LIMIT 1',(job,)).fetchone()
            if last:
                valid(when(r['finished'])>when(last[1]))
                if job=='n8n':valid(int(seq)>int(last[0]))
            con.execute('INSERT INTO observed VALUES(?,?,?,?,?)',(job,seq,r['finished'],receipt['source_sha'],json.dumps(receipt,sort_keys=True)))
            con.execute("DELETE FROM observed WHERE datetime(finished)<datetime('now','-93 days') AND rowid NOT IN (SELECT max(rowid) FROM observed GROUP BY job)")
    finally:
        con.close()
    return receipt

if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser()
    ap.add_argument('job',choices=tuple(SOURCES))
    job=ap.parse_args().job
    try:
        root=Path('/run/fhb-model-route-'+job)
        result=observe(job,root/'event.json',root/'note.md',Path('/var/lib/fhb-model-route')/'ledger.sqlite',dt.datetime.now(dt.timezone.utc))
        print(json.dumps({k:v for k,v in result.items() if k in ('job','selection','reason','result','provider_calls','billed_usd','version')}))
    except Exception:
        print(json.dumps(dict(job=job,result='hold_invalid_stale_or_unavailable',**SAFE)))
        raise SystemExit(2)
