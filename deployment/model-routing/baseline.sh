set -eu
date -u +"%FT%TZ"
cd /opt/fhb-brain
venv/bin/python -B -s - <<'PY'
import json,learning_schedule as l,hashlib,subprocess,pathlib
with l.database() as db:
 active,v=l.inspect(db)
 print(json.dumps(dict(draft=v,active=active,healthy=l.ready(),credentials_count=db.execute('select count(*) from credentials_entity').fetchone()[0]),sort_keys=True))
 for rid,ver in sorted(active.items()):
  nodes,edges=db.execute("select nodes,connections from workflow_history where workflowId=? and versionId=?",(rid,ver)).fetchone()
  print(rid,ver,hashlib.sha256((nodes+edges).encode()).hexdigest(),[n['type'] for n in json.loads(nodes)])
for name in ['fhb-brain-evidence.service','fhb-brain-evidence.timer','fhb-brain-refresh.service','fhb-n8n.service','fhb-ppc-nightly.service','fhb-ppc-nightly.timer','fhb-ppc-calibration.service']:
 print(name,hashlib.sha256(subprocess.check_output(['systemctl','cat',name])).hexdigest())
p=json.load(open('/etc/credstore/ppc-openai-enrollment'))
print('ppc seat', {k:p[k] for k in ('enabled','model','monthly_limit_cents','daily_limit_cents','allow_private_transcript_text','provider')})
PY
sha256sum refresh.py live_refresh.py n8n-refresh.json /srv/fhb/ppc/{ppc_openai_review.py,ppc-release.json,ppc_nightly.py} '/srv/fhb/repo/vault/FHB Operations/Playbooks/Data corrections and source changes.md' '/srv/fhb/repo/vault/FHB Operations/Reference/Raw files.md'
sudo -u fhb git -C /srv/fhb/repo rev-parse HEAD
venv/bin/python -IsB learning_schedule.py verify
