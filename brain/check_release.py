"""Exercise a release in an ephemeral environment. No raw text or IDs in stdout.
Use a fresh DB and scratch directory, never the operational cluster for a restore.
"""
import argparse, collections, hashlib, json, os, re, sqlite3, stat, subprocess, sys, tarfile, tempfile, uuid
from pathlib import Path
from contextlib import closing
from raw import Archive,Catalog,normal,street
def expect(c):
    if not c: raise ValueError('verification failed')
def extract(stream,root):
    root=Path(root)
    expect(not root.exists())
    root.mkdir(mode=0o700)
    members={}; size=0
    with tarfile.open(fileobj=stream,mode="r|gz") as tar:
        for entry in tar:
            if entry.isdir() and entry.name in ("cases","gaps","raw"): continue
            expect(entry.isreg() and re.fullmatch(r"(?:baseline\.json|manifest\.json|cases/[0-9a-f-]{36}\.json|gaps/[a-z]+\.json|raw/evidence\.sqlite)",entry.name))
            expect(entry.name not in members and 0<entry.size and len(members)<10000)
            size+=entry.size
            expect(size<=8*1024**3 and (entry.name=='raw/evidence.sqlite' or entry.size<=10*1024**2))
            dest=root/entry.name
            dest.parent.mkdir(mode=0o700,exist_ok=True)
            h=hashlib.sha256()
            with tar.extractfile(entry) as source,dest.open('xb') as f:
                while chunk:=source.read(1024*1024):
                    h.update(chunk);f.write(chunk)
            members[entry.name]=h.hexdigest()
    members.pop('manifest.json')
    expect(members==json.loads((root/'manifest.json').read_bytes()))
    check_archive(root)
def check_archive(root):
    stats=json.loads((root/'baseline.json').read_bytes())
    with closing(Archive(root/'raw')) as a:
        actual=a.verify()
        expect(actual==stats['counts'])
        expect(stats['verified_bytes']==a.db.execute('select sum(length(bytes)) from objects').fetchone()[0])
        for k,(n,u) in stats['binaries'].items():
            expect(a.db.execute("SELECT count(*),count(distinct object_id) FROM latest WHERE kind=? and object_id!=''",(k,)).fetchone()==(n,u))
        missing=json.loads((root/'gaps'/'recordings.json').read_bytes())
        expect(len(missing)==stats['missing_audio'])
        expect(len(missing)+actual['recording']==stats['recording_flags'])
        print('Verified stored references, immutable rows and binary hashes',sum(actual.values()),stats['verified_bytes'])
def test_index(vault,root,database):
    import learning, refresh
    from storage import Brain
    from psycopg.conninfo import make_conninfo
    writer=Brain(make_conninfo(database,options="-c role=fhb_brain_writer"))
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        index=tmp/'index.sqlite'
        # Receipts and indexes belong to the disposable copy.
        (root/'state').mkdir(mode=0o700,exist_ok=True)
        for i in ['11','12']:
            receipt=refresh.run(writer,i,vault=vault,inbox=tmp,archive=root,catalog=index)
            expect(receipt['ok'] and receipt['cases']['checked']>0 and not receipt['cases']['held'])
        expect(receipt['cases']['changed']==receipt['learning']['changed']==0)
        catalog=Catalog(index)
        case=json.loads(next((root/'cases').glob('*.json')).read_bytes())
        lid=case['lead_id']
        lookup=catalog.read("select label from identity where lead=?",(lid,))[0]['label']
        env={'BRAIN_DSN':make_conninfo(database,options='-c role=fhb_brain_reader'),'BRAIN_CATALOG':str(index),'PATH':os.environ['PATH']}
        queries=[('initialize',{}),('tools/list',{}),('tools/call',{'name':'deal_brief','arguments':{'lookup':lookup,'task':'prep my reduction call'}})]
        lines=''.join(json.dumps(dict(id=i+1,jsonrpc='2.0',method=m,params=p))+'\n' for i,(m,p) in enumerate(queries))
        out=subprocess.run([sys.executable,'-B',str(Path(__file__).with_name('reader.py'))],env=env,
                           input=lines,text=True,capture_output=True,check=True,timeout=40).stdout
        result=[json.loads(row)['result'] for row in out.splitlines()]
        expect(len(result[1]['tools'])==4 and result[2]['isError']==False)
        plain=result[2]['content'][0]['text']
        doc=json.loads(plain)
        keys=[m['key'] for m in doc['method']]
        expect(keys==['vault:playbooks/reduction-calls','vault:decisions/short-seller-call-cards'])
        expect(doc['case']['text']==case['body'][:2400] and doc['matches']==[{'label':lookup,'lead':lid}])
        expect(len(plain)<9000)
        print('Cold MCP session verified exact match, reviewed snapshot and both rules. Response characters',len(plain))
        print('Indexed',receipt['learning']['notes'],'notes,',receipt['learning']['procedures'],'procedure locators and',receipt['catalog_leads'],'lead locators. Replay changes 0.')
def synthetic(vault,dsn):
    import psycopg
    with psycopg.connect(dsn,autocommit=True) as c:c.execute(Path(__file__).with_name('schema.sql').read_text())
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp)
        lid=str(uuid.uuid4())
        with closing(Archive(root/'raw')) as archive:
            archive.add('lead',{'id':lid,'propertyLine1':'12 Example Road','propertyCity':'Sample','propertyState':'ZZ','contractPrice':'79000'},"2026-06-01T01:00:00Z")
        (root/'cases').mkdir(mode=0o700)
        (root/'cases'/(lid+'.json')).write_text(json.dumps(dict(lead_id=lid,key='case:'+lid,status='verified',kind='deal',title='Fictional property',source='synthetic',body='A synthetic receipt only.',meta={'contract_price':'79000'},as_of='2026-06-02T01:00:00Z')))
        test_index(vault,root,dsn)
if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser()
    ap.add_argument('mode',choices=['extract','verify','synthetic','test-restored-copy'])
    ap.add_argument('--root',type=Path)
    opts=ap.parse_args()
    vault=Path(__file__).resolve().parents[1]/'vault'
    if opts.mode=='synthetic':synthetic(vault,os.environ["BRAIN_TEST_DSN"])
    elif opts.mode=='test-restored-copy':test_index(vault,opts.root,os.environ["BRAIN_TEST_DSN"])
    elif opts.mode=='verify':check_archive(opts.root)
    else:extract(sys.stdin.buffer,opts.root)
