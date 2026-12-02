"""Pick up explicit owner requests from the private GitHub workflow."""
from datetime import datetime, timedelta, timezone
import re
import subprocess
import sys
from pathlib import Path
import json
from uuid import UUID

REPO="timmymudryak/fhb-operations"
def next_requests(previous,now):
    after=(now-timedelta(days=2)).strftime('%Y-%m-%d')
    route=f'repos/{REPO}/actions/workflows/operations-request.yml/runs?event=workflow_dispatch&branch=main&status=success&per_page=100&created=%3E%3D'+after
    response=json.loads(subprocess.check_output(['gh','api',route],text=True))
    if response['total_count']>100:raise RuntimeError('Too many pending GitHub requests for a two-day window')
    found=[]
    for r in reversed(response['workflow_runs']):
        action=re.fullmatch(r'FHB check / (signed|backup|both)',r.get('display_title',''))
        if (not action or r.get('event')!='workflow_dispatch' or r.get('head_branch')!='main' or
                r.get('path')!='.github/workflows/operations-request.yml' or r.get('actor',{}).get('login')!='timmymudryak'
                or r.get('repository',{}).get('full_name')!=REPO or r.get('conclusion')!='success'):continue
        key=str(r['id'])
        if not previous.get(key,{}).get('complete'):found.append((key,action[1]))
    return found
def serve(folder):
    from operations_dm import read,save
    from job import run_job
    path=folder/'github-requests.json';ledger=read(path,{})
    for key,mode in next_requests(ledger,datetime.now(timezone.utc)):
        record=ledger.setdefault(key,{'mode':mode})
        actions=('signed','backup') if mode=='both' else (mode,)
        for action in actions:
            if action in record:continue
            result=run_job(action,force=(action=='signed'))
            if action=='signed' and result.get('status')!='Checked':raise RuntimeError('Fresh signed-deal read not verified')
            record[action]=result;save(path,ledger)
        record.update(complete=True,finished=datetime.now(timezone.utc).isoformat());save(path,ledger)
    return ledger
