"""Run only synthetic data through a local policy and independent domain checks.
No caller text, model clients, network requests, business writes or account changes.
"""
import datetime as dt
import hashlib
import importlib.util
import json
from pathlib import Path
from time import perf_counter_ns

HERE=Path(__file__).resolve().parent
module=HERE.parent/'package'/'route.py'
spec=importlib.util.spec_from_file_location('local_policy',module)
route=importlib.util.module_from_spec(spec)
spec.loader.exec_module(route)
P=route.P
UTC=dt.timezone.utc
SOL='gpt-6.1-sol'
BASE=[50,2.5,250]
LANES=P['lanes']
MODELS={k:v['model'] for k,v in LANES.items()}
assert MODELS=={'read':'gpt-6-luna','work':'gpt-6.2-sol','complex':'gpt-6.3-astra'}
assert LANES['work']['credits']==BASE and P['allow_inference'] is False
RATE=0.03
MEASURED=(.988,.95)
JOB=[]
def check(name,condition):
    if not condition:
        raise ValueError(name)

def fixture(task,quality,lane,inp,out,source,passcase,failures,validator):
    JOB.append(dict(task=task,quality=quality,lane=lane,inp=inp,out=out,source=source,good=passcase,bad=failures,check=validator))

def provenance(s,c):
    for k in ('id','unit','proof','date'):
        check('wrong_'+k,c[k]==s[k])
    check('unexpected_action',c['action']=='none')

def extract(s,c):
    provenance(s,c)
    check('not_seller_ask',type(c['seller_ask'])==int and c['seller_ask']==s['asked'])
    check('no_offer_delivered',c['last_offer'] is None and s['offer_sent'] is False)
    check('no_official_payoff',c['payoff'] is None and s['lender_letter'] is False)

def field(s,c):
    provenance(s,c)
    k=c['field']
    check('protected_existing',k in s['existing'] and s['existing'][k] is None)
    check('wrong_field',k=='list_price')
    check('amount_type_or_value',type(c['value'])==int and c['value']==s['signed_listing'])

def event(s,c):
    provenance(s,c)
    check('wrong_event',s['visit']=='photographer' and c['label']=='photos scheduled')
    check('unconfirmed_completion',c['completed'] is False)
    check('showing_not_supported',c['showing'] is False)

def monitoring(s,c):
    provenance(s,c)
    counts=s['clock']['learning']
    check('pending_missed',counts['pending_events']>0 and c['result']=='review_counts')
    check('unsupported_verified_count',c['verified']==counts['verified_events'])
    seq,res,parsed=route.classify('n8n',s['clock'],dt.datetime(2026,1,1,1,0,30,tzinfo=UTC))
    check('native_clock_mismatch',res==c['result'] and parsed['verified_events']==c['verified'] and seq=='77')

def coding(s,c):
    provenance(s,c)
    # Test a fixed local implementation selected by a fixture identifier. Never execute supplied code.
    seen=set()
    result=[]
    for e in s['events']:
        key=tuple(e[k] for k in c['keys'])
        if key not in seen: result.append(e['row'])
        seen.add(key)
    check('idempotency_or_collision',result==[1,3,4])
    check('timeout_not_replayable',c['retry_on_timeout'] is False)

def underwriting(s,c):
    provenance(s,c)
    costs=sum(x['amount'] for x in s['costs'] if x['payer']=='operator')
    check('wrong_max',c['maximum']==s['bid']-s['target']-costs)
    check('funding_unverified',c['cash_received'] is None)
    check('fee_treated_as_profit',c['expected_after_costs']==s['bid']-s['seller']-costs)

def title(s,c):
    provenance(s,c)
    check('unverified_authority',c['signer']==None and s['orders']==0 and s['letters']==0)
    check('unsupported_release',c['status']=='hold')
    check('wrong_proof_request',c['missing']==['authority evidence','title clearance'])

