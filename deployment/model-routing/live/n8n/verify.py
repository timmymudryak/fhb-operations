"""Read a single disposable SQLite execution, emit only fixed metadata."""
import json,sys,pathlib,hashlib,re,sqlite3,datetime
p=pathlib.Path(sys.argv[1])
assert re.fullmatch('/var/lib/fhb-intent-lab[.][a-zA-Z0-9]{8}',str(p)) and p.is_dir() and not p.is_symlink()
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
assert (p/'state/isolated').read_text().strip()=='isolated'
db=sqlite3.connect((p/'state/.n8n/database.sqlite').as_uri()+'?mode=ro',uri=True)
assert db.execute('select count(*) from credentials_entity').fetchone()[0]==0
assert db.execute('select count(*) from workflow_entity').fetchone()[0]==1
wid,ver,active,published,nodes=db.execute("select id,versionId,active,activeVersionId,nodes from workflow_entity").fetchone()
assert wid=='FHBIsoIntent002' and not active and not published
assert [n['type'] for n in json.loads(nodes)]==['n8n-nodes-base.manualTrigger','CUSTOM.fhbIntentRead']
rows=db.execute('select e.id,e.workflowId,e.workflowVersionId,e.mode,e.status,e.startedAt,e.stoppedAt,d.data from execution_entity e left join execution_data d on e.id=d.executionId order by e.id').fetchall()
assert len(rows)==1
eid,owner,rver,mode,status,beg,end,body=rows[0]
assert mode=='cli' and owner==wid and rver in (None,ver) and status=='success' and end
tree=json.loads(body)
def pull(a):
    if type(a)==str and a.isdecimal():return pull(tree[int(a)]) if not isinstance(tree[int(a)],str) else tree[int(a)]
    if type(a)==dict:return {k:pull(v) for k,v in a.items()}
    if type(a)==list:return [pull(v) for v in a]
    return a
def item(a):return tree[int(a)] if type(a)==str and a.isdecimal() else a
rd=item(item(tree[0]['resultData'])['runData'])
assert set(rd)=={'Start isolated test','Select seven routes'}
assert all(len(item(r))==1 for r in rd.values())
node=item(item(rd['Select seven routes'])[0])
outputs=pull(node['data'])['main'][0]
assert len(outputs)==7
want=['extraction','draft_field','classification','monitor','code','underwriting','complex_title']
lanes=['read','work','work','local','work','work','complex']
hashes=json.loads((p/'engine-hashes.json').read_text())
assert hashes=={n:digest(p/'custom'/n) for n in ('pick.py','intent.py','base.json','live.json')}
checks=[]
for i,x in enumerate(outputs):
    r=x['json']
    assert r['workflow']==wid and r['execution']==str(eid) and r['mode']=='cli'
    assert r['position']==i+1 and r['engine_hashes']==hashes
    assert all(r[k]==0 for k in ('provider_calls','business_writes','notifications','cost_usd','input_tokens','cached_tokens','output_tokens'))
    assert r['task']==want[i] and r['lane']==lanes[i]
    checks.append({k:r[k] for k in ('position','task','lane','elapsed_us','at')})
scoped=['custom/'+n for n in hashes]+['run.sh','workflow.json','prompts.json','engine-hashes.json','custom/offline.py','custom/FhbIntentRead.node.js']
pack={k:digest(p/k) for k in scoped}
n8n=json.loads(pathlib.Path('/srv/fhb/repo/runtime/node_modules/n8n/package.json').read_text())['version']
print(json.dumps(dict(stage='isolated native CLI',published=published,active=bool(active),workflow=wid,execution=eid,workflow_version=ver,execution_version=rver,mode=mode,
 status=status,started=beg,finished=end,n8n=n8n,native_node_ms=node['executionTime'],credential_rows=0,private_loopback_only=True,outputs=checks,
 policy_version=json.loads((p/'custom/live.json').read_bytes())['version'],stage_hashes=pack,
 provider_calls=0,input_tokens=0,output_tokens=0,cached_tokens=0,cost_usd=0,business_writes=0,notifications=0,
 readback_at=datetime.datetime.now(datetime.timezone.utc).isoformat()),indent=2))
