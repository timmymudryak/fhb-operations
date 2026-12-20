"""No provider initialization. Each invocation reads seven unlabelled prompts."""
import hashlib,sys,pathlib,time,datetime,json
here=pathlib.Path(__file__).resolve().parent
root=here.parent
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
names=['pick.py','intent.py','live.json','base.json']
checks={n:sha(here/n) for n in names}
assert checks==json.loads((root/'engine-hashes.json').read_bytes())
texts=json.loads((root/'prompts.json').read_bytes())
assert len(texts)==7 and all(type(t)==str and 50<len(t)<4096 for t in texts)
sys.path.insert(0,str(here))
from pick import choose
import pick
assert pathlib.Path(pick.__file__).resolve()==here/'pick.py'
results=[]
for pos,text in enumerate(texts):
    start=time.monotonic_ns()
    task,lane=choose(text)
    elapsed=(time.monotonic_ns()-start)//1000
    assert lane in ('read','work','complex','local','hold')
    assert isinstance(task,str) and task.replace('_','').isalpha() and len(task)<64
    results.append(dict(position=pos+1,task=task,lane=lane,
                        engine_hashes=checks,elapsed_us=elapsed,
                        at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                        business_writes=0,provider_calls=0,notifications=0,cost_usd=0,
                        input_tokens=0,cached_tokens=0,output_tokens=0))
assert checks=={n:sha(here/n) for n in names}
print(json.dumps(results))
