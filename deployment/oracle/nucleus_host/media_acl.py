#!/usr/bin/python3
import subprocess
from pathlib import Path

root = Path('/var/lib/fhb-nucleus/system/media')
for p in root.iterdir():
    if p.is_symlink() or not p.is_file():
        continue
    acl = subprocess.check_output(['/usr/bin/getfacl','-cp','--',str(p)], text=True)
    if 'user:fhb:r--' not in acl.splitlines():
        subprocess.run(['/usr/bin/setfacl','-m','u:fhb:r','--',str(p)],check=True)
