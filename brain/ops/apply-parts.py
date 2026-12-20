"""Replay fixed-order private GitHub shards after verifying age and per-part manifests.
Only the isolated intake user opens each private SQLite source. Resumes by digest.
"""
import hashlib,json,os,re,shutil,subprocess,sys,tempfile,time,pwd,fcntl
from pathlib import Path
ROOT=Path('/var/lib/fhb-brain/archive')
APP=Path('/opt/fhb-brain')
T=Path('/var/lib/fhb-install/parts')
os.umask(0o077)
def check(ok):
    if not ok: raise ValueError('unverified evidence shard')
def digest(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def safe_user():
    u=pwd.getpwnam('fhbingest')
    return dict(user=u.pw_uid,group=u.pw_gid,extra_groups=[],cwd='/',env={'PATH':'/usr/bin:/bin'})
def main():
    check(os.geteuid()==0 and T.is_dir() and T.resolve()==T and not T.stat().st_mode & 0o077)
    target=ROOT/'raw/evidence.sqlite'
    check(target.is_file() and not (ROOT/'ship-cursor.json').exists())
    order=json.load(sys.stdin)
    with (T/'apply.lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        new=[]
        for key,item in sorted(order.items()):
            check(re.fullmatch('(audio|file)-gap-[0-9]{3}[.]sqlite[.]age',key))
            path=T/key
            ok=T/(key+'.ok')
            if ok.exists():
                check(json.loads(ok.read_text())['manifest']==item)
                continue
            if not path.exists():
                print('Waiting for next verified shard',key,flush=True)
                break
            check(path.is_file() and not path.is_symlink() and path.stat().st_size==item['bytes'])
            check(shutil.disk_usage(T).free>2500*1024**2)
            check(digest(path)==item['sha256'])
            with tempfile.TemporaryDirectory(dir='/var/tmp') as tmp:
                who=safe_user()
                tmp=Path(tmp)
                tmp.chmod(0o700)
                source=tmp/'evidence.sqlite'
                with source.open('xb') as out:
                    subprocess.run(['/usr/local/bin/age','-d','-i','/srv/fhb/keys/host-recovery',path],check=True,stdout=out)
                os.chown(source,who['user'],who['group'])
                os.chown(tmp,who['user'],who['group'])
                kind='recording' if key.startswith('audio') else 'file'
                cmd=[APP/'venv/bin/python','-B','-s',APP/'merge_delta.py','--source',source,'--target',target,
                     '--kind',kind,'--sha256',item['source_sha256']]
                result=json.loads(subprocess.check_output(cmd,**who))
                check(result['verified']==result['rows']==item['records'])
                check(result['added']+result['existing']==result['rows'])
            with (T/'receipt.tmp').open('w') as log:
                json.dump(dict(manifest=item,verified=result),log)
                log.flush()
                os.fsync(log.fileno())
            (T/'receipt.tmp').replace(ok)
            path.unlink()
            new.append(result)
            print(key, result['verified'], 'verified',flush=True)
        print('Verified parts',len(list(T.glob('*.ok'))),'of',len(order),flush=True)
if __name__=='__main__':main()
