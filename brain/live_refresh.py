"""Private bounded acquisition from Leo. No SQL writer, gateway credentials or model calls."""
from contextlib import closing, contextmanager
import fcntl
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys

if __package__:
    from . import collector, raw, refresh
else:
    import collector, raw, refresh

APP = Path('/opt/fhb-brain')
ROOT = Path('/var/lib/fhb-brain/archive')
COUNTS = refresh.COUNTERS | {'missing_audio','unbound_audio','complete_traversals',
    'matched','scheduled','baseline_pages','scanned','matched_audio','downloaded',
    'recordings','unavailable','recording_flags','skipped','recovered','gaps'}


def require(test):
    if not test:
        raise ValueError('evidence precondition failed')


def totals(result):
    return {k: v for k,v in result.items() if k in COUNTS and type(v) is int and v >= 0}


@contextmanager
def exclusive(state):
    path=state/'live-evidence.lock'
    with os.fdopen(os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600),'r+b') as handle:
        fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield


@contextmanager
def index_guard(state):
    # Never enter a write batch while the catalog holds a long read transaction.
    # A concurrent manual refresh must leave the last complete catalog in place.
    # Only the oneshot collector may wait, bounded by its systemd deadline.
    with os.fdopen(os.open(state/'refresh.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600),'r+b') as handle:
        fcntl.flock(handle,fcntl.LOCK_EX)
        yield


def reader():
    # Keep executable inputs in the reviewed, root-owned release.
    import leo_http
    path=Path(leo_http.__file__)
    require(path==APP/'leo_http.py' and path.resolve()==path and path.stat().st_uid==0 and not path.stat().st_mode&0o022)
    from urllib.request import build_opener,ProxyHandler
    return leo_http.direct_reader(Path(os.environ['CREDENTIALS_DIRECTORY'])/'leo-read',
        opener=build_opener(ProxyHandler({}),leo_http.SameOriginOnly()))


def run(root,read,audio,*,pages=36,calls=2,blobs=6):
    require(1<=pages<=50 and 1<=calls<=4 and 1<=blobs<=16)
    state=root/'state'
    for folder in (root/'raw',state):
        require(folder.resolve()==folder and folder.is_dir() and folder.stat().st_uid==os.geteuid()
                and not folder.stat().st_mode&0o077)
    evidence=root/'raw'/'evidence.sqlite'
    require(evidence.is_file() and not evidence.is_symlink() and evidence.stat().st_uid==os.geteuid())
    require(shutil.disk_usage(root).free>=4*1024**3)
    receipt={'started':raw.iso(),'ok':False}
    with index_guard(state),exclusive(state),closing(raw.Archive(root/'raw')) as a:
        require(a.db.execute("SELECT 1 FROM seen WHERE kind='lead' LIMIT 1").fetchone())
        # Stop before an outage can exhaust the free volume or GitHub asset capacity.
        if root==ROOT:
            cursor=root/'ship-cursor.json'
            require(cursor.resolve()==cursor and cursor.stat().st_uid==0 and not cursor.stat().st_mode&0o022)
            high=json.loads(cursor.read_bytes())['objects']
            require(type(high) is int and 0<high<=a.db.execute('SELECT max(rowid) FROM objects').fetchone()[0])
            waiting=a.db.execute('SELECT coalesce(sum(length(bytes)),0) FROM objects WHERE rowid>?',(high,)).fetchone()[0]
            require(waiting < 384*1024**2)
        # Independent lanes. A partial or failed traversal never marks full coverage.
        try:
            receipt['general']=totals(collector.collect(a,state,read,max_pages=pages))
            with closing(sqlite3.connect((state/'collector.sqlite').as_uri()+'?mode=ro',uri=True)) as db:
                db.execute('PRAGMA trusted_schema=OFF')
                for key,when in db.execute("SELECT k,v FROM pos WHERE k LIKE 'high.%'"):
                    if key[5:] in collector.FEEDS:
                        # Rows may be held individually. This marks traversal, never receipt of every file.
                        a.mark('Leo '+key[5:]+' feed traversed, exceptions possible',when)
                receipt['file_queue_due']=db.execute("SELECT count(*) FROM queue WHERE kind='file' AND due<=?",(raw.iso(),)).fetchone()[0]
        except Exception:
            receipt['general_failed']=True
        try:
            receipt['audio']=totals(audio(a,state,read,max_pages=calls,max_blobs=blobs))
        except Exception:
            receipt['audio_failed']=True
        receipt['ok']='general' in receipt and 'audio' in receipt and not receipt.get('general_failed')
        receipt['finished']=raw.iso()
        refresh.atomic_receipt(state/'live-evidence.json',receipt)
        return receipt


def main():
    os.umask(0o077)
    if __package__:
        from .audio_collector import collect_audio
    else:
        from audio_collector import collect_audio
    report=run(ROOT,reader(),collect_audio)
    print(json.dumps(report,sort_keys=True))
    return 0 if report['ok'] else 1


if __name__=='__main__':
    try:
        rc=main()
    except Exception:
        print('Evidence refresh incomplete. Check service prerequisites and private holds.',file=sys.stderr)
        rc=1
    sys.exit(rc)
