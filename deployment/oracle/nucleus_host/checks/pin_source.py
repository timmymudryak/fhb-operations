"""Write byte pins for the frozen, verified restoration and an aggregate media/DB comparison."""
import hashlib
import json
import sys
from pathlib import Path

staged = Path(sys.argv[1]).resolve()
live = Path('/var/lib/fhb-nucleus/system')
base = Path(sys.argv[2]).resolve()
tag, run = sys.argv[3:5]
def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for buf in iter(lambda:f.read(1024*1024),b''):h.update(buf)
    return h.hexdigest()
manifest = json.loads((staged/'recovery-manifest.json').read_bytes())
root_files = ('original-project.zip','manage.py','roster.json','import-receipt.json')
source_dirs = ('dist','handlers','server','maps','source-archive')
names = list(root_files)+[p.relative_to(staged).as_posix() for folder in source_dirs for p in sorted((staged/folder).rglob('*')) if p.is_file()]
pins = {}
for name in names:
    expected=manifest['files'][name]
    assert sha(staged/name)==expected and sha(live/name)==expected, name
    pins[name]=expected
receipt={'schema':1,'release':tag,'verified_run':run,'manifest_sha256':sha(staged/'recovery-manifest.json'),'original_files':pins}
dest=base/'legacy-source-pins.json'
with dest.open('x') as f:json.dump(receipt,f,sort_keys=True)
print(json.dumps({'pinned_files':len(pins),'source_manifest_sha256':receipt['manifest_sha256']}))
