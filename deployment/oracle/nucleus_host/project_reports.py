#!/usr/bin/python3
"""Project current private report bytes to the isolated Nucleus reader."""
import os
import tempfile
from pathlib import Path

source = Path('/srv/fhb/system/YIMMY FHB3M/FHB Operations/Reports')
target = Path('/var/lib/fhb-nucleus/desktop-reports')
if not source.is_dir() or not target.is_dir():
    raise SystemExit('Required report directory unavailable')

def published(path):
    return path.suffix == '.md' or path.name == 'Signed deal owner decisions.json'

current = {p.name for p in source.iterdir() if published(p) and p.is_file() and not p.is_symlink()}
if not current:
    raise SystemExit('No current reports available')
for name in sorted(current):
    src = source / name
    dest = target / name
    content = src.read_bytes()
    if dest.exists() and dest.read_bytes() == content:
        continue
    with tempfile.NamedTemporaryFile(prefix='.publish-', dir=target, delete=False) as f:
        try:
            os.fchmod(f.fileno(), 0o640)
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
            os.utime(f.fileno(), ns=(src.stat().st_atime_ns, src.stat().st_mtime_ns))
            os.replace(f.name, dest)
        finally:
            if os.path.isfile(f.name):
                os.unlink(f.name)
for old in target.iterdir():
    if published(old) and old.name not in current and old.is_file():
        old.unlink()
