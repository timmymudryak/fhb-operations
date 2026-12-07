"""Verify the installed Oracle PPC program against the immutable Git release manifest."""
import hashlib
import json
from pathlib import Path
import re
import stat

PROGRAMS=("ppc_highlevel.py","ppc_decisions.py","ppc_nightly.py","ppc_outcomes.py","ppc_owner.py","ppc_workflow_audit.json","ppc_prior.py","ppc_release.py")
def runtime_receipt():
    root=Path(__file__).resolve().parent
    release=root/"ppc-release.json"
    mode=release.lstat()
    if not stat.S_ISREG(mode.st_mode) or mode.st_uid!=0 or mode.st_mode&0o022:
        raise ValueError("Oracle release manifest ownership changed")
    recorded=json.loads(release.read_bytes())
    actual={n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in PROGRAMS}
    if not re.fullmatch(r"[a-f0-9]{40}",recorded.get("commit","")) or recorded.get("files")!=actual:
        raise ValueError("Oracle PPC files differ from the attested Git revision")
    return recorded
