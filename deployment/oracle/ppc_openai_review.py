"""Disabled-by-default advisory review through FHB's separately authorized OpenAI API project."""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import sqlite3
import stat

from ppc_semantic_review import MAX_REPLY, MAX_REQUEST, STAGES, SYSTEM, UNRESOLVED, evaluate, known_reason, prepare, result

CREDENTIALS = Path('/run/credentials/fhb-ppc-nightly.service')
KEY = CREDENTIALS / 'ppc-openai-project'
POLICY = CREDENTIALS / 'ppc-openai-enrollment'
LEDGER = Path('/srv/fhb/system/runtime-state/cloud-jobs/ppc-grading/openai-budget.sqlite')
MODEL = 'gpt-6.1-terra'
OUTPUT_LIMIT = 1024
# Conservative planning allowances, in USD per one million tokens. Billing is provider-side.
INPUT_RATE = 4
OUTPUT_RATE = 10
MASK = '[private detail]'
IDENTIFIER = re.compile(r'https?://[^\s<>]+|[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\w)(?:\+?1[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]?\d{3}[ .-]?\d{4}(?!\w)|(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)', re.I)
POLICY_FIELDS = {'schema','enabled','provider','model','project','allow_private_transcript_text',
                 'daily_limit_cents','max_daily_calls','expires_utc','ledger_id'}


def private_bytes(path, limit):
    # Open the file itself without following links, then verify the opened object.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK),'rb') as stream:
        meta = os.fstat(stream.fileno())
        if (not stat.S_ISREG(meta.st_mode) or meta.st_uid not in {0, os.geteuid()} or
                meta.st_mode & 0o077 or meta.st_size > limit):
            raise ValueError('invalid_enrollment')
        data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError('invalid_enrollment')
        return data


def checked_policy(policy):
    now = datetime.now(timezone.utc)
    if (not isinstance(policy,dict) or set(policy) != POLICY_FIELDS or type(policy['schema']) is not int
            or policy['schema'] != 1 or policy['enabled'] is not True or policy['provider'] != 'openai-api'
            or policy['allow_private_transcript_text'] is not True or policy['model'] != MODEL
            or not re.fullmatch(r'proj_[A-Za-z0-9_-]{6,128}',policy['project'])
            or not re.fullmatch(r'[0-9a-f]{32}',policy['ledger_id'])
            or type(policy['daily_limit_cents']) is not int or not 1 <= policy['daily_limit_cents'] <= 100
            or type(policy['max_daily_calls']) is not int or not 1 <= policy['max_daily_calls'] <= 4):
        raise ValueError('invalid_enrollment')
    expires = datetime.fromisoformat(policy['expires_utc'].replace('Z','+00:00'))
    if expires.tzinfo is None or expires.utcoffset().total_seconds()!=0 or not 0 < (expires-now).total_seconds() <= 31*86400:
        raise ValueError('expired_enrollment')
    return policy


def project_key(path):
    try:
        secret = private_bytes(path,4096).decode('ascii').strip()
    except FileNotFoundError:
        raise ValueError('project_key_missing') from None
    if not re.fullmatch(r'sk-proj-[A-Za-z0-9_-]{20,4000}',secret):
        raise ValueError('project_key_invalid')
    return secret


def object_schema(properties):
    return {'type':'object','properties':properties,'required':list(properties),'additionalProperties':False}