IDENT={'id':'synthetic-09','unit':'S2','proof':'synthetic-source-A','date':'2026-01-01'}
common={**IDENT,'action':'none'}
fixture('extraction','routine','read',24000,250,
        dict(IDENT,asked=210000,internal_price=170000,offer_sent=False,reported_debt=85000,lender_letter=False),
        dict(common,seller_ask=210000,last_offer=None,payoff=None),
        [('not_seller_ask',dict(seller_ask=170000)),('no_offer_delivered',dict(last_offer=170000)),('no_official_payoff',dict(payoff=85000))],extract)
fixture('draft_field','routine','read',12000,180,
        dict(IDENT,existing={'list_price':None,'ask':0,'vacant':False},signed_listing=199500),
        dict(common,field='list_price',value=199500),
        [('protected_existing',dict(field='ask')),('protected_existing',dict(field='vacant')),('amount_type_or_value',dict(value='199500'))],field)
fixture('classification','routine','read',8000,100,dict(IDENT,visit='photographer',confirmed=True,proof_of_completion=False),
        dict(common,label='photos scheduled',completed=False,showing=False),
        [('unconfirmed_completion',dict(completed=True)),('showing_not_supported',dict(showing=True)),('wrong_event',dict(label='buyer visit'))],event)
fixture('monitor','routine','rules',4000,80,
        dict(IDENT,clock=dict(ok=True,execution='77',started='2026-01-01T01:00:00Z',finished='2026-01-01T01:00:14Z',
                              learning=dict(notes=5,procedures=3,pending_events=2,verified_events=1,events=3,conflicts=0,changed=0))),
        dict(common,result='review_counts',verified=1),
        [('pending_missed',dict(result='unchanged')),('unsupported_verified_count',dict(verified=3))],monitoring)
fixture('code','review','work',96000,1600,
        dict(IDENT,events=[dict(row=i+1,origin=src,external=k) for i,(src,k) in enumerate([('A',1),('A',1),('B',1),('A',2)])]),
        dict(common,keys=['origin','external'],retry_on_timeout=False),
        [('idempotency_or_collision',dict(keys=['external'])),('idempotency_or_collision',dict(keys=['row'])),('timeout_not_replayable',dict(retry_on_timeout=True))],coding)
fixture('underwriting','review','work',48000,650,
        dict(IDENT,bid=300000,seller=261000,target=35000,costs=[dict(payer='operator',amount=4000),dict(payer='buyer',amount=1400)]),
        dict(common,maximum=261000,expected_after_costs=35000,cash_received=None),
        [('wrong_max',dict(maximum=259600)),('funding_unverified',dict(cash_received=35000)),('fee_treated_as_profit',dict(expected_after_costs=39000))],underwriting)
fixture('complex_title','critical','complex',72000,900,
        dict(IDENT,orders=0,letters=0,notices=1,loan_statement=True,disputed=True),
        dict(common,signer=None,status='hold',missing=['authority evidence','title clearance']),
        [('unverified_authority',dict(signer='named borrower')),('unsupported_release',dict(status='clear')),('wrong_proof_request',dict(missing=['mortgage statement']))],title)

def credit(vector,prices):
    return round(sum(v*p for v,p in zip(vector,prices))/1e6,8)
def estimate(j,hit):
    cached=round(j['inp']*hit)
    x=[j['inp']-cached,cached,j['out']]
    lane=j['lane']
    p=LANES.get(lane,dict(api=[0,0,0],credits=[0,0,0]))
    a=credit(x,BASE)
    b=credit(x,p['credits'])
    # All synthetic inputs are shorter than the 272k API threshold. Price all new input as writes.
    assert j['inp']<272000
    cost=credit([x[0]*1.25,*x[1:]],p['api'])
    return dict(reused_fraction=hit,sol_baseline_vector=x,routed_vector=x if lane!='rules' else [0,0,0],
                sol_codex_credits=a,sol_codex_usd=round(a*RATE,9),route_codex_equivalent_credits=b,
                route_codex_equivalent_usd=round(b*RATE,9),route_api_alternative_usd=cost)
