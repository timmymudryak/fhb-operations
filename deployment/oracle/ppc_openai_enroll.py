"""On-host preparation for a separately authorized project key and explicit PPC enrollment."""
import argparse
from contextlib import closing
import getpass
import json
import os
from pathlib import Path
import warnings
import re
import secrets
import sqlite3
import sys

from ppc_openai_review import LEDGER, MODEL, checked_policy, project_key
from private_vault_notes import write_private


STORE = Path('/etc/credstore')
KEY = STORE / 'ppc-openai-project'
POLICY = STORE / 'ppc-openai-enrollment'


def store_key(key_path=KEY):
    """One-time private entry of a project key supplied by FHB. Never creates a provider key."""
    if not sys.stdin.isatty() or key_path.exists() or key_path.is_symlink():
        raise ValueError('Use an enrolled private terminal and an empty key location.')
    with warnings.catch_warnings():
        warnings.simplefilter('error',getpass.GetPassWarning)
        value=getpass.getpass('Existing restricted OpenAI project key (hidden): ')
    if not re.fullmatch(r'sk-proj-[A-Za-z0-9_-]{20,4000}',value):
        raise ValueError('A restricted project key is required.')
    write_private(key_path,value.encode('ascii')+b'\n')
    project_key(key_path)


def initialize_ledger(ledger):
    if ledger.is_symlink():
        raise ValueError('The budget ledger must be a private regular file.')
    if not ledger.exists():
        fd=os.open(ledger,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        os.close(fd)
    if ledger.stat().st_mode & 0o077 or ledger.stat().st_uid != os.geteuid():
        raise ValueError('Budget ledger permissions are invalid.')
    with closing(sqlite3.connect(ledger.resolve().as_uri()+'?mode=rw',uri=True)) as db:
        with db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS enrollment(id TEXT PRIMARY KEY)')
            db.execute('CREATE TABLE IF NOT EXISTS sends(request_hash TEXT PRIMARY KEY, day TEXT NOT NULL, micro_usd INTEGER NOT NULL)')
            binding=db.execute('SELECT id FROM enrollment').fetchall()
            if not binding:
                ident=secrets.token_hex(16)
                db.execute('INSERT INTO enrollment VALUES(?)',(ident,))
                return ident
            if len(binding)!=1:
                raise ValueError('A single budget identity is required.')
            return binding[0][0]


def enroll(project, max_daily_calls, daily_limit_cents, expires_utc, ledger_id, *, monthly_limit_cents, policy_path=POLICY, key_path=KEY):
    if policy_path.exists() or policy_path.is_symlink():
        raise ValueError('Disable the previous enrollment before replacing it. Retain the budget ledger.')
    parents = [key_path.parent,policy_path.parent]
    if any(p.is_symlink() or not p.is_dir() or p.stat().st_mode & 0o022 for p in parents):
        raise ValueError('Expected existing private, non-writable-by-others host directories.')
    project_key(key_path)
    policy={'schema':2,'enabled':True,'provider':'openai-api','model':MODEL,'project':project,
            'allow_private_transcript_text':True,'max_daily_calls':max_daily_calls,'daily_limit_cents':daily_limit_cents,'monthly_limit_cents':monthly_limit_cents,
            'expires_utc':expires_utc,'ledger_id':ledger_id}
    checked_policy(policy)
    write_private(policy_path,(json.dumps(policy,sort_keys=True)+'\n').encode())


def main():
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    sub=ap.add_subparsers(dest='action',required=True)
    sub.add_parser('prepare-budget',help='Run as the grading service identity. Creates or reuses its private budget ledger.')
    sub.add_parser('store-key',help='Local terminal entry only. A saved key alone enables no calls.')
    enable=sub.add_parser('enroll',help='Use only after the owner explicitly approves this disclosure and budget.')
    enable.add_argument('--project',required=True)
    enable.add_argument('--ledger-id',required=True)
    enable.add_argument('--max-daily-calls',type=int)
    enable.add_argument('--daily-limit-cents',type=int,required=True)
    enable.add_argument('--monthly-limit-cents',type=int,required=True)
    enable.add_argument('--expires-utc')
    enable.add_argument('--authorize-private-transcript-text',action='store_true',required=True)
    opts=ap.parse_args()
    if opts.action=='prepare-budget':
        import pwd
        if os.geteuid()!=pwd.getpwnam('fhb').pw_uid:
            raise ValueError('Initialize the budget as the grading service user.')
        print(initialize_ledger(LEDGER))
        return
    if os.geteuid()!=0:
        raise ValueError('The protected credential store is set up by the Oracle administrator.')
    STORE.mkdir(mode=0o700,exist_ok=True)
    if STORE.is_symlink() or STORE.stat().st_uid!=0 or STORE.stat().st_mode & 0o022:
        raise ValueError('Root-owned private credential directory is required.')
    if opts.action=='store-key':
        store_key()
        print('Private project key saved. Enrollment is separate.')
    else:
        enroll(opts.project,opts.max_daily_calls,opts.daily_limit_cents,opts.expires_utc,opts.ledger_id,monthly_limit_cents=opts.monthly_limit_cents)
        print('Explicit provider policy saved. No API request was made.')


if __name__=='__main__':
    try:
        main()
    except (ValueError,OSError,EOFError,sqlite3.Error,getpass.GetPassWarning):
        sys.exit('Enrollment was not completed. Check the private file, project, expiry and budget inputs.')
