"""Root scheduler for encrypted, bounded layers. Secrets never enter the evidence worker or its output."""
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import shutil
import subprocess
import sys
import tempfile

from checkpoint import validate, checksum
from live_refresh import require, ROOT

BASE=Path('/var/backups/fhb-brain/layers')
APP=Path('/opt/fhb-brain')
AGE='/usr/local/bin/age'
OWNER='/etc/fhb/ppc-nightly-recovery.pub'
COMPANY=APP/'ops/recovery-recipient.txt'
REPO='timmymudryak/fhb-operations'
ENV={'PATH':'/usr/local/bin:/usr/bin:/bin','LANG':'C','HOME':'/nonexistent'}
GIB=1<<30


def user(name):
    p=pwd.getpwnam(name)
    return dict(user=p.pw_uid,group=p.pw_gid,extra_groups=[])


def commit(path,obj,share=False):
    fd,tmp=tempfile.mkstemp(prefix='.seal-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write((json.dumps(obj,sort_keys=True)+'\n').encode())
            if share:
                os.fchown(f.fileno(),0,pwd.getpwnam('fhbingest').pw_gid)
                os.fchmod(f.fileno(),0o640)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,path)
        folder=os.open(path.parent,os.O_RDONLY)
        try:os.fsync(folder)
        finally:os.close(folder)
    finally:
        Path(tmp).unlink(missing_ok=True)


def gh(*args,stdout=subprocess.PIPE):
    credentials=Path(os.environ['CREDENTIALS_DIRECTORY'])
    values=[]
    for line in (credentials/'github').read_text().splitlines():
        if line.startswith('GH_TOKEN='):
            values.append(line.split('=',1)[1].strip().strip('\\\"').strip("'"))
    require(len(values)==1 and re.fullmatch('[a-zA-Z0-9_.-]{10,4000}',values[0]))
    proc=subprocess.run(['gh',*args],check=True,**user('fhb'),cwd='/',
        env={**ENV,'GH_TOKEN':values[0],'GH_PROMPT_DISABLED':'1','GH_NO_UPDATE_NOTIFIER':'1'},
        stdout=stdout,stderr=subprocess.DEVNULL,timeout=600)
    return proc.stdout


def pipeline(steps,src=None,dst=subprocess.PIPE):
    commands=[]
    try:
        for cmd,identity in steps:
            stdin=src if not commands else commands[-1].stdout
            output=dst if len(commands)+1==len(steps) else subprocess.PIPE
            process=subprocess.Popen(cmd,cwd='/',stdin=stdin,stdout=output,
                                     stderr=subprocess.DEVNULL,env=ENV,**identity)
            if commands:stdin.close()
            commands.append(process)
        output,_=commands[-1].communicate(timeout=600)
        for p in commands:require(p.wait(timeout=15)==0)
        return output
    finally:
        for p in commands:
            if p.poll() is None:
                p.kill();p.wait()


