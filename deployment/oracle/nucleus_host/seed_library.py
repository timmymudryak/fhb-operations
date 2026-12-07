import hashlib
import json
import os
import sys
import shutil
from pathlib import Path

src = Path(sys.argv[1]).resolve() / 'library'
if not src.is_dir(): raise ValueError('Missing restored Nucleus library')
dest = Path('/srv/fhb/system/YIMMY FHB3M/Nucleus library')
conflicts = []
new = equal = 0
umask = os.umask(0o077)
for item in sorted(src.rglob('*')):
    relative = item.relative_to(src)
    target = dest / relative
    assert not item.is_symlink() and not target.is_symlink()
    if item.is_dir():
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
    elif item.is_file():
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not target.exists():
            try:
                with target.open('xb') as out, item.open('rb') as inp:
                    shutil.copyfileobj(inp, out)
                new += 1
            except FileExistsError:
                pass
        assert target.is_file()
        if item.read_bytes() == target.read_bytes():
            equal += 1
        else:
            conflicts.append(str(relative))
print(json.dumps({'copied':new,'matching':equal,'conflicts':conflicts}))