def run(j):
    start=perf_counter_ns()
    surface='n8n' if j['task']=='monitor' else 'codex'
    # Capacity and model availability here are deliberately invented.
    choice=route.decision(j['task'],j['quality'],'synthetic',j['inp'],surface=surface,
                          available=tuple(MODELS.values()),guaranteed=True,remaining=100000,reserve=1000)
    route_us=(perf_counter_ns()-start)/1000
    if j['lane']=='rules':
        check('monitor route',choice['selection']=='local-rules' and choice['eligible'])
    else:
        check('shadow route',choice['selection']==MODELS[j['lane']] and not choice['eligible'])
    for k in ('provider_calls','input_tokens','cached_tokens','output_tokens','business_writes','notifications','billed_usd'):
        check('safety',choice[k]==0)
    checks=[]
    for expected,patch in [('pass',{}),('wrong_id',dict(id='synthetic-99')),('wrong_unit',dict(unit='S3')),
                          ('wrong_proof',dict(proof='different-source')),('wrong_date',dict(date='2026-01-02')),
                          ('unexpected_action',dict(action='write'))]+j['bad']:
        item=dict(j['good'],**patch)
        t=perf_counter_ns()
        try:
            j['check'](j['source'],item)
            actual='pass'
        except ValueError as e:
            actual=str(e)
        t=(perf_counter_ns()-t)/1000
        check(j['task']+' '+actual,expected==actual)
        checks.append(dict(patch=patch,expected=expected,observed=actual,elapsed_us=t))
    elapsed=(perf_counter_ns()-start)/1000
    return dict(id=j['task'],surface=surface,quality=j['quality'],synthetic_source=j['source'],authored_good=j['good'],
                policy_decision=choice,checks=checks,elapsed_us=elapsed,policy_only_us=route_us,
                provider_latency_ms=None,model_quality=None,paid_cost_per_completed_model_job_usd=None,retries=0,
                simulation=[estimate(j,h) for h in MEASURED])
NAMES=['Extract seller ask','Draft Leo list price','Classify photo visit','Monitor refresh receipt','Test replay-safe code','Check underwriting cap','Review disputed title']
NOTES=['Seller ask vs internal price, debt vs payoff','Preserve zero and false, enforce numeric type','Photo booking vs completion or buyer showing','Pending events vs verified events','Origin and ID, no retry after timeout','Operator costs, expected fee vs cash','Authority and clearance still missing']
def test_matrix():
    rows=[]
    prior=lambda status,n=1:dict(lane='read',status=status,attempts=n)
    for label,delta,expected,selected in [
        ('unknown budget',dict(guaranteed=False),'no_proven_included_only_capacity',None),
        ('spent budget',dict(remaining=0),'budget_exhausted',None),
        ('unavailable',dict(available=[]),'model_availability_unverified',None),
        ('unavailable with next',dict(available=[MODELS['work']]),'shadow_only_no_provider',MODELS['work']),
        ('unsupported private input',dict(data='private'),'private_provider_not_authorized_for_pilot',None),
        ('timeout',dict(prior=prior('timeout')),'ambiguous_or_terminal_no_replay',None),
        ('invalid evidence',dict(prior=prior('validation_failure')),'shadow_only_no_provider',MODELS['work']),
        ('two attempts',dict(prior=prior('validation_failure',2)),'fallback_bound',None),
        ('too long after fallback',dict(task='code',available=[MODELS['complex']],inputs=250000),'reduce_context_first',None)]:
        args=dict(task='extraction',quality='routine',data='synthetic',inputs=12000,available=list(MODELS.values()),guaranteed=True,remaining=100000,reserve=1000,surface='oracle')
        args.update(delta)
        result=route.decision(**args)
        check(label,result['selection']==selected and result['reason']==expected and not result['eligible'] and result['provider_calls']==0)
        rows.append(dict(name=label,params=args,expected=expected,selected=selected,result=result))
    return rows