def request_body(turns):
    lookup, events = {}, {}
    for turn in turns:
        key = turn['kind'], turn['id']
        if key not in events:
            alias = 'E'+str(len(events)+1)
            events[key] = {'ref':alias,'kind':turn['kind'],'at':turn['at'],'turns':[]}
            lookup[alias] = key
        event = events[key]
        event['turns'].append([turn['turn'],turn['speaker'],IDENTIFIER.sub(MASK,turn['text'])])
    citation = object_schema({'ref':{'type':'string'},'at':{'type':'string'},'turn':{'type':'integer'},
                              'speaker':{'type':'string','enum':['rep','seller','human_note']},'quote':{'type':'string'}})
    schema = object_schema({'status':{'type':'string','enum':['proposal','unresolved']},
                            'reason':{'type':'string','enum':['supported',*sorted(UNRESOLVED)]},
                            'suggested_stage':{'type':['string','null'],'enum':[*STAGES,None]},
                            'citations':{'type':'array','items':citation,'minItems':1,'maxItems':5}})
    prompt = SYSTEM.replace('kind, id, at, turn, speaker and quote','ref, at, turn, speaker and quote')
    packet = {'allowed_stages':STAGES, 'unresolved_reasons':sorted(UNRESOLVED),
              'turn_format':['turn','speaker','text'],'events':list(events.values())}
    content = {'model':MODEL,'instructions':prompt,'input':json.dumps(packet,ensure_ascii=False,separators=(',',':')),
               'store':False,'background':False,'tools':[],'tool_choice':'none','service_tier':'default',
               'truncation':'disabled','max_output_tokens':OUTPUT_LIMIT,
               'text':{'format':{'type':'json_schema','name':'ppc_evidence_review','strict':True,'schema':schema}}}
    body=json.dumps(content,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    if len(body)>MAX_REQUEST:
        raise ValueError('source_window_exceeds_budget')
    return body,lookup


def reserve(ledger, policy, ident, request_bytes):
    if (ledger.is_symlink() or not ledger.is_file() or ledger.stat().st_mode & 0o077
            or ledger.stat().st_uid != os.geteuid()):
        raise ValueError('budget_ledger_unavailable')
    # Bill conservatively for up to one token per UTF-8 byte, plus framing and the maximum output.
    estimate = (request_bytes+2048)*INPUT_RATE + OUTPUT_LIMIT*OUTPUT_RATE  # microdollars
    day = datetime.now(timezone.utc).date().isoformat()
    with closing(sqlite3.connect(ledger.resolve().as_uri()+'?mode=rw',uri=True,timeout=5)) as db:
        db.execute('PRAGMA synchronous=FULL')
        with db:
            db.execute('BEGIN IMMEDIATE')
            binding = db.execute('SELECT id FROM enrollment').fetchall()
            if binding != [(policy['ledger_id'],)]:
                raise ValueError('budget_ledger_unavailable')
            if db.execute('SELECT 1 FROM sends WHERE request_hash=?',(ident,)).fetchone():
                raise ValueError('already_reserved')
            count,spent = db.execute('SELECT count(*),coalesce(sum(micro_usd),0) FROM sends WHERE day=?',(day,)).fetchone()
            if count >= policy['max_daily_calls'] or spent+estimate > policy['daily_limit_cents']*10000:
                raise ValueError('daily_budget_exhausted')
            db.execute('INSERT INTO sends VALUES(?,?,?)',(ident,day,estimate))


def send(body, key, project):
    conn = http.client.HTTPSConnection('api.openai.com',443,timeout=25)
    try:
        conn.request('POST','/v1/responses',body,{'Content-Type':'application/json',
                     'Authorization':'Bearer '+key,'OpenAI-Project':project})
        reply=conn.getresponse()
        if reply.status!=200:
            raise ValueError('provider_request_failed')
        data=reply.read(MAX_REPLY+1)
        if len(data)>MAX_REPLY:
            raise ValueError('model_response_too_large')
        return json.loads(data)
    finally:
        conn.close()


def provider_answer(reply, lookup):
    if (reply.get('status')!='completed' or reply.get('model')!=MODEL or reply.get('error') or
            reply.get('incomplete_details') or not isinstance(reply.get('output'),list)):
        raise ValueError('invalid_provider_response')
    messages=[]
    for item in reply['output']:
        if item.get('type')=='reasoning':
            continue
        if item.get('type')!='message' or item.get('role')!='assistant' or item.get('status')!='completed':
            raise ValueError('invalid_provider_response')
        messages.append(item)
    if len(messages)!=1 or len(messages[0]['content'])!=1 or messages[0]['content'][0].get('type')!='output_text':
        raise ValueError('invalid_provider_response')
    answer=json.loads(messages[0]['content'][0]['text'])
    for citation in answer['citations']:
        if set(citation)!={'ref','at','turn','speaker','quote'} or MASK in citation['quote']:
            raise ValueError('invalid_model_evidence')
        citation['kind'],citation['id'] = lookup[citation.pop('ref')]
    return answer


class OpenAISemanticReviewer:
    """No credential access or network work until a fresh, separate enrollment is present."""
    def __init__(self,policy_path=POLICY,key_path=KEY,ledger=LEDGER):
        self.policy_path,self.key_path,self.ledger=policy_path,key_path,ledger

    @classmethod
    def from_enrollment(cls):
        return cls()

    def review(self,lead_id,streams,since,*,verified_refs=None):
        try:
            try:
                policy = checked_policy(json.loads(private_bytes(self.policy_path,4096)))
            except FileNotFoundError:
                return result('coverage_gap','not_enrolled')
            turns,originals,times=prepare(lead_id,streams,since,verified_refs)
            body,lookup=request_body(turns)
            key=project_key(self.key_path)
            # Bind retries to the native sources as well as the approved project and request.
            ident=hashlib.sha256(body+json.dumps([policy['project'],lead_id,sorted(originals.items())],
                                                 separators=(',',':')).encode()).hexdigest()
            reserve(self.ledger,policy,ident,len(body))
        except sqlite3.Error:
            return result('coverage_gap','budget_ledger_unavailable')
        except (ValueError,OSError,TypeError,KeyError,AttributeError) as exc:
            return result('coverage_gap',safe_reason(exc,'invalid_enrollment_or_source'))
        try:
            answer=provider_answer(send(body,key,policy['project']),lookup)
            return evaluate(answer,turns,originals,times)
        except (OSError,http.client.HTTPException):
            return result('coverage_gap','provider_unavailable')
        except (ValueError,TypeError,KeyError,AttributeError,IndexError) as exc:
            return result('coverage_gap',safe_reason(exc,'invalid_provider_response'))


def safe_reason(error, fallback):
    external = {'invalid_enrollment','expired_enrollment','project_key_missing','project_key_invalid',
                'budget_ledger_unavailable','already_reserved','daily_budget_exhausted','provider_request_failed',
                'invalid_provider_response'}
    reason=str(error)
    return reason if reason in external else known_reason(error, fallback)
