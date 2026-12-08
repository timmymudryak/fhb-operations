"""Verify the installed Oracle PPC program against the immutable Git release manifest."""
import hashlib
import json
from pathlib import Path
import re
import stat

PROGRAMS=("field_evidence.py","ppc_nightly_receipt.py","ppc_opportunity.py","ppc_opportunity_calibration.py","ppc_highlevel.py","ppc_decisions.py","ppc_nightly.py","ppc_outcomes.py","ppc_owner.py","ppc_workflow_audit.json","ppc_prior.py","ppc_release.py","ppc_seller_reader.py","ppc_semantic_review.py","ppc_openai_review.py","ppc_release_evidence.py","ppc_budget_snapshot.py","ppc_calibration.py","ppc_calibration_cases.py","ppc_calibration_budget.py","ppc_provider_health.py")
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


def manifest_from_checkout():
    import subprocess
    source=Path(__file__).resolve().parent
    root=source.parents[1]
    commit=subprocess.check_output(["git","-C",root,"rev-parse","HEAD"],text=True).strip()
    hashes={}
    for name in PROGRAMS:
        committed=subprocess.check_output(["git","-C",root,"show",f"{commit}:deployment/oracle/{name}"])
        if (source/name).read_bytes()!=committed:
            raise ValueError(f"Uncommitted PPC change in {name}")
        hashes[name]=hashlib.sha256(committed).hexdigest()
    return {"commit":commit,"files":hashes}


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--manifest",type=Path,required=True)
    out=parser.parse_args().manifest
    with out.open("x") as dest:
        json.dump(manifest_from_checkout(),dest,sort_keys=True)
