"""Exercise the installed private note and handoff editor against an isolated Oracle vault."""
import fcntl
import hashlib
from importlib.machinery import SourceFileLoader
import os
from pathlib import Path
import pty
import select
import struct
import sys
import tempfile
import termios
import time

installed = '/usr/local/libexec/fhb-private-vault-notes'
notes = SourceFileLoader('private_vault_notes', installed).load_module()
template = (notes.OPERATIONS / 'Templates/Handoff intake template.md').read_bytes()
os.umask(0o077)


def until(fd, part, timeout=15):
    pending = b''
    end = time.monotonic() + timeout
    while part not in pending:
        if time.monotonic() > end:
            raise AssertionError('Editor did not reach the expected screen: ' + repr(part))
        if select.select([fd], [], [], 0.3)[0]:
            pending += os.read(fd, 65536)
    return pending


def change(fd, added):
    until(fd, b'nano')
    os.write(fd, b'\x1b/')
    time.sleep(.1)
    os.write(fd, b'\n' + added)
    time.sleep(.15)
    os.write(fd, b'\x0f')
    time.sleep(.2)
    os.write(fd, b'\r')
    time.sleep(.2)
    os.write(fd, b'\x18')
    returned = until(fd, b'Choose:')
    assert b'Saved and verified' in returned


with tempfile.TemporaryDirectory() as tmp:
    vault = Path(tmp) / 'FHB Operations'
    for folder in ('Templates','Inbox','Reports'):
        (vault/folder).mkdir(parents=True)
    (vault/'Templates/Handoff intake template.md').write_bytes(template)
    raw = b'<!-- fhb-generated fixture -->\n# Fixture report\nInitial content\n'
    (vault/'Reports/Fixture report.md').write_bytes(raw)
    pid, fd = pty.fork()
    if pid == 0:
        os.environ['TERM']='xterm-256color'
        try:
            notes.menu(vault)
            os._exit(0)
        except BaseException:
            os._exit(1)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', 35, 120, 0, 0))
    try:
        until(fd,b'Choose:')
        os.write(fd,b'1\n')
        until(fd,b'Title,')
        os.write(fd,b'Isolated test\n')
        change(fd,b'Fixture handoff evidence')
        handoff, = (vault/'Inbox/Handoffs').glob('*.md')
        assert handoff.read_bytes().startswith(b'---\nstatus: open') and b'Fixture handoff evidence' in handoff.read_bytes()
        os.write(fd,b'3\n')
        until(fd,b'Number to open')
        os.write(fd,b'1\n')
        change(fd,b'Fixture personal annotation')
        os.write(fd,b'0\n')
        status = os.waitpid(pid,0)[1]
        assert status==0
        pid=0
        annotations = vault/'Inbox/Report annotations'
        edit, = annotations.glob('*.md')
        assert b'Fixture personal annotation' in edit.read_bytes()
        assert (vault/'Reports/Fixture report.md').read_bytes()==raw
        assert (annotations/'Original report versions'/(hashlib.sha256(raw).hexdigest()+'.md')).read_bytes()==raw
        before = handoff.read_bytes()
        notes.persist(vault,handoff,before,before+b'changed by first session\n')
        recovered=notes.persist(vault,handoff,before,before+b'changed simultaneously\n')
        assert recovered.parent.name=='Recovered private drafts'
        assert next((vault/'Inbox/Note history/Handoffs').glob('*.md')).read_bytes()==before
        assert recovered.read_bytes().endswith(b'changed simultaneously\n')
        assert handoff.read_bytes().endswith(b'changed by first session\n')
        print('Real keyboard saves verified for a native handoff and report annotation. Generated original, source hash, edit history and concurrent drafts verified.')
    finally:
        os.close(fd)
        if pid:
            try: os.kill(pid, 15)
            except ProcessLookupError: pass
            try: os.waitpid(pid,0)
            except ChildProcessError: pass
