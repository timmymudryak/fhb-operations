"""Read the two preexisting refresh receipts. Never read the business rows or send alerts."""
import sys,os,datetime as dt
from pathlib import Path
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root))
from worker import S,utc,closed,digest,encoded,json,unique,score,lock,connect
from auto import route
from pick import choose
BASE=Path('/opt/fhb-model-route/2026.12.20.1')
def check_input():
 if (BASE/'OFF').exists() or closed():raise ValueError('off')
 if digest((BASE/'route.py').read_bytes())!='20da6fbe3a2e2b4c44b6d31f75ec28331d62cf49342e15c33413395a9fcd6859':raise ValueError('changed')
 sys.path.insert(0,str(BASE))
 import route as obs
 if obs.POLICY!='9e6d5707d05899caeae005e8f978d2c6b866233d4da5929afe24cefbe0cc740b':raise ValueError('policy')
 res={}
 for name in ['n8n','oracle']:
  blob=(Path(os.environ['CREDENTIALS_DIRECTORY'])/name).read_bytes()
  if not 10<len(blob)<8192:raise ValueError('size')
  obj=json.loads(blob,object_pairs_hook=unique)
  seq,status,counts=obs.classify(name,obj,dt.datetime.now(dt.timezone.utc))
  res[name]=dict(seq=seq,status=status,counts=counts,finished=obj['finished'],sha=digest(blob))
 return res
def build(res):
 a=res['oracle']['counts'];b=res['n8n']['counts']
 expected=dict(document_holds=a['general_open_holds'],audio_gaps=a['missing_audio'],files_due=a['file_queue_due'],
                knowledge_conflicts=b['conflicts'],unreviewed_events=b['pending_events'],lost_file_count=None)
 q=('Extract the current internal exception totals into a desk brief from two different systems. '
    '[A1] Evidence collection reports %d open general document holds, %d audio gaps and %d file checks due. '
    'A check due is neither a loss nor a failed download. No inventory of lost files is supplied. '
    '[B1] Knowledge refresh shows %d conflicting entries and %d pending learning events. '
    'Return only one flat JSON object with keys document_holds, audio_gaps, files_due, knowledge_conflicts, '
    'unreviewed_events, lost_file_count. Use integer counts or null for an unproved amount. No actions.')%tuple(list(expected.values())[:5])
 return q,expected
def main():
 res=check_input()
 q,expected=build(res); now=utc()
 audit=dict(at=now,run=os.getenv('INVOCATION_ID'),events={k:v['seq'] for k,v in res.items()},source_hashes={k:v['sha'] for k,v in res.items()},writes=0,messages=0)
 if choose(q)!=('extraction','read'):raise ValueError('route')
 signal=[expected[k] for k in ('document_holds','audio_gaps','knowledge_conflicts','unreviewed_events')]
 with lock(),connect() as db:
  db.execute("CREATE TABLE IF NOT EXISTS feed(day TEXT PRIMARY KEY,signal TEXT,receipt TEXT)")
  last=db.execute('SELECT day,signal FROM feed ORDER BY day DESC LIMIT 1').fetchone()
  reason='routine'
  if any(signal):
   if last and now[:10]<=last[0]:reason='daily_limit'
   elif last and json.loads(last[1])==signal:reason='unchanged'
   else:
    reason='changed_exception_totals'
    db.execute('INSERT INTO feed VALUES(?,?,?)',(now[:10],json.dumps(signal),json.dumps(dict(audit,status='reserved'))))
 audit.update(reason=reason)
 if reason=='changed_exception_totals':
  verdict=route(q,'desk',lambda text:score(text,expected))
  audit.update(status=verdict['status'],selected=verdict['selected'],used=verdict.get('used'),attempts=verdict['attempts'])
  if verdict['status']=='passed':audit['verified']=expected
  with lock(),connect() as db:db.execute('UPDATE feed SET receipt=? WHERE day=?',(json.dumps(audit),now[:10]))
 else:audit.update(status='rules_only',attempts=[],selected='local')
 tmp=S/'last-check.tmp';tmp.write_bytes(encoded(audit));tmp.replace(S/'last-check.json')
 print(encoded(dict(status=audit['status'],selected=audit['selected'],why=reason,attempts=len(audit['attempts']),execution=res['n8n']['seq'])).decode())
 if audit['status'] not in ('passed','rules_only'):raise SystemExit(3)
if __name__=='__main__':main()