def process(parent,work):
    # Fresh credential checks, pinned destinations, no desktop credentials.
    cred=Path(os.environ['CREDENTIALS_DIRECTORY'])
    result=json.loads(gh('repo','view',REPO,'--json','nameWithOwner,visibility'))
    require(result=={'nameWithOwner':REPO,'visibility':'PRIVATE'})
    for path in (Path(OWNER),COMPANY):
        require(path==path.resolve() and path.stat().st_uid==0 and not path.stat().st_mode&0o022)
        require(re.fullmatch('age1[0-9a-z]{58}',path.read_text().strip()))
    require(COMPANY.read_text().strip()!=Path(OWNER).read_text().strip())
    require(shutil.disk_usage(work).free>=4*GIB)
    key=user('fhbingest')
    tag='brain-layer-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(4)
    launcher=[APP/'venv/bin/python','-s','-B',APP/'checkpoint.py']
    encrypted=work/'evidence.sqlite.gz.age'
    with encrypted.open('xb') as f:
        pipeline([(launcher+['pack',json.dumps(parent)],key),
                   (['gzip','-1','-c'],{}),([AGE,'-R',COMPANY,'-R',OWNER],{})],dst=f)
    require(0<encrypted.stat().st_size<=800<<20)
    digest=checksum(encrypted)
    os.chown(work,0,user('fhb')['group']);work.chmod(0o750)
    os.chown(encrypted,0,user('fhb')['group']);encrypted.chmod(0o440)
    gh('release','create',tag,encrypted,'--repo',REPO,'--prerelease','--latest=false',
       '--title','Private knowledge recovery layer','--notes','Encrypted private recovery. Keep the full chain.')
    downloaded=work/'verify.age'
    with downloaded.open('xb') as fp:
        gh('release','download',tag,'--repo',REPO,'--pattern',encrypted.name,'-O','-',stdout=fp)
    require(checksum(downloaded)==digest)
    verified=json.loads(pipeline([([AGE,'-d','-i',cred/'host',downloaded],{}),
        (['gzip','-d','-c'],{}),(launcher+['check',json.dumps(parent)],key)]))
    nxt=validate(dict(tag=tag,sha256=digest,seen=verified['seen'],objects=verified['objects']))
    require(nxt['seen']>=parent['seen'] and nxt['objects']>=parent['objects'])
    proof={'parent':parent,'head':nxt,'verified':verified,'encrypted_bytes':encrypted.stat().st_size,
           'completed':datetime.now(timezone.utc).isoformat()}
    commit(BASE/(tag+'.json'),proof)
    commit(BASE/'current.json',nxt)
    commit(ROOT/'ship-cursor.json',{'objects':nxt['objects']},share=True)
    print(json.dumps(proof))


def main():
    os.umask(0o077)
    require(os.geteuid()==0 and BASE.is_dir() and BASE.resolve()==BASE and BASE.stat().st_uid==0 and not BASE.stat().st_mode&0o077)
    require(ROOT.resolve()==ROOT and ROOT.stat().st_uid==0 and not ROOT.stat().st_mode&0o022)
    with (BASE/'guard.lock').open('a') as fp:
        fcntl.flock(fp,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if sys.argv[1:]==['enroll']:
            manifest=BASE/'foundation.json'
            require(manifest.resolve()==manifest and manifest.is_file() and manifest.stat().st_uid==0
                    and not manifest.stat().st_mode&0o077 and 0<manifest.stat().st_size<=16*1024**2)
            require(json.loads(manifest.read_bytes()))
            command=[APP/'venv/bin/python','-B','-s',APP/'checkpoint.py','totals']
            totals=json.loads(subprocess.check_output(command,env=ENV,cwd='/',**user('fhbingest')))
            base=validate(dict(tag='brain-recovered-20261220',sha256=checksum(manifest),**totals))
            if (BASE/'current.json').exists():
                existing=validate(json.loads((BASE/'current.json').read_bytes()))
                if existing!=base:
                    require(existing['tag']=='brain-evidence-20261220-041600' and not list(BASE.glob('brain-layer-*.json')))
                    commit(BASE/'origin.json',existing)
            commit(BASE/'current.json',base)
            commit(ROOT/'ship-cursor.json',{'objects':base['objects']},share=True)
            print(json.dumps(base))
            return
        parent=validate(json.loads((BASE/'current.json').read_bytes()))
        commit(ROOT/'ship-cursor.json',{'objects':parent['objects']},share=True)
        if sys.argv[1:]==['prime']:
            print('Layer parent activated. Backup verification still required.')
            return
        require(not sys.argv[1:])
        with tempfile.TemporaryDirectory(dir='/var/tmp') as d:
            process(parent,Path(d))

if __name__=='__main__':
    try:main()
    except Exception as error:
        t=error.__traceback__
        while t.tb_next and t.tb_next.tb_frame.f_code.co_filename==__file__: t=t.tb_next
        print('Private recovery stopped. Stage',t.tb_lineno,type(error).__name__,file=sys.stderr)
        sys.exit(1)
