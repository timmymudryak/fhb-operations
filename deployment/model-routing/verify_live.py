"""Read-only correlation of the two completion observers to their native upstream sources."""
from pathlib import Path
from datetime import datetime, timezone
import subprocess, json, sqlite3, hashlib
from contextlib import closing
import os
import sys

release=Path('/opt/fhb-model-route/2026.12.20.1')
system=Path('/etc/systemd/system')
assert not (release/'OFF').exists()
hashfile=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
for line in (release/'SHA256SUMS').read_text().splitlines():
    digest,f=line.split()
    assert digest==hashfile(release/f) and (release/f).stat().st_uid==0
    if f.endswith(('.path','.service')):
        assert digest==hashfile(system/f)
p=json.loads((release/'policy.json').read_bytes())
def cmd(*args):
    return subprocess.check_output(args,text=True).strip()
def fields(unit,props):
    return dict(x.split('=',1) for x in cmd('systemctl','show',unit,'--property='+props).splitlines() if '=' in x)
now=datetime.now(timezone.utc)
proof=dict(at=now.isoformat(),code=hashfile(release/'route.py'),policy=hashfile(release/'policy.json'),version=p['version'])
up=fields('fhb-brain-evidence.service','Result,InvocationID,ExecMainExitTimestamp,ExecMainStartTimestamp')
proof['oracle_native']=up
wf=json.loads(cmd('/opt/fhb-brain/venv/bin/python','-IsB','/opt/fhb-brain/learning_schedule.py','verify'))
proof['n8n_native']=wf
def dt(s):return datetime.fromisoformat(s.replace('Z','+00:00'))
for name,cfg in p['receipt_inputs'].items():
    svc='fhb-model-route-'+name
    watch=fields(svc+'.path','ActiveState,SubState,UnitFileState,ActiveEnterTimestamp')
    execn=fields(svc+'.service','User,Result,ExecMainStatus,ExecMainExitTimestamp,PrivateNetwork,NoNewPrivileges,ReadOnlyPaths')
    assert watch['ActiveState']=='active' and watch['UnitFileState']=='enabled'
    assert execn['Result']=='success' and execn['ExecMainStatus']=='0' and execn['PrivateNetwork']=='yes' and execn['NoNewPrivileges']=='yes'
    with closing(sqlite3.connect('file:/var/lib/fhb-model-route/ledger.sqlite?mode=ro',uri=True)) as db:
        assert db.execute('pragma quick_check').fetchone()==('ok',)
        hist=[json.loads(x[0]) for x in db.execute('select data from observed where job=? order by rowid',(name,))]
    assert len(hist)==len(set(x['source_event'] for x in hist))
    record=hist[-1]
    assert record['code_sha']==proof['code'] and record['policy_sha']==proof['policy']
    assert all(x['provider_calls']==x['business_writes']==x['notifications']==x['billed_usd']==0 and x['model_returned'] is None for x in hist)
    src=(Path('/var/lib/fhb-brain/archive/state')/cfg['source']).read_bytes()
    matched=hashlib.sha256(src).hexdigest()==record['source_sha']
    assert matched and record['evidence_sha']==cfg['sha256']
    assert 0<=(now-dt(record['source_end'])).total_seconds()<=cfg['ttl']
    if name=='n8n':
        assert wf['id']=='FHBOCIBrain00001' and wf['version']=='3136282d-4663-4a78-aafb-8567d90dee11'
        assert str(wf['execution'])==record['source_event'] and wf['counts']==record['counts']
        assert abs((dt(wf['completed_utc'])-dt(record['source_end'])).total_seconds())<6
    else:
        assert up['Result']=='success' and json.loads(src)['started']==record['source_event']
        done=datetime.strptime(up['ExecMainExitTimestamp'][:-4],'%a %Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
        assert abs((done-dt(record['source_end'])).total_seconds())<6
    boot=datetime.strptime(watch['ActiveEnterTimestamp'][:-4],'%a %Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
    proof[name]=dict(watch=watch,service=execn,saved=record,source_matched=matched,
                     seen=len(hist),fresh_automatic=sum(dt(x['source_end'])>boot for x in hist))
    if '--complete' in sys.argv:assert proof[name]['fresh_automatic']>=1
print(json.dumps(proof,indent=2))
