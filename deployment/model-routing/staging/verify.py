"""Read only the disposable staging database, verifying its saved native outputs."""
import json, sqlite3, pathlib, sys, re
p=pathlib.Path(sys.argv[1])
assert re.fullmatch('/var/lib/fhb-route-lab[.][a-zA-Z0-9]{8}',str(p))
db=sqlite3.connect((p/'state/.n8n/database.sqlite').as_uri()+'?mode=ro',uri=True)
assert db.execute('select count(*) from credentials_entity').fetchone()[0]==0
assert db.execute('select count(*) from workflow_entity').fetchone()[0]==1
wid,ver,active,published,nodes=db.execute("select id,versionId,active,activeVersionId,nodes from workflow_entity").fetchone()
assert wid=='FHBRouteTest001' and not active and not published
assert [n['type'] for n in json.loads(nodes)]==['n8n-nodes-base.manualTrigger','CUSTOM.fhbReadOnlyRoute']
rows=db.execute('select e.id,e.workflowId,e.workflowVersionId,e.mode,e.status,e.startedAt,e.stoppedAt,d.data from execution_entity e left join execution_data d on e.id=d.executionId order by e.id').fetchall()
for r in rows:print(r[:7],file=sys.stderr)
eid,owner,rver,mode,status,beg,end,body=rows[-1]
assert mode=='cli' and owner==wid and rver in (None,ver) and status=='success' and end
tree=json.loads(body)
def pull(a):
    if type(a)==str and a.isdecimal():return pull(tree[int(a)]) if not isinstance(tree[int(a)],str) else tree[int(a)]
    if type(a)==dict:return {k:pull(v) for k,v in a.items()}
    if type(a)==list:return [pull(v) for v in a]
    return a
def item(a):return tree[int(a)] if type(a)==str and a.isdecimal() else a
rd=item(item(tree[0]['resultData'])['runData'])
assert set(rd)=={'Start fixture','Evaluate installed routing policy'}
node=item(item(rd['Evaluate installed routing policy'])[0])
outputs=pull(node['data'])['main'][0]
assert len(outputs)==1
result=outputs[0]['json']
assert result['workflow']==wid and result['execution']==str(eid)
assert result['code_sha']=='20da6fbe3a2e2b4c44b6d31f75ec28331d62cf49342e15c33413395a9fcd6859' and result['policy_sha']=='9e6d5707d05899caeae005e8f978d2c6b866233d4da5929afe24cefbe0cc740b'
assert result['status']=='passed' and result['inference']==False and len(result['cases'])==9 and result['cost_usd']==0
assert [a.get('selection') for a in result['cases']]==['gpt-6-luna','gpt-6-luna','gpt-6.2-sol','gpt-6.3-astra','gpt-6.3-astra',None,None,None,'local-rules']
print(json.dumps(dict(stage='isolated native CLI',published=published,workflow_version=ver,execution_version=rver,
                      status=status,started=beg,finished=end,native_node_ms=node['executionTime'],credential_rows=0,output=result),indent=2))
