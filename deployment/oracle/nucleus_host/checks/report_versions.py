import hashlib,json,sys,re
from pathlib import Path
names=['Signed deal evidence drafts.md','Signed deal handoff report.md','Signed deal owner decisions.json']
for directory in sys.argv[1:]:
 rows={}
 for n in names:
  b=(Path(directory)/n).read_bytes()
  rev=json.loads(b).get('batch') if n.endswith('.json') else (re.search(rb'^<!-- fhb-generated ([A-Za-z0-9-]+)',b).group(1).decode())
  rows[n]=[rev,hashlib.sha256(b).hexdigest()]
 print(json.dumps(rows))
