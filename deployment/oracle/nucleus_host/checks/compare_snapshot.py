"""Compare private physical media and sanitized logical data, without printing record contents."""
import json,hashlib,sqlite3,sys
from pathlib import Path
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for buf in iter(lambda:f.read(1024*1024),b''):h.update(buf)
 return h.hexdigest()
def dumps(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),default=lambda b:'bytes:'+hashlib.sha256(b).hexdigest()).encode()
def sig(x):return hashlib.sha256(dumps(x)).hexdigest()
def tree(root, keep=None):
 if not root.exists():return {'files':0,'hash':sig({})}
 rows={str(x.relative_to(root)):sha(x) for x in sorted(root.rglob('*')) if x.is_file() and (not keep or keep(x))}
 return {'files':len(rows),'hash':sig(rows)}
system=Path(sys.argv[1]);reports=Path(sys.argv[2]);library=Path(sys.argv[3])
db=sqlite3.connect((system/'nucleus.sqlite').resolve().as_uri()+'?mode=ro',uri=True,timeout=45)
db.execute('BEGIN')
tables={t[0] for t in db.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'")}
out={'tables':{},'entity_groups':{},'structure':{},'reports':{},'library':{},'media':{}}
for name in sorted(tables-{'sessions','tickets','oauth_state'}):
 assert name.isidentifier()
 columns=list(db.execute('pragma table_info('+name+')'))
 col_names=[c[1] for c in columns]
 keys=[c[1] for c in sorted(columns,key=lambda c:c[5]) if c[5]]
 if not keys:keys=col_names
 assert all(c.isidentifier() for c in col_names)
 h=hashlib.sha256(); n=0; groups={}
 for row in db.execute('select * from '+name+' order by '+','.join(keys)):
  item=dict(zip(col_names,row))
  if name in {'records','schemas'}:
   b=json.loads(item['body'])
   if name=='records' and item['entity']=='AppSetting' and any(x in str(b.get('key','')).lower() for x in ('secret','token','password')): b['value']=None
   item['body']=b
  raw=dumps(item)+b'\n';h.update(raw);n+=1
  if name=='records':
   e=item['entity']; m,sub=groups.setdefault(e,[0,hashlib.sha256()]); groups[e][0]=m+1;sub.update(raw)
 out['tables'][name]=[n,h.hexdigest()]
 if name=='records':out['entity_groups']={e:[m,sub.hexdigest()] for e,(m,sub) in groups.items()}
media=list(db.execute('select uri,filename,content_type,disk_key,byte_count from media order by uri'))
index={uri:(k,size) for uri,n,t,k,size in media}
calls=list(db.execute("select id,json_extract(body,'$.file_uri'),json_extract(body,'$.file_size') from records where entity='RecordedCall' order by id"))
content_hash={}
for uri,n,t,k,size in media:
 assert k==Path(k).name and k and not (system/'media'/k).is_symlink()
 if k not in content_hash:content_hash[k]=sha(system/'media'/k)
 assert (system/'media'/k).stat().st_size==size
assert all(uri in index and index[uri][1]==size for _,uri,size in calls)
out['media']={'recorded_calls':len(calls),'referenced_uris':len({uri for _,uri,_ in calls}),'media_rows':len(media),'physical_keys':len(content_hash),'unique_content':len(set(content_hash.values())),'bytes_once':sum((system/'media'/k).stat().st_size for k in content_hash),'reference_hash':sig(calls),'byte_hash':sig(content_hash),'index_hash':sig(media)}
out['reports']={x.name:sha(x) for x in sorted(reports.glob('*')) if x.is_file() and (x.suffix=='.md' or x.name=='Signed deal owner decisions.json')}
out['library']=tree(library,lambda p:p.suffix=='.md' or p.name=='.nucleus-sync.json')
out['structure']={name:tree(system/name) for name in ('dist','handlers','server','source-archive','maps','audits')}
out['originals']={name:sha(system/name) for name in ('original-project.zip','manage.py','roster.json','import-receipt.json')}
out['roles']=list(db.execute("select coalesce(json_extract(body,'$.role'),'unset'),count(*) from records where entity='User' group by 1 order by 1"))
print(json.dumps(out,sort_keys=True))
