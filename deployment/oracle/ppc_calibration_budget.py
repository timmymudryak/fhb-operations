"""Run a fixed shared calibration budget operation as the unprivileged Oracle service."""
import json
import os
from pathlib import Path
import pwd
import sqlite3
import sys

if __name__=='__main__':
    if not sys.flags.isolated or os.getuid()!=pwd.getpwnam('fhb').pw_uid or os.getgroups():
        sys.exit(2)
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import ppc_openai_review as api
    operations={'cached':api.cached,'bound':api.bound_ledger,'reserve':api.reserve,'reject':api.reject,'persist':api.persist_success,'unaccepted':api.persist_unaccepted,
                'verify':lambda ledger,review,context:api.verify_provider_receipt(review,context,ledger)}
    try:
        args=json.loads(sys.stdin.buffer.read(32*1024))
        fn=operations[sys.argv[1]]
        value=fn(api.LEDGER,*args)
        print(json.dumps(['ok',value]))
    except (KeyError,TypeError,IndexError,ValueError,sqlite3.Error,OSError) as exc:
        print(json.dumps(['error',api.safe_reason(exc,'budget_ledger_unavailable')]))
