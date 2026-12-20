"""Route an FHB read. All inferences yield drafts. Do not execute generated text."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from worker import call,digest,encoded,validate,score,json,unique,re,ROOT,closed,lanes
from pick import choose,P
def route(q,mode='draft',check=None):
 task,first=choose(q)
 out=dict(task=task,selected=first,version=P['version'],source_sha=digest(q.encode()),attempts=[],status='held',writes=0)
 if first=='hold' or closed():return out
 if first=='local':out.update(status='local_only');return out
 lane=first
 for ix in range(P['max_attempts']):
  m,t=call(q,lane,mode,task)
  if t is not None:
   verdict,why=check(t) if check is not None else (False,'no_checker')
   m.update(passed=verdict,mark=why)
   out['attempts'].append(m)
   if verdict:
    out.update(status='passed',used=lane)
    if mode=='draft':out['answer']=json.loads(t)
    return out
  else:
   out['attempts'].append(m)
   if m['status']!='invalid_response' and not (m['status']=='rejected' and m.get('code') in ('model_not_found','model_not_available')):return out
  lane=P['fallback'].get(first)
  if not lane:break
 return out

def samples(blob):
 if digest(blob)!='77d6c9a793bcac16ca86b217607cdf83a5dc75d2f1f4598ab58a643c881c9fb8':raise ValueError('unknown test')
 for c in json.loads(blob):
  out=route(c['prompt'],'blind',lambda t:score(t,c['expected']))
  out.update(case=c['id'],expected_task=c['task'],matched=c['task']==out['task'])
  print(encoded(out).decode(),flush=True)

def draft(q):
 # Only minimized evidence. No access to the original case or business tools.
 if type(q)!=str or len(q.encode())>4950 or len(q.strip())<30 or closed():return dict(status='held',why='length_or_switch')
 chunks=re.split(r'\[([A-Z]\d{1,3})\]',q)
 ids=chunks[1::2];parts=dict(zip(ids,chunks[2::2]))
 if len(ids)!=len(parts) or not 1<=len(parts)<=10 or any(not x.strip() for x in parts.values()):return dict(status='held',why='missing_or_duplicate_sources')
 def check(s):
  try:
   x=json.loads(s,object_pairs_hook=unique)
   if type(x)!=dict or set(x)!={'answer','proof','missing'} or type(x['answer'])!=str or type(x['missing'])!=str or not 2<len(x['answer'])<=1800 or len(x['missing'])>600 or type(x['proof'])!=list or not 1<=len(x['proof'])<=10:return False,'shape'
   if any(type(el)!=dict or set(el)!={'id','quote'} or type(el['id'])!=str or el['id'] not in parts or type(el['quote'])!=str or not 4<=len(el['quote'].strip())<=180 or el['quote'] not in parts[el['id']] for el in x['proof']):return False,'unverified_quotes'
   if any(key not in parts for key in re.findall(r'\[([A-Z]\d+)\]',x['answer'])):return False,'source'
   return True,'quoted_source_checked'
  except (ValueError,TypeError,RecursionError):return False,'invalid'
 suffix='\nReturn only JSON {"answer":"short internal draft","proof":[{"id":"source ID without brackets","quote":"4 to 180 characters copied verbatim from that source"}],"missing":"unverified items, or empty string"}. Cite every material source. Missing is unknown, never zero. Distinguish a proposal from delivery, a signature from funding, and recorded documents from legal authority. Do not recommend outreach or any action. No legal conclusions.'
 out=route(q+suffix,'draft',check)
 if out['status']=='passed':out.update(status='draft_quotes_checked',fact_review_needed=True)
 return out
if __name__=='__main__':
 payload=sys.stdin.buffer.read(15000)
 if sys.argv[1:]==['blind']:samples(payload)
 elif sys.argv[1:]==['draft']:print(encoded(draft(payload.decode().strip())).decode())
 else:sys.exit(2)
