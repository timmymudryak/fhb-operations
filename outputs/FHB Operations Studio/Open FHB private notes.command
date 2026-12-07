#!/bin/zsh
set -eu
exec /usr/bin/python3 -B - "$HOME/.ssh/fhb-cloud-desk.json" "$@" <<'PY'
import json
import os
from pathlib import Path
import re
import sys

profile = Path(sys.argv[1])
if profile.is_symlink() or profile.stat().st_mode & 0o077:
    raise SystemExit('Open this from a computer enrolled for the private FHB desk.')
cfg = json.loads(profile.read_bytes())
if not re.fullmatch(r'[A-Za-z0-9.-]+', cfg['host']):
    raise SystemExit('The Oracle desktop profile has an invalid address.')
# The SSH terminal must receive its keyboard from the user, not this launcher.
tty = os.open('/dev/tty', os.O_RDWR)
os.dup2(tty, 0)
os.close(tty)
command = ['ssh', '-tt', '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes', '-o', 'ConnectTimeout=12',
           '-o', 'StrictHostKeyChecking=yes', '-o', 'UserKnownHostsFile=' + cfg['known_hosts'],
           '-i',cfg['key'], 'opc@' + cfg['host'],
           'cd /tmp && sudo -H -u fhb /usr/bin/python3 -B /usr/local/libexec/fhb-private-vault-notes']
if sys.argv[2:] == ['handoff']:
    command[-1] += ' --handoff'
elif sys.argv[2:]:
    raise SystemExit('Unrecognized private notes entry point.')
os.execvp(command[0], command)
PY
