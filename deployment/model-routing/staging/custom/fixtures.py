"""Fixed synthetic inputs only. The native node supplies no parameters."""
import sys, json, datetime
sys.path.insert(0,'/opt/fhb-model-route/2026.12.20.1')
import route
assert route.BUILD=='20da6fbe3a2e2b4c44b6d31f75ec28331d62cf49342e15c33413395a9fcd6859'
assert route.POLICY=='9e6d5707d05899caeae005e8f978d2c6b866233d4da5929afe24cefbe0cc740b'
models=[v['model'] for v in route.LANES.values()]
cases=[]
def verify(task,want,reason,**kw):
    options={'surface':'n8n','available':models,'guaranteed':True,'remaining':100,'reserve':1}
    options.update(kw)
    verdict=route.decision(task,'routine','synthetic',600,**options)
    assert verdict['selection']==want and verdict['reason']==reason
    assert not any(verdict[k] for k in route.SAFE)
    cases.append({k:verdict.get(k) for k in ('task','selection','lane','route_reason','reason','eligible')})
ok='shadow_only_no_provider'
verify('extraction',models[0],ok)
verify('draft_field',models[0],ok)
verify('underwriting',models[1],ok)
verify('complex_title',models[2],ok)
verify('code',models[2],ok,prior=dict(lane='work',attempts=1,status='validation_failure'))
verify('classification',None,'budget_exhausted',remaining=0)
verify('extraction',None,'ambiguous_or_terminal_no_replay',prior=dict(lane='read',attempts=1,status='timeout'))
verify('classification',None,'no_proven_included_only_capacity',guaranteed=False)
verify('monitor','local-rules','fixed_counter_checks_sufficient')
print(json.dumps(dict(status='passed',policy_sha=route.POLICY,code_sha=route.BUILD,version=route.P['version'],
   inference=False,fixture_capacity=True,cost_usd=0,cases=cases,at=route.stamp(),**route.SAFE)))
