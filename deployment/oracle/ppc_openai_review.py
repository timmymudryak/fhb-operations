"""Disabled-by-default advisory review through FHB's separately authorized OpenAI API project."""
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import sqlite3
import stat

from ppc_semantic_review import MAX_REPLY, STAGES, SYSTEM, UNRESOLVED, evaluate, known_reason, prepare, result

CREDENTIALS = Path('/run/credentials/fhb-ppc-nightly.service')
KEY = CREDENTIALS / 'ppc-openai-project'
POLICY = CREDENTIALS / 'ppc-openai-enrollment'
LEDGER = Path('/srv/fhb/system/runtime-state/cloud-jobs/ppc-grading/openai-budget.sqlite')
MODEL = 'gpt-6.1-terra'
OUTPUT_LIMIT = 2048
MAX_REQUEST = 96 * 1024
# Conservative planning allowances, in USD per one million tokens. Billing is provider-side.
INPUT_RATE = 4
OUTPUT_RATE = 10
MASK = '[private detail]'
IDENTIFIER = re.compile(r'https?://[^\s<>]+|[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\w)(?:\+?1[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]?\d{3}[ .-]?\d{4}(?!\w)|(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)', re.I)
POLICY_FIELDS = {'schema','enabled','provider','model','project','allow_private_transcript_text',
                 'daily_limit_cents','monthly_limit_cents','max_daily_calls','expires_utc','ledger_id'}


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
            or policy['schema'] != 2 or policy['enabled'] is not True or policy['provider'] != 'openai-api'
            or policy['allow_private_transcript_text'] is not True or policy['model'] != MODEL
            or not re.fullmatch(r'proj_[A-Za-z0-9_-]{6,128}',policy['project'])
            or not re.fullmatch(r'[0-9a-f]{32}',policy['ledger_id'])
            or (policy['max_daily_calls'] is not None and
                (type(policy['max_daily_calls']) is not int or policy['max_daily_calls'] <= 0))
            or any(type(policy[k]) is not int or policy[k] <= 0 for k in ('daily_limit_cents','monthly_limit_cents'))):
        raise ValueError('invalid_enrollment')
    if policy['expires_utc'] is not None:
        expires = datetime.fromisoformat(policy['expires_utc'].replace('Z','+00:00'))
        if expires.tzinfo is None or expires.utcoffset().total_seconds() != 0 or expires <= now:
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


