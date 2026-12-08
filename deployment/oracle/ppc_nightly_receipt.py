"""Read back a scheduled Oracle run and its Opportunity changes, without contacting the CRM."""
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

FOLDER=Path('/srv/fhb/system/runtime-state/cloud-jobs/ppc-grading')


def inspect(folder,day,unseal,include_ids=False):
    if date.fromisoformat(day).isoformat()!=day:raise ValueError("Use YYYY-MM-DD")
    index=folder/'nightly-timer-receipts.json'
    runs=json.loads(index.read_bytes()).get(day,[]) if index.is_file() else []
    if not runs:return {'processing_day':day,'status':'no verified timer receipt yet','passes':[]}
    result=[]
    for entry in runs:
        name=entry['receipt']
        if not re.fullmatch(re.escape(day)+r'\.[0-9a-f]{32}\.json\.age',name):raise ValueError("Receipt name changed")
        p=folder/name
        if hashlib.sha256(p.read_bytes()).hexdigest()!=entry['sha256']:raise ValueError("Receipt fingerprint changed")
        data=json.loads(unseal(p))
        origin=data['origin']
        if (origin['invocation']!=entry['invocation'] or origin['unit']!='fhb-ppc-nightly.timer'
                or origin['pacific_day']!=day or not re.fullmatch('[a-f0-9]{32}',origin['invocation'])):
            raise ValueError("Nightly timer provenance changed")
        writes=[];failed=[]
        for row in data['decisions']:
            proof=row.get('native_write_readback')
            if row.get('proposed')!='Opportunity' or not proof:continue
            if row.get("material_write_failure") or not proof.get("verified"):
                failed.append({"readback_at":proof.get("readback_at"),**({"opportunity":proof.get("opportunity_id")} if include_ids else {})})
                continue
            before,after=proof['before'],proof['after']
            native=proof['requested_fields']
            if (set(native)!={'pipelineStageId'} or not proof['verified'] or after['pipelineStageId']!=native['pipelineStageId']
                    or before['pipelineStageId']==after['pipelineStageId'] or before['id']!=after['id']
                    or before['contactId']!=after['contactId'] or not proof['qualification']):
                raise ValueError("Opportunity native write readback did not verify")
            item={'from':row['stage'],'to':'Opportunity','readback_at':proof['readback_at'],
                  'qualification_day':proof['qualification']['processing_day']}
            if include_ids:item.update(opportunity=proof['opportunity_id'],lead=proof['leo_id'],from_id=before['pipelineStageId'],to_id=after['pipelineStageId'])
            writes.append(item)
        holds=sum(1 for row in data['decisions'] if row.get('proposed')=='Opportunity' and not row.get('native_write_readback') and row.get('stage')!='Opportunity')
        result.append({'origin':origin,'receipt':name,'sha256':entry['sha256'],'phase':data['phase'],
                       'counts':data['counts'],'verified_opportunity_updates':writes,'unverified_write_attempts':failed,'candidate_rows_without_write':holds})
    return {'processing_day':day,'status':'verified','passes':result}


if __name__=='__main__':
    if len(sys.argv) not in (2,3) or (len(sys.argv)==3 and sys.argv[2]!='--include-identifiers'):sys.exit('Provide the Pacific date and optionally --include-identifiers')
    read=lambda p:subprocess.check_output(['/usr/local/bin/age','-d','-i','/srv/fhb/keys/host-recovery',str(p)])
    print(json.dumps(inspect(FOLDER,sys.argv[1],read,len(sys.argv)==3),sort_keys=True))
