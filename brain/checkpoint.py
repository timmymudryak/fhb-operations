"""Append-only object layers over an immutable seed. Full identity catalog and queue snapshots per layer."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
if __package__:
    from . import raw, live_refresh
else:
    import raw, live_refresh

SEED='brain-evidence-20261220-041600'
DIGEST='ed9a307ef5b3f1873ca11e405b57afba5f523db70c3560a82c685ee93f34d91e'
INBOX=Path('/srv/fhb/brain-inbox')
SIDECAR=re.compile(r'(?:state/(?:audio|collector)\.sqlite|state/live-evidence\.json|cases/[0-9a-f-]{36}\.json|inbox/(?:events/[a-z0-9._-]+\.json|approved/[a-z0-9._-]+\.sha256))')
HEX=re.compile('[0-9a-f]{64}')
BASE=re.compile(r'(?:brain-evidence-20261220-041600|brain-recovered-20261220|brain-layer-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8})')
check=live_refresh.require

def checksum(path):
    with open(path,'rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def readonly(path):
    check(path.is_file() and path.resolve()==path)
    db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
    db.execute('PRAGMA trusted_schema=OFF')
    return db

def limits(db):
    out={}
    for name in ('objects','seen'):
        count,end=db.execute('SELECT count(*), coalesce(max(rowid),0) FROM '+name).fetchone()
        check(count==end and count>0)
        out[name]=end
    return out

def validate(parent):
    check(set(parent)=={'tag','sha256','seen','objects'} and BASE.fullmatch(parent['tag']) and HEX.fullmatch(parent['sha256']))
    check(all(type(parent[k]) is int and parent[k]>0 for k in ('objects','seen')))
    if parent['tag']==SEED:check(parent['sha256']==DIGEST)
    return parent

def seed(root):
    with live_refresh.exclusive(root/'state'):
        p=root/'raw'/'evidence.sqlite'
        check(checksum(p)==json.loads((root/'manifest.json').read_bytes())['raw/evidence.sqlite'])
        with closing(readonly(p)) as r:
            return validate(dict(tag=SEED,sha256=DIGEST,**limits(r)))

def sidecars(root,inbox,work):
    for parent,lane in ((root/'state','state'),(root/'cases','cases'),(inbox/'events','inbox/events'),(inbox/'approved','inbox/approved')):
        check(parent.is_dir() and parent.resolve()==parent)
        for path in sorted(parent.iterdir()):
            name=lane+'/'+path.name
            if not SIDECAR.fullmatch(name):
                if lane=='state' or path.name.startswith('.'): continue
                raise ValueError('unexpected tracked item')
            check(path.resolve()==path and path.is_file() and path.stat().st_size<=32*1024**2)
            if path.suffix=='.sqlite':
                local=work/path.name
                with closing(readonly(path)) as source, closing(sqlite3.connect(local)) as dest:
                    source.backup(dest)
                    check(dest.execute('PRAGMA integrity_check').fetchall()==[('ok',)])
                yield name,local.read_bytes()
            else:
                yield name,path.read_bytes()

def pack(root,inbox,parent,out):
    validate(parent)
    check(not out.exists())
    with TemporaryDirectory(dir=out.parent) as temp,live_refresh.exclusive(root/'state'),closing(sqlite3.connect(out,uri=True)) as db:
        source=root/'raw'/'evidence.sqlite'
        check(source.is_file() and source.resolve()==source)
        with closing(readonly(source)) as evidence:
            bytes_due=evidence.execute('SELECT coalesce(sum(length(bytes)),0) FROM objects WHERE rowid>?',(parent['objects'],)).fetchone()[0]
            full=evidence.execute('SELECT coalesce(sum(length(content)),0) FROM seen WHERE rowid>?',(parent['seen'],)).fetchone()[0]
            check(bytes_due<=512*1024**2 and full<=165*1024**2)
            check(shutil.disk_usage(out.parent).free>=4*1024**3)
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('ATTACH DATABASE ? AS prior',(source.as_uri()+'?mode=ro',))
        db.executescript('''
            BEGIN;
            CREATE TABLE sidecars(name TEXT PRIMARY KEY,body BLOB,digest TEXT);
            CREATE TABLE receipt(body BLOB);
            CREATE TABLE parent_rows(ordinal INTEGER PRIMARY KEY,digest TEXT);
            CREATE TABLE marks AS SELECT * FROM prior.checks;
            CREATE TABLE inventory AS SELECT rowid AS ordinal,digest FROM prior.objects;
            CREATE TABLE additions(ordinal INTEGER PRIMARY KEY,digest TEXT,bytes BLOB);
        ''')
        db.execute('INSERT INTO parent_rows SELECT rowid,digest FROM prior.seen WHERE rowid<=?',(parent['seen'],))
        db.execute('CREATE TABLE records AS SELECT rowid AS ordinal,* FROM prior.seen WHERE rowid>?',(parent['seen'],))
        db.execute('INSERT INTO additions SELECT rowid,digest,bytes FROM prior.objects WHERE rowid>?',(parent['objects'],))
        for name,data in sidecars(root,inbox,Path(temp)):
            db.execute('INSERT INTO sidecars VALUES(?,?,?)',(name,data,raw.sha(data)))
        db.execute('INSERT INTO receipt VALUES(?)',(raw.stable({'schema':1,'parent':parent,'created':raw.iso()}),))
        db.commit()

def restore(path,parent,*,full=None,out=None):
    """Verify a recovered layer. Optional full parent copy and new isolated output for offline reconstruction."""
    validate(parent)
    check((full is None)==(out is None))
    with closing(readonly(path)) as db:
        check(db.execute('PRAGMA integrity_check').fetchall()==[('ok',)])
        receipt,=db.execute('SELECT body FROM receipt').fetchall()
        info=json.loads(receipt[0])
        check(info['schema']==1 and info['parent']==parent)
        raw.timestamp(info['created'])
        names=set()
        for name,data,sha in db.execute('SELECT * FROM sidecars'):
            check(SIDECAR.fullmatch(name) and name not in names and raw.sha(data)==sha)
            names.add(name)
            if name.endswith('.sqlite'):
                with TemporaryDirectory(dir=path.parent) as snapdir:
                    p=Path(snapdir)/'state.sqlite'
                    p.write_bytes(data)
                    with closing(readonly(p)) as snap:
                        check(snap.execute('PRAGMA integrity_check').fetchall()==[('ok',)])
        inventory={}
        for i,d in db.execute('SELECT * FROM inventory ORDER BY ordinal'):
            check(i==len(inventory)+1 and d not in inventory and HEX.fullmatch(d))
            inventory[d]=i
        check(len(inventory)>=parent['objects'])
        n=parent['objects']
        for i,d,b in db.execute('SELECT * FROM additions ORDER BY ordinal'):
            n+=1
            check(i==n==inventory[d] and raw.sha(b)==d)
        check(n==len(inventory))
        records=0
        for i,digest in db.execute('SELECT ordinal,digest FROM parent_rows ORDER BY ordinal'):
            records+=1
            check(i==records and HEX.fullmatch(digest))
        check(records==parent['seen'])
        for i,content,digest,key in db.execute('SELECT ordinal,content,digest,object_id FROM records ORDER BY ordinal'):
            records+=1
            check(i==records and (not key or key in inventory) and raw.sha(content+b'\n'+key.encode())==digest)
        check(records>=parent['seen'])
        if full is not None:
            check(full.is_file() and full.resolve()==full and not out.exists() and out.resolve()==out)
            out.mkdir(mode=0o700)
            with closing(raw.Archive(out/'raw')) as target:
                target.db.close()
                target.db=sqlite3.connect((out/'raw'/'evidence.sqlite').as_uri(),uri=True,isolation_level=None)
                t=target.db
                t.execute('PRAGMA trusted_schema=OFF')
                t.execute('ATTACH DATABASE ? AS incoming',(path.as_uri()+'?mode=ro&immutable=1',))
                t.execute('ATTACH DATABASE ? AS base',(full.as_uri()+'?mode=ro',))
                check(t.execute('SELECT count(*) FROM base.seen').fetchone()[0]==parent['seen'])
                check(t.execute('SELECT count(*) FROM base.objects').fetchone()[0]==parent['objects'])
                check(not t.execute('SELECT rowid,digest FROM base.objects EXCEPT SELECT ordinal,digest FROM incoming.inventory LIMIT 1').fetchone())
                check(not t.execute('SELECT rowid,digest FROM base.seen EXCEPT SELECT * FROM incoming.parent_rows LIMIT 1').fetchone())
                t.executescript('''
                  BEGIN; INSERT INTO main.objects(rowid,digest,bytes) SELECT rowid,digest,bytes FROM base.objects;
                  INSERT INTO main.objects(rowid,digest,bytes) SELECT * FROM incoming.additions;
                  INSERT INTO main.seen(rowid,kind,rid,lead,captured,happened,content,digest,object_id) SELECT rowid,* FROM base.seen;
                  INSERT INTO main.seen(rowid,kind,rid,lead,captured,happened,content,digest,object_id) SELECT * FROM incoming.records;
                  INSERT INTO main.checks SELECT * FROM incoming.marks; COMMIT;
                ''')
                check(limits(t)=={'seen':records,'objects':n})
                target.verify()
            for name,data,sha in db.execute('SELECT * FROM sidecars'):
                dest=out/name
                dest.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                with dest.open('xb') as f: f.write(data)
                check(checksum(dest)==sha)
        return {'seen':records,'objects':n,'new_rows':records-parent['seen'],'new_objects':n-parent['objects'],'sidecars':len(names)}

def main():
    os.umask(0o077)
    mode,*args=sys.argv[1:]
    if mode=='totals':
        check(not args)
        with live_refresh.exclusive(live_refresh.ROOT/'state'):
            with closing(readonly(live_refresh.ROOT/'raw'/'evidence.sqlite')) as db:
                check(db.execute('PRAGMA quick_check').fetchall()==[('ok',)])
                check(not db.execute('SELECT 1 FROM seen LEFT JOIN objects ON object_id=objects.digest WHERE length(object_id)>0 AND objects.digest IS NULL LIMIT 1').fetchone())
                print(json.dumps(limits(db)))
        return
    if mode=='seed':
        print(json.dumps(seed(live_refresh.ROOT)))
        return
    parent=validate(json.loads(args[0]))
    if mode=='rebuild':
        full,delta,out=map(Path,args[1:])
        print(json.dumps(restore(delta,parent,full=full,out=out)))
        return
    with TemporaryDirectory(dir='/var/tmp') as folder:
        file=Path(folder)/'layer.sqlite'
        if mode=='pack':
            pack(live_refresh.ROOT,INBOX,parent,file)
            restore(file,parent)
            with file.open('rb') as f:shutil.copyfileobj(f,sys.stdout.buffer)
        elif mode=='check':
            with file.open('xb') as f:shutil.copyfileobj(sys.stdin.buffer,f)
            print(json.dumps(restore(file,parent)))
        else:raise ValueError('unknown operation')

if __name__=='__main__':
    try:main()
    except Exception:
        print('Private layer operation failed',file=sys.stderr)
        raise SystemExit(1)
