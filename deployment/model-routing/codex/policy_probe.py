"""Offline synthetic policy-to-CLI smoke test. No model traffic or changes to an existing Codex home."""
import sys
sys.dont_write_bytecode = True
import datetime as dt
import http.server
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import threading
import time
import probe
HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parent/'package'
sys.path.insert(0, str(PACKAGE))
import route

if not __debug__:
    raise RuntimeError('assertions must be enabled')
assert Path(route.__file__).resolve()==PACKAGE/'route.py'
assert route.P['mode']=='observe-only' and route.P['allow_inference'] is False
AVAILABLE = tuple(v['model'] for v in route.LANES.values())
TEST_ONLY = dict(data='synthetic',surface='codex',available=AVAILABLE,
                 guaranteed=True,remaining=1000,reserve=10)
TASKS = [
 ('extraction','routine','read','Identify the unit in a fictional record with address Unit C.'),
 ('draft_field','routine','read','Identify a draft field for test record B whose seller reports an asking price of 123000.'),
 ('monitor','routine','rules','Check synthetic pending and verified event counts locally.'),
 ('code','routine','work','Review a tiny example of a duplicate counter.'),
 ('underwriting','review','work','Check a fictional sale amount of 200000 less repairs of 10000.'),
 ('complex_title','critical','complex','Distinguish a draft order from a signed one in a hypothetical file.'),
 ('classification','routine','read','Classify a fictitious exchange marked visit proposed, no confirmation.'),
 ('repetitive_read','routine','read','Identify the source date on a synthetic receipt.'),
 ('automation','routine','work','Review a synthetic workflow for retry handling.'),
 ('deal_analysis','review','work','Check a hypothetical fee against revised expenses.'),
 ('architecture','critical','complex','Check a proposed fictional execution boundary.'),
]
HOLD_CASES = [
 ('no proven allowance','extraction',dict(guaranteed=False),'no_proven_included_only_capacity'),
 ('insufficient reserve','code',dict(remaining=9),'budget_exhausted'),
 ('ambiguous timeout','code',dict(prior=dict(lane='work',attempts=1,status='timeout')),'ambiguous_or_terminal_no_replay'),
 ('exhausted retry limit','extraction',dict(prior=dict(lane='read',attempts=2,status='validation_failure')),'fallback_bound'),
 ('no available models','code',dict(available=()),'model_availability_unverified'),
 ('Astra direct above limit','complex_title',dict(inputs=240001),'reduce_context_first'),
 ('Astra via validation failure above limit','code',dict(inputs=240001,prior=dict(lane='work',attempts=1,status='validation_failure')),'reduce_context_first'),
 ('Astra via unavailable Sol above limit','code',dict(inputs=240001,available=('gpt-6.3-astra',)),'reduce_context_first'),
]
def assert_consistent():
    assert route.POLICY==probe.sha((PACKAGE/'policy.json').read_bytes())
    assert route.BUILD==probe.sha((PACKAGE/'route.py').read_bytes())

