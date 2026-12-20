"""Merge one approved private file or recording shard, with no network access.

Run under the ingest identity on a closed decrypted staging SQLite file. Verify
the transport manifest SHA-256 before decryption and use --sha256 for its
plaintext digest. One atomic transaction per shard. Never replace a different
binary or create an unbound file. The target must be a pre-existing archive.
"""
import argparse, hashlib, json, os, re, sqlite3, stat, sys, uuid
from contextlib import closing
from pathlib import Path

import raw


def expect(ok, what):
    if not ok:
        raise ValueError(what)


def identity(value):
    return isinstance(value, str) and str(uuid.UUID(value)) == value and bool(uuid.UUID(value).int)


def private_path(path, source=False):
    path = Path(path)
    info = path.lstat()
    expect(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and
           not info.st_mode & 0o077 and info.st_nlink == 1, 'private regular database required')
    if source:
        expect(not any(Path(str(path)+ext).exists() for ext in ('-wal','-shm','-journal')),
               'source must be closed')
    return path.resolve(strict=True)


def digest(path):
    sha = hashlib.sha256()
    with path.open('rb') as stream:
        for b in iter(lambda: stream.read(512*1024),b''):
            sha.update(b)
    return sha.hexdigest()


def check_blob(db, alias, key, n):
    expect(alias in ('main','incoming'), 'database alias')
    row = db.execute('SELECT rowid,length(bytes) FROM '+alias+'.objects WHERE digest=?',(key,)).fetchone()
    expect(row and row[1] == n,'object missing or wrong size')
    if hasattr(db, 'blobopen'):
        h = hashlib.sha256()
        with db.blobopen('objects','bytes',row[0],readonly=True,name=alias) as stream:
            for b in iter(lambda: stream.read(256*1024), b''):
                h.update(b)
        actual = h.hexdigest()
    else:
        actual = raw.sha(db.execute('SELECT bytes FROM '+alias+'.objects WHERE rowid=?',(row[0],)).fetchone()[0])
    expect(key == actual,'object failed hash comparison')


def validate(db, record, kind):
    category, rid, lid, stamp, happened, data, check, key = record
    expect(category == kind and identity(rid) and
           ((not lid and kind == 'recording' and lid == '') or identity(lid)),'identity mismatch')
    expect(raw.timestamp(stamp)==stamp and raw.timestamp(happened)==happened, 'time format mismatch')
    expect(isinstance(data, bytes) and len(data) <= 512*1024 and
           re.fullmatch('[0-9a-f]{64}',key) and
           raw.sha(data+b'\n'+key.encode())==check, 'invalid receipt')
    item = json.loads(data)
    expect(item.get('id') == rid and (raw.principal(item) or lid) == lid and
           all((item[k] or '')==lid for k in ('lead_id','leadId') if k in item) and
           raw.stable(raw.scrub(item)) == data,'invalid or unsafe metadata')
    size = item.get('size_bytes')
    expect(type(size) is int and 0 < size <= 48*1024*1024,'unsupported object size')
    if kind == 'recording':
        expect(item.get('sha256')==key and 'leadId' in item and
               raw.timestamp(item['startedAt'])==happened, 'recording receipt')
        match = db.execute("SELECT content FROM main.seen WHERE kind='call' AND rid=? AND lead=? ORDER BY captured DESC,rowid DESC LIMIT 1",(rid,lid)).fetchone()
        expect(match, 'source call missing')
        parent = json.loads(match[0])
        expect(parent.get('id')==rid and (raw.principal(parent) or '')==lid and
               raw.timestamp(parent['startedAt']) == happened,'source call mismatch')
    else:
        expect(db.execute("SELECT 1 FROM main.seen WHERE kind='lead' AND rid=? AND lead=? LIMIT 1",(lid,lid)).fetchone(),
               'source lead missing')
        if item.get('created_at'):
            expect(raw.timestamp(item['created_at'])==happened, 'source creation date mismatch')
    expect(not db.execute("SELECT 1 FROM main.seen WHERE kind=? AND rid=? AND lead<>? LIMIT 1",(kind,rid,lid)).fetchone(),
           'conflicting lead binding')
    return size


