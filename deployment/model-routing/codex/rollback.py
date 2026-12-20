"""Check opt-in CLI profiles. Only --apply removes unchanged files from this install."""
import datetime as dt, hashlib, json, os, stat, sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
HOME=Path.home()/'.codex'
EXPECTED={
'fhb-read.config.toml':'9a114ac95212c9390e49871ce6ed7eef0a5aa0d74ebc912b8b1c78dcddce6edb',
'fhb-work.config.toml':'74dff9cb679d0fe695874f573dd7d2bc1dbd800c31aa7124f2535fbd593acc93',
'fhb-complex.config.toml':'6dc5170508a36f61b81115714a6283104175a2275c236d79bc86deae7d636b27'}
def safe(base):
    s=base.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid!=os.getuid() or s.st_mode & 0o022:
        raise RuntimeError('Unexpected application directory ownership or mode')
def read(base,n):
    safe(base)
    if n not in EXPECTED: raise RuntimeError('Name not permitted')
    fd=os.open(base/n, os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as stream:
        s=os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or stat.S_IMODE(s.st_mode)!=0o600 or s.st_nlink!=1:
            raise RuntimeError('Ownership, mode or file type changed: '+n)
        data=stream.read(1024)
        digest=hashlib.sha256(data).hexdigest()
        if digest!=EXPECTED[n] or len(data)!=s.st_size:
            raise RuntimeError('Content changed: '+n)
        s2=(base/n).lstat()
        if (s.st_dev,s.st_ino,s.st_mtime_ns)!=(s2.st_dev,s2.st_ino,s2.st_mtime_ns):
            raise RuntimeError('File changed during inspection')
        return dict(sha256=digest,device=s.st_dev,inode=s.st_ino,mtime_ns=s.st_mtime_ns,owner_uid=s.st_uid,mode='0600',size=s.st_size),data
def undo(base,installed,apply):
    if not set(installed).issubset(EXPECTED): raise RuntimeError('Unexpected receipt names')
    found=[]
    for n,item in installed.items():
        try: meta,data=read(base,n)
        except FileNotFoundError:continue
        if meta!=item:raise RuntimeError('File no longer belongs to saved installation: '+n)
        found.append(n)
    if apply:
        for n in found:
            if read(base,n)[0]!=installed[n]:raise RuntimeError('Concurrent change')
            (base/n).unlink()
    return found
if __name__=='__main__':
    if sys.argv[1:] not in ([],['--apply']):raise SystemExit('Use --apply only to remove these unchanged profiles')
    receipt=json.loads((HERE/'installation.json').read_text())
    if set(receipt['installed'])!=set(EXPECTED):raise RuntimeError('Incomplete installation evidence')
    apply=bool(sys.argv[1:])
    print(json.dumps(dict(at=dt.datetime.now(dt.timezone.utc).isoformat(),action='removed' if apply else 'preview only',
        profiles=undo(HOME,receipt['installed'],apply)),indent=2))