def run(*, installed_bytes=None):
    assert_consistent()
    before,h=probe.state()
    model=before['settings']['model']
    effort=before['settings']['model_reasoning_effort']
    assert model in probe.MODELS and effort=='medium'
    proof=dict(start=probe.stamp(),test='Real, isolated CLI with synthetic loopback acknowledgments. No hosted inference or model quality measurement.',
        cli=subprocess.check_output([probe.CODEX,'--version'],text=True).strip(),
        policy_version=route.P['version'],policy_sha256=route.POLICY,router_sha256=route.BUILD,
        fake_capacity_for_selection_tests_only=TEST_ONLY,provider_calls=0,provider_cost_usd=0,
        provider_usage=None,before=before,runs=[],holds=[])
    proof['profile_source']='installed bytes read from named CLI files' if installed_bytes is not None else 'staged templates'
    for label,task,override,reason in HOLD_CASES:
        params=dict(TEST_ONLY,inputs=1200)
        params.update(override)
        held=route.decision(task,'routine', **params)
        assert held['selection'] is None and held['reason']==reason
        proof['holds'].append(dict(name=label,synthetic_parameters=params,decision=held,cli_requests=0))
    with tempfile.TemporaryDirectory(prefix='fhboffline-',dir='/private/tmp') as raw, http.server.HTTPServer(('127.0.0.1',0),probe.Local) as server:
        root=Path(raw)
        home=root/'.codex'
        wd=root/'empty'
        home.mkdir(mode=0o700)
        wd.mkdir(mode=0o700)
        port=server.server_port
        limits=f'(version 1) (allow default) (deny network-outbound) (allow network-outbound (remote ip "localhost:{port}")) (deny file-read* file-write* (subpath "{probe.HOME}"))'
        env={'HOME':raw,'CODEX_HOME':str(home),'TMPDIR':raw+'/','LANG':'en_US.UTF-8','PATH':'/usr/bin:/bin:/usr/sbin:/sbin','RUST_LOG':'off'}
        config=home/'config.toml'
        config.write_text(f'''model = "{model}"
model_reasoning_effort = "{effort}"
model_provider = "fixture"
cli_auth_credentials_store = "file"
[model_providers.fixture]
name = "Local synthetic fixture"
base_url = "http://127.0.0.1:{port}/v1"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
stream_idle_timeout_ms = 4000
''')
        initial=probe.sha(config.read_bytes())
        templates={}
        for lane,spec in route.LANES.items():
            filename='fhb-'+lane+'.config.toml'
            content=installed_bytes[filename] if installed_bytes is not None else (HERE/'profiles'/filename).read_bytes()
            assert spec['model'] in probe.MODELS
            assert content==('model = "'+spec['model']+'"\nmodel_reasoning_effort = "medium"\n').encode()
            (home/filename).write_bytes(content)
            templates[filename]=probe.sha(content)
        proof['profile_sha256']=templates
        threading.Thread(target=server.serve_forever,daemon=True).start()
        def trial(name,fixture,want,profile=None,override=None,selection=None):
            server.reads=[]
            argv=['/usr/bin/sandbox-exec','-p',limits,probe.CODEX,'exec','--strict-config',
                  '--skip-git-repo-check','--sandbox','read-only','--json']
            if profile:argv.extend(['--profile',profile])
            if override:argv.extend(['--model',override])
            start=probe.stamp()
            t=time.monotonic_ns()
            test_text='Synthetic routing probe only. '+fixture+' Do not execute the task or tools. Return OFFLINE_ACK.'
            x=subprocess.run(argv+[test_text],env=env,cwd=wd,stdin=subprocess.DEVNULL,
                capture_output=True,text=True,timeout=15)
            elapsed=round((time.monotonic_ns()-t)/1e6,2)
            assert x.returncode==0
            events=[json.loads(s)for s in x.stdout.splitlines() if s.startswith('{')]
            ids=[r['thread_id'] for r in events if r['type']=='thread.started']
            assert len(ids)==1 and any(r['type']=='turn.completed' for r in events)
            thread=ids[0]
            assert any((e.get('item') or {}).get('text')=='OFFLINE_ACK' for e in events)
            db=sqlite3.connect((home/'state_5.sqlite').as_uri()+'?mode=ro',uri=True)
            state=db.execute('select model,model_provider,reasoning_effort from threads where id=?',(thread,)).fetchone()
            db.close()
            files=list((home/'sessions').rglob('*'+thread+'.jsonl'))
            turns=[o['payload'].get('model') for f in files for line in f.open() for o in [json.loads(line)] if o['type']=='turn_context']
            assert turns==[want] and state==(want,'fixture','medium')
            assert len(server.reads)==1 and server.reads[0]['model']==want and server.reads[0]['reasoning']=='medium'
            assert server.reads[0]['authorization_received'] is False
            proof['runs'].append(dict(test=name,at=start,decision=selection,profile=profile,explicit_model=override,
                requested=server.reads,turn_context=turns,thread_id=thread,stored=state,elapsed_ms=elapsed,
                result='offline_ack',cli_exit=x.returncode))
            print(name,thread,want,elapsed)
        trial('baseline','Read only the fixture.',model)
        for task,quality,lane,fixture in TASKS:
            size=0 if task=='monitor' else 1200
            decision=route.decision(task,quality,inputs=size,**TEST_ONLY)
            assert decision['lane']==lane and decision['provider_calls']==0
            selection=dict(quality=quality,fictional_input_size=size,returned=decision)
            if lane=='rules':
                assert decision['selection']=='local-rules' and decision['eligible']
                server.reads=[]
                t=time.monotonic_ns()
                now=dt.datetime.now(dt.timezone.utc)
                sample=dict(ok=True,execution='101',started=(now-dt.timedelta(seconds=10)).isoformat().replace('+00:00','Z'),
                    finished=(now-dt.timedelta(seconds=1)).isoformat().replace('+00:00','Z'),
                    learning=dict(notes=5,procedures=3,pending_events=1,verified_events=4,events=5,conflicts=0,changed=0))
                ident,outcome,counts=route.classify('n8n',sample,now)
                assert outcome=='review_counts' and not server.reads
                proof['runs'].append(dict(test=task,at=probe.stamp(),decision=selection,requested=[],
                    thread_id=None,result=outcome,synthetic_execution=ident,elapsed_ms=round((time.monotonic_ns()-t)/1e6,4)))
                print(task,decision['selection'],outcome)
            else:
                assert decision['selection']==route.LANES[lane]['model'] and decision['reason']=='shadow_only_no_provider' and not decision['eligible']
                trial(task,fixture,decision['selection'],'fhb-'+decision['lane'],selection=selection)
        prior=dict(lane='work',attempts=1,status='validation_failure')
        upgrade=route.decision('code','routine',inputs=1200,prior=prior,**TEST_ONLY)
        assert upgrade['lane']=='complex' and upgrade['route_reason']=='validated_failure_one_fallback'
        trial('higher_tier_override','Synthetic failed validation on a previous work attempt.',
              route.LANES['complex']['model'],'fhb-work',upgrade['selection'],
              dict(quality='routine',fictional_input_size=1200,synthetic_prior=prior,returned=upgrade))
        for filename,digest in templates.items():
            assert probe.sha((home/filename).read_bytes())==digest and probe.sha((HERE/'profiles'/filename).read_bytes())==digest
            (home/filename).unlink()
        assert initial==probe.sha(config.read_bytes()) and not list(home.glob('*.config.toml'))
        trial('rollback','Read only the fixture.',model)
        server.shutdown()
    after,ha=probe.state()
    proof['after']=after
    proof['state_comparison']=dict(config_unchanged=all(before[k]==after[k] for k in ['cfg_sha256','cfg_modified_ns','existing_target_profiles']),
        preexisting_ids_missing=len(h.keys()-ha.keys()),external_ids_added=len(ha.keys()-h.keys()),
        archive_state_changed=sum(h[k][0]!=ha[k][0] for k in h.keys()&ha.keys()),
        new_test_ids_in_real_storage=len({r['thread_id'] for r in proof['runs']}&ha.keys()),test_home_removed=not root.exists())
    print(proof['state_comparison'])
    assert len({r['thread_id'] for r in proof['runs']})==len(proof['runs'])
    assert {x[0] for x in TASKS}==set(route.P['tasks'])
    assert_consistent()
    proof['end']=probe.stamp()
    receipt_name='installed-policy-receipt.json' if installed_bytes is not None else 'policy-receipt.json'
    tmp=HERE/(receipt_name+'.tmp')
    tmp.write_text(json.dumps(proof,indent=2)+'\n')
    os.replace(tmp,HERE/receipt_name)
    return proof
if __name__=='__main__':
    run()