def grading_rubric():
    prompt=SYSTEM.replace('kind, id, at, turn, speaker and quote','ref, at, turn, speaker and quote')
    return prompt + """
FHB's PPC grading rules use Opportunity when the seller is open to selling this property,
including a clear desire to sell later. An affirmative refusal to sell or request to stop
contact qualifies for Not Interested. Choosing to defer a sale or refusing an example price
alone does not establish that refusal. Seller Asking Retail requires a seller's actual retail
price preference, such as choosing a retail listing over an investor price. Listed requires
evidence of an active listing. Offer Made - Cold requires a real delivered FHB offer with
evidence it was rejected or is cold. Only a dated, attributable human note may document that
delivery without a new call. Cite that note where used. Never count discussed illustrations,
the seller's demand, another buyer's offer or a proposal awaiting delivery. A quoted outside
sale cannot establish an FHB contract. When labels conflict with the words (carrier audio,
voicemail or rep introduction attributed to seller), abstain. Do not invent a grade from
dates or records that were not supplied. Never assume that the buyer, property or purpose
of an offer stayed the same throughout a call."""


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
    prompt = grading_rubric()
    packet = {'allowed_stages':STAGES, 'unresolved_reasons':sorted(UNRESOLVED),
              'turn_format':['turn','speaker','text'],'events':list(events.values())}
    content = {'model':MODEL,'instructions':prompt,'input':json.dumps(packet,ensure_ascii=False,separators=(',',':')),
               'store':False,'background':False,'tools':[],'tool_choice':'none','service_tier':'default',
               'truncation':'disabled','reasoning':{'effort':'low'},'max_output_tokens':OUTPUT_LIMIT,
               'text':{'format':{'type':'json_schema','name':'ppc_evidence_review','strict':True,'schema':schema}}}
    body=json.dumps(content,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    if len(body)>MAX_REQUEST:
        raise ValueError('source_window_exceeds_budget')
    return body,lookup


def delegate_ledger(ledger):
    return os.geteuid()==0 and ledger==LEDGER


def service_ledger(operation,*args):
    # A calibration root process handles the HTTPS response. Open the service-owned
    # SQLite database only in a fresh unprivileged process without its parent's key.
    import subprocess
    import sys
    helper=Path(__file__).resolve().with_name('ppc_calibration_budget.py')
    try:
        proc=subprocess.run([sys.executable,'-I','-B',str(helper),operation],
                            input=json.dumps(args),text=True,capture_output=True,timeout=15,
                            user='fhb',group='fhb',extra_groups=[],cwd='/',env={'PATH':'/usr/bin:/bin'})
        if proc.returncode!=0:
            raise ValueError('budget_ledger_unavailable')
        status,value=json.loads(proc.stdout)
        if status!='ok':
            raise ValueError(safe_reason(ValueError(value),'budget_ledger_unavailable'))
        return value
    except (subprocess.SubprocessError,OSError,KeyError,json.JSONDecodeError):
        raise ValueError('budget_ledger_unavailable') from None


def bound_ledger(ledger, ledger_id):
    if delegate_ledger(ledger):
        return service_ledger('bound',ledger_id)
    if ledger.is_symlink() or not ledger.is_file() or ledger.stat().st_mode & 0o077 or ledger.stat().st_uid!=os.geteuid():
        return False
    with closing(sqlite3.connect(ledger.resolve().as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
        return db.execute('SELECT id FROM enrollment').fetchall()==[(ledger_id,)]


REJECTED = {400:"provider_invalid_request",401:"provider_authentication_rejected",403:"provider_permission_rejected",
            404:"provider_model_unavailable",422:"provider_invalid_request",429:"provider_rate_limited"}
REJECTION_HOLDS=set(REJECTED.values())|{"provider_quota_unavailable"}


class DefiniteRejection(ValueError):
    """The official endpoint rejected the request before creating a response."""


def rejected_response(reply):
    reason=REJECTED[reply.status]
    details={"status":reply.status}
    try:
        error=(json.loads(reply.read(16384)).get("error") or {})
    except (TypeError,AttributeError,ValueError):
        error={}
    message=str(error.get("message",""))[:3000].lower() if isinstance(error,dict) else ""
    code=str(error.get("code") or error.get("type") or "") if isinstance(error,dict) else ""
    if re.fullmatch(r"[a-z][a-z_]{1,43}",code) and not code.startswith(("sk_","proj_","org_")):
        details["error_category"]=code
    identifier=str(reply.getheader("x-request-id") or "")
    if re.fullmatch(r"(?:req[_-][A-Za-z0-9_-]{4,100}|[a-f0-9]{32})",identifier):
        details["request_id"]=identifier
    if reply.status==429 and (code in {"credit_balance_exhausted","insufficient_quota","billing_not_active","billing_hard_limit_reached"}
                              or re.search(r"exceeded your current quota|check your plan and billing|insufficient (?:prepaid )?credits?|no (?:available |active )?(?:prepaid )?(?:credits?|balance)|billing (?:is )?(?:inactive|not active)|credit balance",message)):
        reason="provider_quota_unavailable"
    for name in ("retry-after","x-ratelimit-limit-tokens","x-ratelimit-remaining-tokens","x-ratelimit-limit-requests","x-ratelimit-remaining-requests"):
        value=str(reply.getheader(name) or "")
        if re.fullmatch(r"[0-9]{1,9}(?:[.][0-9]{1,3})?",value):
            details[name]=float(value)
    for key in ("requested","limit"):
        m=re.search(r"\b"+key+r"[: ]+([0-9,]{1,10})\b",message)
        if m:
            value=m[1].replace(",","")
            if value.isdigit():details[key]=int(value)
    err=DefiniteRejection(reason)
    err.details=details
    return err


def reject(ledger, ledger_id, ident, reason, details=None):
    if reason not in REJECTION_HOLDS:
        raise ValueError("unknown_rejection")
    if delegate_ledger(ledger):
        return service_ledger("reject",ledger_id,ident,reason,details)
    if not bound_ledger(ledger,ledger_id):
        raise ValueError("budget_ledger_unavailable")
    now=int(datetime.now(timezone.utc).timestamp())
    details=details or {}
    fallback=60 if reason=="provider_rate_limited" else 3600 if reason=="provider_quota_unavailable" else 1800
    duration=max(15,min(86400,int(details.get("retry-after",fallback))+1))
    with closing(sqlite3.connect(ledger.resolve().as_uri()+"?mode=rw",uri=True,timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("DELETE FROM sends WHERE request_hash=?",(ident,)).rowcount!=1:
            raise ValueError("budget_ledger_unavailable")
        db.execute("CREATE TABLE IF NOT EXISTS rejections(proof TEXT, reason TEXT, at INTEGER, retry_after INTEGER)")
        if reason=="provider_quota_unavailable":
            previous=db.execute("SELECT count(*) FROM rejections WHERE reason=? AND at>?",(reason,now-7*86400)).fetchone()[0]
            duration=max(duration,(6,12,24)[min(previous,2)]*3600)
        db.execute("INSERT INTO rejections VALUES(?,?,?,?)",(ident,reason,now,now+duration))
        db.execute("CREATE TABLE IF NOT EXISTS rejection_details(proof TEXT, at INTEGER, diagnostics TEXT)")
        db.execute("INSERT INTO rejection_details VALUES(?,?,?)",(ident,now,json.dumps(details,sort_keys=True)))


def reserve(ledger, policy, ident, request_bytes):
    if delegate_ledger(ledger):
        return service_ledger('reserve',policy,ident,request_bytes)
    if (ledger.is_symlink() or not ledger.is_file() or ledger.stat().st_mode & 0o077
            or ledger.stat().st_uid!=os.geteuid()):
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
            if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='rejections'").fetchone():
                # Prior builds used a fixed one-hour wait for 429 without observing
                # the retry header. Retest those original unbilled attempts after a minute.
                db.execute("CREATE TABLE IF NOT EXISTS rejection_details(proof TEXT, at INTEGER, diagnostics TEXT)")
                confirmed=db.execute("SELECT proof,at,diagnostics FROM rejection_details WHERE proof IN "
                                     "(SELECT proof FROM rejections WHERE reason='provider_rate_limited')").fetchall()
                for prior_hash,at,detail in confirmed:
                    if json.loads(detail).get("error_category")=="credit_balance_exhausted":
                        db.execute("UPDATE rejections SET reason='provider_quota_unavailable',retry_after=max(retry_after,at+21600) "
                                   "WHERE proof=? AND at=?",(prior_hash,at))
                db.execute("UPDATE rejections SET retry_after=at+61 WHERE reason='provider_rate_limited' "
                           "AND retry_after>at+61 AND NOT EXISTS(SELECT 1 FROM rejection_details AS d "
                           "WHERE d.proof=rejections.proof AND d.at=rejections.at)")
                limit=db.execute("SELECT reason FROM rejections WHERE retry_after>? ORDER BY at DESC LIMIT 1",
                                 (int(datetime.now(timezone.utc).timestamp()),)).fetchone()
                if limit:raise ValueError(limit[0])
            if db.execute('SELECT 1 FROM sends WHERE request_hash=?',(ident,)).fetchone():
                raise ValueError('already_reserved')
            count,spent = db.execute('SELECT count(*),coalesce(sum(micro_usd),0) FROM sends WHERE day=?',(day,)).fetchone()
            month_spent=db.execute('SELECT coalesce(sum(micro_usd),0) FROM sends WHERE day>=? AND day<=?',
                                  (day[:7]+'-01',day)).fetchone()[0]
            if month_spent+estimate > policy['monthly_limit_cents']*10000:
                raise ValueError('monthly_budget_exhausted')
            if ((policy['max_daily_calls'] is not None and count >= policy['max_daily_calls']) or
                    spent+estimate > policy['daily_limit_cents']*10000):
                raise ValueError('daily_budget_exhausted')
            db.execute('INSERT INTO sends VALUES(?,?,?)',(ident,day,estimate))


def canonical(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def context_for(policy):
    return {'provider':policy['provider'],'model':policy['model'],'project':policy['project'],
            'ledger_id':policy['ledger_id'],'policy_sha256':canonical(policy)}


@dataclass(frozen=True)
class TransportResponse:
    payload: dict
    request_id: str
    response_hash: str
    received_at: str


def persist_success(ledger, receipt, review):
    if delegate_ledger(ledger):
        return service_ledger('persist',receipt,review)
    with closing(sqlite3.connect(ledger.resolve().as_uri()+'?mode=rw',uri=True,timeout=5)) as db:
        db.execute('PRAGMA synchronous=FULL')
        with db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM sends WHERE request_hash=?',(receipt['scope_sha256'],)).fetchone():
                raise ValueError('budget_ledger_unavailable')
            db.execute('CREATE TABLE IF NOT EXISTS successful(request_hash TEXT PRIMARY KEY, receipt_sha256 TEXT NOT NULL, review_json TEXT NOT NULL)')
            db.execute('INSERT INTO successful VALUES(?,?,?)',(receipt['scope_sha256'],canonical(receipt),
                       json.dumps({**review,'provider_receipt':receipt},separators=(',',':'))))


def cached(ledger, ident, context):
    try:
        with closing(sqlite3.connect(ledger.resolve().as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
            if not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='successful'").fetchone():
                return None
            value=db.execute('SELECT review_json FROM successful WHERE request_hash=?',(ident,)).fetchone()
        if value:
            saved=json.loads(value[0])
            if verify_provider_receipt(saved,context,ledger):
                return saved
    except (ValueError,TypeError,KeyError,OSError,sqlite3.Error):
        pass
    return None


def verify_provider_receipt(review, context, ledger=LEDGER):
    try:
        if delegate_ledger(ledger):
            return service_ledger('verify',review,context)
        record=review['provider_receipt']
        bare={k:review[k] for k in ('status','reason','suggested_stage','citations')}
        if not context or any(record[k]!=v for k,v in context.items()) or record['analysis_sha256']!=canonical(bare):
            return False
        if (not re.fullmatch(r'resp_[A-Za-z0-9_-]+',record['response_id'])
                or not re.fullmatch(r'req[_-][A-Za-z0-9_-]+',record['http_request_id'])
                or not all(re.fullmatch('[0-9a-f]{64}',record[k]) for k in
                           ('request_sha256','scope_sha256','response_sha256','analysis_sha256'))):
            return False
        if ledger.is_symlink() or not ledger.is_file() or ledger.stat().st_mode & 0o077:
            return False
        with closing(sqlite3.connect(ledger.resolve().as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
            hit=db.execute('SELECT 1 FROM successful JOIN sends USING(request_hash) JOIN enrollment ON id=? '
                           'WHERE request_hash=? AND receipt_sha256=?',
                           (context['ledger_id'],record['scope_sha256'],canonical(record))).fetchone()
            return hit is not None
    except (KeyError,TypeError,ValueError,sqlite3.Error,OSError,AttributeError):
        return False


def send(body, key, project):
    conn = http.client.HTTPSConnection('api.openai.com',443,timeout=25)
    try:
        conn.request('POST','/v1/responses',body,{'Content-Type':'application/json',
                     'Authorization':'Bearer '+key,'OpenAI-Project':project,'User-Agent':'FHB-Oracle-PPC/1.0'})
        reply=conn.getresponse()
        if reply.status in REJECTED:
            raise rejected_response(reply)
        if reply.status!=200:
            raise ValueError('provider_request_failed')
        data=reply.read(MAX_REPLY+1)
        if len(data)>MAX_REPLY:
            raise ValueError('model_response_too_large')
        request_id=reply.getheader('x-request-id','')
        if not re.fullmatch(r'req[_-][A-Za-z0-9_-]+',request_id):
            raise ValueError('invalid_provider_response')
        obj=json.loads(data)
        if not isinstance(obj,dict) or not re.fullmatch(r'resp_[A-Za-z0-9_-]+',obj.get('id','')):
            raise ValueError('invalid_provider_response')
        return TransportResponse(obj,request_id,hashlib.sha256(data).hexdigest(),datetime.now(timezone.utc).isoformat())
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

    def release_context(self):
        try:
            policy=checked_policy(json.loads(private_bytes(self.policy_path,4096)))
            project_key(self.key_path)
            if not bound_ledger(self.ledger,policy['ledger_id']):
                return None
            return context_for(policy)
        except (OSError,KeyError,TypeError,ValueError,AttributeError,sqlite3.Error):
            return None

    def review(self,lead_id,streams,since,*,verified_refs=None,calibration_scope=None):
        try:
            try:
                policy = checked_policy(json.loads(private_bytes(self.policy_path,4096)))
            except FileNotFoundError:
                return result('coverage_gap','not_enrolled')
            turns,originals,times=prepare(lead_id,streams,since,verified_refs,max_bytes=MAX_REQUEST)
            body,lookup=request_body(turns)
            key=project_key(self.key_path)
            # Bind retries to the native sources as well as the approved project and request.
            ident=hashlib.sha256(body+json.dumps([policy['project'],lead_id,sorted(originals.items())],
                                                 separators=(',',':')).encode()).hexdigest()
            if calibration_scope is not None:
                if os.geteuid()!=0 or not re.fullmatch(r'[0-9a-f]{64}',calibration_scope):
                    raise ValueError('invalid_enrollment')
                ident=canonical(['calibration',ident,calibration_scope])
            previous=None if calibration_scope is not None else cached(self.ledger,ident,context_for(policy))
            if previous is not None:
                return previous
            reserve(self.ledger,policy,ident,len(body))
        except sqlite3.Error:
            return result('coverage_gap','budget_ledger_unavailable')
        except (ValueError,OSError,TypeError,KeyError,AttributeError) as exc:
            return result('coverage_gap',safe_reason(exc,'invalid_enrollment_or_source'))
        try:
            wire=send(body,key,policy['project'])
            live=isinstance(wire,TransportResponse)
            answer=provider_answer(wire.payload if live else wire,lookup)
            review=evaluate(answer,turns,originals,times)
            if live:
                receipt={**context_for(policy),'response_id':wire.payload['id'],'http_request_id':wire.request_id,
                         'request_sha256':hashlib.sha256(body).hexdigest(),'scope_sha256':ident,
                         'response_sha256':wire.response_hash,'analysis_sha256':canonical(review),'observed_at':wire.received_at}
                usage=wire.payload.get("usage")
                if isinstance(usage,dict) and all(type(usage.get(k)) is int and usage[k]>=0 for k in ("input_tokens","output_tokens")):
                    receipt["usage"]={k:usage[k] for k in ("input_tokens","output_tokens")}
                persist_success(self.ledger,receipt,review)
                review['provider_receipt']=receipt
            return review
        except sqlite3.Error:
            return result('coverage_gap','budget_ledger_unavailable')
        except DefiniteRejection as exc:
            try:reject(self.ledger,policy["ledger_id"],ident,str(exc),getattr(exc,"details",None))
            except (sqlite3.Error,OSError,ValueError):return result('coverage_gap','budget_ledger_unavailable')
            return result('coverage_gap',str(exc))
        except (OSError,http.client.HTTPException):
            return result('coverage_gap','provider_unavailable')
        except (ValueError,TypeError,KeyError,AttributeError,IndexError) as exc:
            return result('coverage_gap',safe_reason(exc,'invalid_provider_response'))


def safe_reason(error, fallback):
    external = {'invalid_enrollment','expired_enrollment','project_key_missing','project_key_invalid',
                'budget_ledger_unavailable','already_reserved','daily_budget_exhausted','monthly_budget_exhausted','provider_request_failed',
                'invalid_provider_response'}
    reason=str(error)
    return reason if reason in external or reason in REJECTION_HOLDS else known_reason(error, fallback)
