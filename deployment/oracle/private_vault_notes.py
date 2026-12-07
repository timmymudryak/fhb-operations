#!/usr/bin/python3
"""Edit the private Oracle vault through an authenticated, on-demand SSH terminal."""
import datetime
import fcntl
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

OPERATIONS = Path('/srv/fhb/system/YIMMY FHB3M/FHB Operations')
ARCHIVES = {'Note history', 'Original recovered versions', 'Original report versions'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def regular_file(path, root):
    return root.resolve() in path.resolve().parents and not path.is_symlink() and path.is_file() and path.absolute() == path.resolve()


def write_private(path, content, replace=False):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.save-', delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            if replace:
                os.replace(tmp, path)
            else:
                try:
                    os.link(tmp, path)
                except FileExistsError:
                    if path.is_symlink() or path.read_bytes() != content:
                        raise ValueError('A different note already has that name.')
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            tmp.unlink(missing_ok=True)


def new_name():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H%M%SZ') + ' ' + uuid.uuid4().hex[:8]


def persist(operations, target, before, changed, source=None):
    inbox = operations / 'Inbox'
    if target.is_symlink() or target.absolute() != target.resolve() or inbox not in target.resolve().parents:
        raise ValueError('Destination must be a regular private inbox note.')
    if any(name in ARCHIVES for name in target.relative_to(inbox).parts):
        raise ValueError('Archived originals are read-only.')
    guard = inbox / '.editor.lock'
    with guard.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        current = target.read_bytes() if target.is_file() else None
        if current != before:
            target = inbox / 'Recovered private drafts' / (target.stem + ' ' + new_name() + '.md')
            print('The original changed during editing. Your revision was saved as a separate draft.')
        elif before is not None:
            history = inbox / 'Note history' / target.parent.relative_to(inbox) / (target.stem + ' ' + digest(before) + '.md')
            write_private(history, before)
        if source is not None:
            write_private(inbox / 'Report annotations' / 'Original report versions' / (digest(source) + '.md'), source)
        write_private(target, changed, replace=target.exists())
        if target.read_bytes() != changed:
            raise RuntimeError('Saved note did not pass readback.')
        return target


def choose(paths, root):
    if not paths:
        print('There are no notes here yet.')
        return None
    for n, path in enumerate(paths, 1):
        print(f'{n:3}  {path.relative_to(root)}')
    value = input('Number to open, or Enter to return: ').strip()
    if value.isdecimal() and 1 <= int(value) <= len(paths):
        return paths[int(value) - 1]
    return None


def title():
    value = input('Title, or Enter to return: ').strip()
    if not value:
        return None
    if len(value) > 90 or not all(c.isalnum() or c in " .,'_()-" for c in value) or not value.strip('. '):
        raise ValueError('Use a title of up to 90 letters, numbers, spaces or simple punctuation.')
    return value


def edit(operations, target, initial, before, source=None):
    with tempfile.TemporaryDirectory(prefix='fhb-private-note-') as folder:
        scratch = Path(folder) / 'note.md'
        scratch.write_bytes(initial)
        print('Save and close the editor to keep your changes. Ctrl+X closes it.', flush=True)
        subprocess.run(['/usr/bin/rnano', '--ignorercfiles', '--nonewlines', str(scratch)], check=True)
        result = scratch.read_bytes()
        if result == initial:
            print('No changes.')
            return
        result.decode('utf-8')
        path = persist(operations, target, before, result, source)
        print('Saved and verified in ' + str(path.relative_to(operations)))


def menu(operations=OPERATIONS, first=None):
    inbox = operations / 'Inbox'
    reports = operations / 'Reports'
    if not inbox.is_dir() or not reports.is_dir():
        raise ValueError('The private operating vault is unavailable.')
    while True:
        print('\nFHB private notes on Oracle\n1  Create a handoff\n2  Edit an inbox note or annotation\n'
              '3  Annotate a generated report\n4  Create a private note\n5  Read an archived original\n0  Close')
        choice = first or input('Choose: ').strip()
        first = None
        if choice in ('', '0'):
            return
        try:
            if choice in ('1','4'):
                label = title()
                if not label:
                    continue
                handoff = choice == '1'
                folder = 'Handoffs' if handoff else 'Private notes'
                target = inbox / folder / (label + ' ' + new_name() + '.md')
                if handoff:
                    template = (operations/'Templates/Handoff intake template.md').read_text()
                    initial = template.replace('{{title}}', label).encode()
                else:
                    initial = ('# ' + label + '\n\n').encode()
                edit(operations, target, initial, None)
            elif choice in ('2','5'):
                archive = choice == '5'
                files = [p for p in sorted(inbox.rglob('*.md')) if regular_file(p, inbox)
                         and any(k in ARCHIVES for k in p.relative_to(inbox).parts) == archive]
                path = choose(files, inbox)
                if path and archive:
                    subprocess.run(['/usr/bin/rnano', '--ignorercfiles', '--view', str(path)], check=True)
                elif path:
                    before = path.read_bytes()
                    edit(operations, path, before, before)
            elif choice == '3':
                path = choose([p for p in sorted(reports.glob('*.md')) if regular_file(p, reports)], reports)
                if not path:
                    continue
                raw = path.read_bytes()
                fingerprint = digest(raw)
                target = inbox / 'Report annotations' / (path.stem + ' ' + fingerprint[:16] + '.md')
                before = target.read_bytes() if target.exists() else None
                if before is not None:
                    edit(operations, target, before, before)
                else:
                    link = f'[Original report version](Original%20report%20versions/{fingerprint}.md)'
                    prefix = (f'# Personal copy of {path.stem}\n\n{link}\n\n'
                              '## My notes\n\n\n## Report at capture\n\n').encode()
                    edit(operations, target, prefix + raw, None, raw)
        except (OSError, ValueError, subprocess.CalledProcessError) as err:
            print('Could not complete that edit: ' + str(err))


if __name__ == '__main__':
    os.umask(0o077)
    try:
        if sys.argv[1:] not in ([], ['--handoff']):
            raise SystemExit('Pass --handoff to open a new internal handoff.')
        menu(first='1' if sys.argv[1:] else None)
    except (KeyboardInterrupt, EOFError):
        print()