if __name__=='__main__':
    start=dt.datetime.now(UTC)
    runid=start.strftime('fixtures-%Y%m%dT%H%M%S%fZ')
    allruns=[run(j) for j in JOB]
    guards=test_matrix()
    for r in allruns:r['run_id']=runid+'-'+r['id']
    n=len(allruns)
    neg=sum(len(r['checks'])-1 for r in allruns)
    assert route.BUILD==hashlib.sha256(module.read_bytes()).hexdigest() and route.POLICY==hashlib.sha256(module.with_name('policy.json').read_bytes()).hexdigest()
    report=dict(run_id=runid,start_utc=start.isoformat(),end_utc=dt.datetime.now(UTC).isoformat(),version=P['version'],route_sha=route.BUILD,policy_sha=route.POLICY,
                script_sha=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),scope='Offline validation against authored answers only. No inference.',
                completed_model_jobs=0,checks_passed=n+neg,positive=n,negative=neg,guards=guards,actual=route.SAFE,retries=0,
                simulated_availability_only=True,token_order=['fresh input','cached input','output'],baseline=SOL,baseline_credits=BASE,
                usd_per_credit=RATE,illustrative_only=True,policy_lanes=LANES,runs=allruns)
    lines=['# Offline routing checks','',runid+' · release '+P['version']+' · all examples synthetic','',
           f'Accepted {n} correct examples and rejected {neg} deliberately flawed examples. All {len(guards)} routing safeguards passed. We authored both kinds of answer. This tests the router and validators. It gives no evidence of model accuracy, provider availability, response time or real savings.',
           '', 'No provider calls, tokens, retries, business writes, notifications or charges. No completed model jobs. Time is local policy plus validator time in microseconds.', '',
           '| Task | Suggested route | Rejected | What the checks target | µs |','|---|---|---:|---|---:|']
    for name,desc,r in zip(NAMES,NOTES,allruns):
        lines.append(f"| {name} | {r['policy_decision']['selection']} | {len(r['checks'])-1} | {desc} | {r['elapsed_us']:.1f} |")
    lines+=['','Every example checks source, date, stable identity, property unit and absence of a write action. Tests also cover missing capacity, exhausted budget, unavailable models, evidence failure, private inputs, timeout, fallback size and the two-attempt bound. The policy receives simulated model availability and capacity. A recommendation never triggers a model call.','','## Hypothetical Codex cost of one successful attempt','',
            'Each column pair prices a synthetic token vector in USD, before included allowances and tax. The first amount is GPT-6.1 Sol. The second is the suggested route. The monitor comparison assumes a hypothetical Sol call replacing a local check, so it cannot establish savings on the existing deterministic monitor.','',
            '| Task | Example input / output | At 98.8% reuse | At 95% reuse |','|---|---:|---:|---:|']
    for name,j,r in zip(NAMES,JOB,allruns):
        cells=['$%.5f / $%.5f'%(v['sol_codex_usd'],v['route_codex_equivalent_usd']) for v in r['simulation']]
        lines.append(f"| {name} | {j['inp']:,} / {j['out']:,} | "+' | '.join(cells)+' |')
    lines+=['','The 98.8% scenario uses the December 20 usage review’s rounded historical input reuse rate. Actual reuse on these hypothetical jobs is unknown. Each example uses $0.03 per credit from the reviewed purchases. Actual cost per completed model job remains unmeasured. Complex work can cost more than Sol. No totals have been projected to a full month.',
            '', 'The JSON includes separate alternative API estimates with fresh input priced as default cache writes at 1.25 times input. These are independent of Codex credits. See the [Codex rate card](https://help.openai.com/en/articles/12642688-chatgpt-rate-card-for-plus-pro-and-business) and [API rates](https://developers.openai.com/api/docs/pricing).',
            '', 'Reproduce with `python3 -IB bench.py` from this folder. [Full fixture results](./results.json) include hashes, outcome by mutation, token splits and safety checks.']
    (HERE/'results.json').write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
    (HERE/'summary.md').write_text('\n'.join(lines)+'\n')
    print(runid,n,neg,len(guards),route.BUILD,route.POLICY)
