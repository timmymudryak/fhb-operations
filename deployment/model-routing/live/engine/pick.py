"""Task selection only. No I/O beyond reading the adjacent fixed versioned policy."""
import hashlib,json,re
from pathlib import Path
from intent import classify
here=Path(__file__).resolve().parent
P=json.loads((here/'live.json').read_text())
if P['mode']!='read-only' or P['actions'] is not False or P['max_attempts']!=2 or P['policy']!=hashlib.sha256((here/'base.json').read_bytes()).hexdigest():raise RuntimeError('invalid policy')
sensitive=re.compile(r"(?i)https?://|\bsk-[a-z0-9_-]{8}|\b(?:bearer|password|client_secret|api_key|ssn|social security number)\b|@|\d{3}[- .]?\d{2}[- .]?\d{4}\b|\d{3}\D{0,3}\d{3}\D{0,2}\d{4}|\d{13,}|-----BEGIN |\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}")
def choose(prompt):
 if type(prompt)!=str or len(prompt.encode('utf-8','replace'))>5800 or sensitive.search(prompt):return 'hold','hold'
 task=classify(prompt)
 return task,P['routes'].get(task,'hold')