def merge(source, target, kind, sha256=None):
    expect(kind in ('file','recording'),'unsupported kind')
    source, target = private_path(source,True), private_path(target)
    expect(source != target,'same source and target')
    if sha256:
        expect(digest(source) == sha256, 'staged database digest mismatch')
    counts = dict(kind=kind,rows=0,added=0,existing=0,added_bytes=0,verified=0,unbound=0)
    with closing(sqlite3.connect(target.as_uri()+'?mode=rw', uri=True, timeout=40, isolation_level=None)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA cache_size=-2048')
        db.execute('PRAGMA temp_store=FILE')
        db.execute('PRAGMA synchronous=FULL')
        db.execute('ATTACH DATABASE ? AS incoming',(source.as_uri()+'?mode=ro&immutable=1',))
        db.execute('PRAGMA incoming.cache_size=-1024')
        expect(db.execute('PRAGMA incoming.quick_check').fetchall()==[('ok',)],'staged database integrity')
        expect(db.execute("SELECT count(*) FROM incoming.sqlite_schema WHERE type='table' AND name IN ('seen','objects')").fetchone()==(2,),'staged schema')
        expect(0 < db.execute('SELECT count(*) FROM incoming.seen').fetchone()[0] <= 5000,'invalid shard row count')
        expect(not db.execute('SELECT 1 FROM incoming.seen GROUP BY rid HAVING count(*)<>1 LIMIT 1').fetchone(), 'duplicate source ids')
        db.execute('BEGIN IMMEDIATE')
        checked = {}
        try:
            for record in db.execute('SELECT kind,rid,lead,captured,happened,content,digest,object_id FROM incoming.seen ORDER BY rowid'):
                n = validate(db, record, kind)
                _,rid,lid,stamp,_,_,_,key = record
                counts['rows'] += 1
                counts['unbound'] += int(lid=='')
                if key not in checked:
                    check_blob(db,'incoming',key,n)
                    checked[key] = n
                expect(checked[key] == n, 'same object with two lengths')
                old = db.execute('SELECT object_id,captured FROM main.seen WHERE kind=? AND rid=? AND lead=? ORDER BY captured DESC,rowid DESC LIMIT 1',(kind,rid,lid)).fetchone()
                expect(not db.execute("SELECT 1 FROM main.seen WHERE kind=? AND rid=? AND lead=? AND object_id<>'' AND object_id<>? LIMIT 1",(kind,rid,lid,key)).fetchone(),
                       'different protected object')
                if old and old[0] == key:
                    counts['existing'] += 1
                    continue
                expect(not old or old[1] <= stamp, 'newer metadata present')
                put=db.execute('INSERT OR IGNORE INTO main.objects(digest,bytes) SELECT digest,bytes FROM incoming.objects WHERE digest=?',(key,))
                counts['added_bytes'] += n*put.rowcount
                db.execute('INSERT INTO main.seen(kind,rid,lead,captured,happened,content,digest,object_id) VALUES(?,?,?,?,?,?,?,?)',record)
                counts['added'] += 1
            expect(len(checked)==db.execute('SELECT count(*) FROM incoming.objects').fetchone()[0], 'unreferenced staged object')
            for key,n in checked.items():
                check_blob(db,'main',key,n)
            db.commit()
        except BaseException:
            db.rollback()
            raise
        for rid,lid,key in db.execute('SELECT rid,lead,object_id FROM incoming.seen'):
            saved = db.execute('SELECT object_id FROM main.seen WHERE kind=? AND rid=? AND lead=? ORDER BY captured DESC,rowid DESC LIMIT 1',(kind,rid,lid)).fetchone()
            expect(saved == (key,),'saved archive readback')
            counts['verified'] += 1
        expect(counts['verified']==counts['rows']==counts['existing']+counts['added'],'readback count')
    return counts


if __name__ == '__main__':
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', required=True)
    p.add_argument('--target', required=True)
    p.add_argument('--kind', choices=['file','recording'], required=True)
    p.add_argument('--sha256', help='expected unencrypted staging file digest')
    args = p.parse_args()
    try:
        print(json.dumps(merge(**vars(args)), sort_keys=True))
    except (ValueError, KeyError, IOError, sqlite3.Error, TypeError) as e:
        safe = str(e) if type(e) is ValueError and re.fullmatch('[a-z ]{1,60}',str(e)) else type(e).__name__
        print('Shard not certified: '+safe, file=sys.stderr)
        raise SystemExit(1)
