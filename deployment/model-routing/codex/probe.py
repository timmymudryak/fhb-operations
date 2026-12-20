"""Turn-local sandbox smoke test of file-based CLI profiles. No hosted model, account credential or network egress."""
from pathlib import Path
import datetime as dt, http.server, json, threading, os, secrets, hashlib, tempfile, subprocess, time, sqlite3, shutil, re
HERE=Path(__file__).resolve().parent
CODEX=shutil.which('codex')
HOME=Path.home()/'.codex'
MODELS=['gpt-6.1-sol','gpt-6-luna','gpt-6.2-sol','gpt-6.3-astra']
os.umask(0o077)
def stamp(): return dt.datetime.now(dt.timezone.utc).isoformat(timespec='milliseconds')
def sha(x):return hashlib.sha256(x).hexdigest()
def state():
 data=(HOME/'config.toml').read_bytes()
 file_re=re.compile(rb'^(model|model_reasoning_effort)\s*=\s*"([a-z0-9._-]+)"',re.M)
 cfg={k.decode():v.decode() for k,v in file_re.findall(data.split(b'\n[')[0])}
 conn=sqlite3.connect((HOME/'state_5.sqlite').as_uri()+'?mode=ro',uri=True)
 conn.execute('pragma query_only=ON')
 hist={r[0]:tuple(r[1:]) for r in conn.execute('select id, archived, model, tokens_used,updated_at from threads')}
 conn.close()
 catalog=json.load((HOME/'models_cache.codex_work_desktop.json').open())
 profiles=sorted(p.name for p in (HERE/'profiles').glob('*.config.toml') if (HOME/p.name).exists())
 status={'at':stamp(),'settings':cfg,'cfg_sha256':sha(data),'cfg_modified_ns':(HOME/'config.toml').stat().st_mtime_ns,'existing_target_profiles':profiles,'threads':len(hist),'archived':sum(x[0] for x in hist.values()),'thread_id_sha256':sha(('\n'.join(sorted(hist))).encode()),'catalog_at':catalog['fetched_at'],'model_inventory':{}}
 for x in catalog['models']:
  model=x['slug']
  if model in MODELS:
   hits=[r for r in hist.values() if r[1]==model and r[2]>0]
   status['model_inventory'][model]={'listed':x['visibility']=='list','medium':'medium' in [e['effort'] for e in x['supported_reasoning_levels']],'context_window':x['context_window'],'max_context_window':x['max_context_window'],'history_threads_with_tokens':len(hits),'most_recent_history_update':dt.datetime.fromtimestamp(max(r[3]for r in hits),tz=dt.timezone.utc).isoformat() if hits else None}
 return status,hist
