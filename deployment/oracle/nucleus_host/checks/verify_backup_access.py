"""As the trusted backup account, copy and integrity-check the live SQLite database."""
import json
import os
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

root = Path('/var/lib/fhb-nucleus/system')
scratch = Path(sys.argv[1]).resolve()
os.umask(0o077)
unreadable = [str(p.relative_to(root)) for p in root.rglob('*') if p.is_file() and not os.access(p, os.R_OK)]
if unreadable:
    raise ValueError('Unreadable live snapshot inputs: ' + ', '.join(unreadable))
for name in ('audits', 'maintenance'):
    if not os.access(root / name, os.R_OK | os.W_OK | os.X_OK):
        raise ValueError('Maintenance account cannot update ' + name)

with tempfile.TemporaryDirectory(dir=scratch) as directory:
    with closing(sqlite3.connect((root / 'nucleus.sqlite').as_uri() + '?mode=rw', uri=True, timeout=30)) as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('ROLLBACK')
        with closing(sqlite3.connect(Path(directory) / 'nucleus.sqlite')) as dest:
            db.backup(dest, pages=512)
            if dest.execute('pragma quick_check').fetchone()[0] != 'ok':
                raise ValueError('Snapshot integrity check failed')
            count = dest.execute('select count(*) from records').fetchone()[0]
print(json.dumps({'sqlite_backup_and_integrity': True, 'records_in_backup': count,
                  'backup_reader_unreadable_files': 0, 'write_access': ['maintenance', 'audits']}))
