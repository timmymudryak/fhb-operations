"""Check append-only PostgreSQL history after the hourly evidence layer. Never replace a live DB."""
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from checkpoint_ship import APP,BASE,REPO,ENV,checksum,commit,gh,require,user,validate

CONTROL=APP/'ops/archive-db.sh'
RECEIPT=BASE/'postgres.json'
POSTGRES=Path('/usr/pgsql-16/bin/psql')
PATTERN=re.compile(r'^verified receipt count ([1-9][0-9]*)$',re.M)
def command(argv,**kwargs):
    return subprocess.check_output(argv,env={**ENV,'PATH':ENV['PATH']+':/usr/sbin:/sbin'},cwd='/',
        text=True,timeout=300,stderr=subprocess.DEVNULL,**kwargs)

def count():
    identity=user('fhbpg')
    identity['extra_groups']=['fhbbrdb']
    return int(command([POSTGRES,'-XqAt','-h','/run/fhb-brain-db','-p','5432','-U','fhbpg','-v',
        'ON_ERROR_STOP=1','-d','fhb_brain','-c','SELECT count(*) FROM fhb_brain.receipts'],**identity).strip())

def due(prior,num,now):
    require(num>0)
    if not prior:return True
    require(0<prior['verified']<=num)
    elapsed=now-datetime.fromisoformat(prior['completed'])
    require(elapsed>=timedelta(0))
    return prior['verified']!=num or elapsed>=timedelta(days=1)

def transfer(head,start,work):
    repo=json.loads(gh('repo','view',REPO,'--json','nameWithOwner,visibility'))
    require(repo=={'nameWithOwner':REPO,'visibility':'PRIVATE'})
    require(head['tag'].startswith('brain-layer-') and (BASE/(head['tag']+'.json')).is_file())
    require(json.loads((BASE/(head['tag']+'.json')).read_bytes())['head']==head)
    require(shutil.disk_usage(BASE).free>=2*1024**3 and shutil.disk_usage(work).free>=2*1024**3)
    result=command(['/bin/bash',CONTROL,'backup'])
    n,=PATTERN.findall(result)
    require(int(n)==start)
    digest,name=result.strip().splitlines()[-1].split()
    source=Path(name)
    require(source.resolve()==source and source.parent==BASE.parent and source.stat().st_uid==0 and
        re.fullmatch(r'brain-[0-9]{8}T[0-9]{6}Z-[0-9]+\.age',source.name) and checksum(source)==digest)
    require(0<source.stat().st_size<=128*1024**2)
    asset=work/('knowledge-'+digest+'.age')
    shutil.copyfile(source,asset)
    group=user('fhb')['group']
    os.chown(work,0,group);work.chmod(0o750)
    os.chown(asset,0,group);asset.chmod(0o440)
    gh('release','upload',head['tag'],asset,'--repo',REPO)
    retrieved=work/'recovered.age'
    with retrieved.open('xb') as out:
        gh('release','download',head['tag'],'--repo',REPO,'--pattern',asset.name,'-O','-',stdout=out)
    require(checksum(retrieved)==digest)
    reply=command(['/bin/bash',CONTROL,'drill',retrieved,digest])
    recovered,=PATTERN.findall(reply)
    require(start==int(recovered))
    receipt={'verified':start,'completed':datetime.now(timezone.utc).isoformat(),
             'sha256':digest,'tag':head['tag'],'asset':asset.name}
    commit(BASE/('postgres-'+digest+'.json'),receipt)
    commit(RECEIPT,receipt)
    print(json.dumps(receipt))

def main():
    os.umask(0o077)
    require(os.geteuid()==0 and BASE.resolve()==BASE and BASE.stat().st_uid==0 and not BASE.stat().st_mode&0o077)
    require(CONTROL.resolve()==CONTROL and CONTROL.stat().st_uid==0 and not CONTROL.stat().st_mode&0o022)
    with (BASE/'pg.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        current=count()
        prior=json.loads(RECEIPT.read_bytes()) if RECEIPT.exists() else None
        if not due(prior,current,datetime.now(timezone.utc)):
            print('Readback current. No new PostgreSQL receipts.')
            return
        head=validate(json.loads((BASE/'current.json').read_bytes()))
        with tempfile.TemporaryDirectory(dir='/var/tmp') as d:
            transfer(head,current,Path(d))

if __name__=='__main__':
    try:main()
    except Exception as error:
        t=error.__traceback__
        while t.tb_next and t.tb_next.tb_frame.f_code.co_filename==__file__:t=t.tb_next
        print('Private PostgreSQL copy failed. Stage',t.tb_lineno,type(error).__name__,file=sys.stderr)
        sys.exit(1)