class Local(http.server.BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_GET(self):
  self.send_error(404)
 def do_POST(self):
  if self.path!='/v1/responses' or self.headers.get('Authorization'):return self.send_error(400)
  data=self.rfile.read(int(self.headers['Content-Length']))
  if self.headers.get('Content-Encoding')=='zstd':
   data=subprocess.run([shutil.which('node'),'-e','process.stdout.write(require("node:zlib").zstdDecompressSync(require("node:fs").readFileSync(0)))'],input=data,capture_output=True,check=True).stdout
  d=json.loads(data)
  self.server.reads.append({'at':stamp(),'model':d['model'],'reasoning':(d.get('reasoning') or {}).get('effort'),'authorization_received':False})
  self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Cache-Control','no-cache');self.end_headers()
  def send(typ,**obj):self.wfile.write(('event: '+typ+'\ndata: '+json.dumps(dict(type=typ,**obj))+'\n\n').encode())
  r={'id':'resp_local','object':'response','status':'in_progress','model':d['model'],'output':[]}
  msg={'type':'message','id':'msg_local','status':'in_progress','role':'assistant','content':[]}
  send('response.created',response=r)
  send('response.output_item.added',output_index=0,item=msg)
  part={'type':'output_text','text':'','annotations':[]}
  send('response.content_part.added',item_id='msg_local',output_index=0,content_index=0,part=part)
  send('response.output_text.delta',item_id='msg_local',output_index=0,content_index=0,delta='OFFLINE_ACK')
  part['text']='OFFLINE_ACK'
  send('response.output_text.done',item_id='msg_local',output_index=0,content_index=0,text=part['text'])
  send('response.content_part.done',item_id='msg_local',output_index=0,content_index=0,part=part)
  msg.update(status='completed',content=[part])
  send('response.output_item.done',output_index=0,item=msg)
  r.update(status='completed',output=[msg])
  send('response.completed',response=r)
def test():
 before,h=state()
 proof={'mode':'offline CLI routing, synthetic SSE response. No provider inference.','provider_charge_usd':0,'genuine_provider_usage':None,'cli':subprocess.check_output([CODEX,'--version'],text=True).strip(),'before':before,'runs':[]}
 with tempfile.TemporaryDirectory(prefix='fhbcodextest-',dir='/private/tmp')as raw, http.server.HTTPServer(('127.0.0.1',0),Local) as srv:
  root=Path(raw); c=root/'.codex';c.mkdir(mode=0o700); wd=root/'isolated';wd.mkdir(mode=0o700)
  env={'HOME':raw,'CODEX_HOME':str(c),'TMPDIR':raw+'/','LANG':'en_US.UTF-8','PATH':'/usr/bin:/bin:/usr/sbin:/sbin','RUST_LOG':'off'}
  port=srv.server_port
  sandbox=f'(version 1) (allow default) (deny network-outbound) (allow network-outbound (remote ip "localhost:{port}")) (deny file-read* file-write* (subpath "{HOME}"))'
  portinfo=f'http://127.0.0.1:{port}/v1'
  (c/'config.toml').write_text(f'''model = "gpt-6.1-sol"
model_reasoning_effort = "medium"
model_provider = "fixture"
cli_auth_credentials_store = "file"
[model_providers.fixture]
name = "Local synthetic fixture"
base_url = "{portinfo}"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
stream_idle_timeout_ms = 4000
''')
  initial=sha((c/'config.toml').read_bytes())
  templates={}
  for p in (HERE/'profiles').glob('*.config.toml'):
   data=p.read_bytes()
   assert re.fullmatch(rb'model = "gpt-6(?:\.2-sol|\.3-astra|-luna)"\nmodel_reasoning_effort = "medium"\n',data)
   (c/p.name).write_bytes(data);templates[p.name]=sha(data)
  proof['profile_sha256']=templates
  threading.Thread(target=srv.serve_forever,daemon=True).start()
  for profile,override,want in [('fhb-read',None,MODELS[1]),('fhb-work',None,MODELS[2]),('fhb-complex',None,MODELS[3]),('fhb-work',MODELS[3],MODELS[3]),(None,None,MODELS[0])]:
   if profile is None:
    for nm,hsh in templates.items():
     assert sha((c/nm).read_bytes())==hsh
     (c/nm).unlink()
    proof['isolated_profile_rollback']=not list(c.glob('*.config.toml')) and sha((c/'config.toml').read_bytes())==initial
   srv.reads=[]
   cmd=['/usr/bin/sandbox-exec','-p',sandbox,CODEX,'exec','--strict-config','--skip-git-repo-check','--sandbox','read-only','--json']
   if profile:cmd.extend(['--profile',profile])
   if override:cmd.extend(['--model',override])
   stamp0=stamp();t=time.perf_counter()
   x=subprocess.run(cmd+['Synthetic routing probe only. Return OFFLINE_ACK. Do not use tools.'],env=env,cwd=wd,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=15)
   mts=round((time.perf_counter()-t)*1000,1)
   events=[json.loads(r) for r in x.stdout.splitlines() if r.startswith('{')]
   ids=[r.get('thread_id') for r in events if r.get('type')=='thread.started']
   if x.returncode or not ids or not srv.reads:
    print('error',x.returncode,[r.get('type')for r in events],x.stderr[:750],x.stdout[:500]);return False
   thread=ids[0];ok=any((e.get('item') or {}).get('text')=='OFFLINE_ACK' for e in events)
   db=sqlite3.connect((c/'state_5.sqlite').as_uri()+'?mode=ro',uri=True)
   row=db.execute('select model,model_provider,reasoning_effort from threads where id=?',(thread,)).fetchone()
   db.close()
   files=list((c/'sessions').rglob('*'+thread+'.jsonl'))
   turns=[o['payload'].get('model') for f in files for line in f.open() for o in [json.loads(line)] if o.get('type')=='turn_context']
   proof['runs'].append(dict(at=stamp0,elapsed_ms=mts,profile=profile,override=override,expected=want,thread_id=thread,db=row,turn_context=turns,requests=srv.reads,ack=ok,exit_code=x.returncode))
   print(profile,override,thread,row,turns,srv.reads,ok)
   assert len(srv.reads)==1 and srv.reads[0]['model']==want and row[0]==want and row[1]=='fixture' and ok and 'turn.completed' in [r.get('type') for r in events]
  srv.shutdown()
 after,ha=state();proof['after']=after
 proof['state_comparison']={'preexisting_ids_missing':len(h.keys()-ha.keys()),'new_external_ids':len(ha.keys()-h.keys()),'archive_state_changed':sum(h[k][0]!=ha[k][0]for k in h.keys()&ha.keys()),'config_unchanged':all(before[k]==after[k]for k in ['cfg_sha256','cfg_modified_ns','existing_target_profiles']),'test_ids_in_real_storage':len({r['thread_id'] for r in proof['runs']}&ha.keys()),'isolated_home_removed':not root.exists()}
 print(proof['state_comparison'])
 receipt=HERE/'receipt.json'
 receipt.write_text(json.dumps(proof,indent=2)+'\n')
 return True
if __name__=='__main__':raise SystemExit(0 if test() else 1)
