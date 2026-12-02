"""Keep the reviewed #uw evidence on Oracle. Never connect the Slack sender."""
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener
from uuid import UUID

from leo_http import SameOriginOnly, key_from_file

CHANNEL="C0B92TL2H2S"
WORKSPACE="T06GCSTE2UX"
KEY=Path("/srv/fhb/keys/slack-underwriting-read")
TS=re.compile(r"[0-9]{10}\.[0-9]{6}")

def folder():
    return Path(os.environ["FHB_CLOUD_SYSTEM"])/"runtime-state/cloud-jobs/underwriting-slack"

def for_lead(lead_id):
    if not os.environ.get("FHB_CLOUD_SYSTEM"):
        return []
    p=folder();index=p/"index.json"
    if not index.is_file():
        return []
    data=json.loads(index.read_bytes()); ids=data["by_lead"].get(str(UUID(lead_id)),[])
    out=[]
    for ts in ids:
        if not TS.fullmatch(ts):
            raise ValueError("Unexpected thread reference")
        item=data["threads"][ts]
        if item.get("excluded"):
            continue
        row=archived(p,item,ts)
        if row["lead_id"]!=lead_id:
            raise ValueError("Underwriting thread is bound to a different deal")
        out.append(row)
    return out

class RateLimited(RuntimeError):
    def __init__(self, seconds):
        self.seconds=seconds
        super().__init__("Slack requested a later read")

class ThreadMismatch(ValueError):
    """All pages arrived but the source cannot be certified."""

class InvalidCursor(RuntimeError):
    pass

@contextmanager
def archive_lock(p):
    # Order when both are needed: daily-evidence/scan.lock, then archive.lock.
    # No live Leo writer lock is held during Slack API calls.
    with (p/"archive.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        yield

def client(key, *, retry_budget=2, pace=0, transport=None, sleep=time.sleep, monotonic=time.monotonic):
    if not key.startswith("xoxb-"):
        raise ValueError("The underwriting reader needs its own channel-member bot")
    transport=transport or build_opener(SameOriginOnly())
    last={}
    def fetch(method,args):
        if method not in ("auth.test","conversations.history","conversations.replies"):
            raise ValueError("Unknown Slack read")
        if method!="auth.test" and args.get("channel")!=CHANNEL:
            raise ValueError("Unexpected Slack channel")
        req=Request("https://slack.com/api/"+method+"?"+urlencode(args),headers={"Authorization":"Bearer "+key})
        waited=0
        for attempt in range(4):
            delay=pace-(monotonic()-last[method]) if method in last else 0
            if delay>0:sleep(delay)
            last[method]=monotonic()
            try:
                with transport.open(req,timeout=35) as resp:
                    data=json.load(resp)
                    scopes={x.strip() for x in resp.headers.get("x-oauth-scopes","").split(",") if x.strip()}
                    hint=resp.headers.get("Retry-After","60")
                if data.get("error") not in {"ratelimited","rate_limited"}:
                    break
            except HTTPError as error:
                if error.code!=429:
                    error.close()
                    raise RuntimeError("Slack HTTP read failed") from None
                hint=error.headers.get("Retry-After","60") if error.headers else "60"
                error.close()
            delay=max(1,int(hint)) if str(hint).isdigit() else 60
            if attempt==3 or waited+delay>retry_budget:
                raise RateLimited(delay)
            sleep(delay)
            waited+=delay
        if data.get("error")=="invalid_cursor":raise InvalidCursor("Slack page cursor expired")
        if not data.get("ok"):
            raise RuntimeError("Slack underwriting read was denied or unavailable")
        if method=="auth.test" and (data.get("team_id")!=WORKSPACE or not data.get("bot_id") or scopes!={"channels:history"}):
            raise ValueError("Unexpected underwriting Slack grant")
        return data
    return fetch

def all_messages(fetch,method,args, *, checkpoint=None, marker=None):
    # A long reply thread can span multiple rate windows. Keep partial pages
    # outside the operational index until the root, latest reply and count match.
    from daily_evidence import atomic
    saved={}
    if checkpoint and checkpoint.is_file():
        existing=json.loads(checkpoint.read_bytes())
        if existing.get("marker")==marker:saved=existing
    rows={m["ts"]:m for m in saved.get("rows",[])}
    seen=set(saved.get("cursors",[]));cursor=saved.get("cursor");mixed=saved.get("mixed",False)
    while True:
        params={**args,"limit":100}
        if cursor:params["cursor"]=cursor
        try:
            page=fetch(method,params)
        except InvalidCursor:
            if not saved or not cursor:raise
            checkpoint.unlink(missing_ok=True)
            rows={};seen=set();cursor=None;saved={};mixed=False;continue
        for position,msg in enumerate(page["messages"]):
            ts=msg.get("ts","")
            if method=="conversations.replies":
                msg={k:msg[k] for k in ("ts","user","text","thread_ts","subtype","edited") if k in msg}
                if not isinstance(ts,str) or not TS.fullmatch(ts):
                    mixed=True;continue
                if ts in rows:
                    # Slack includes an unchanged parent before the next page
                    # of replies. Verify its content; count the parent once.
                    if not (cursor and position==0 and ts==args["ts"] and rows[ts]==msg):
                        mixed=True
                    continue
            elif not isinstance(ts,str) or not TS.fullmatch(ts) or ts in rows:
                raise ValueError("Incomplete Slack history traversal")
            rows[ts]=msg
        cursor=(page.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            if page.get("has_more"):
                if checkpoint:checkpoint.unlink(missing_ok=True)
                raise ValueError("Incomplete Slack page")
            if mixed:
                if checkpoint:checkpoint.unlink(missing_ok=True)
                raise ThreadMismatch("Mixed or conflicting source messages")
            return sorted(rows.values(),key=lambda m:Decimal(m["ts"])) if method=="conversations.replies" else list(rows.values())
        if cursor in seen:
            if checkpoint:checkpoint.unlink(missing_ok=True)
            raise ValueError("Repeated Slack cursor")
        seen.add(cursor)
        if checkpoint:
            checkpoint.parent.mkdir(mode=0o700,exist_ok=True)
            atomic(checkpoint,{"marker":marker,"rows":list(rows.values()),"cursors":sorted(seen),"cursor":cursor,"mixed":mixed})

def save_thread(p,row):
    from daily_evidence import atomic
    ts=row["thread_ts"]
    if not TS.fullmatch(ts):raise ValueError("Unexpected underwriting thread")
    # Immutable revisions protect source readback if a process is interrupted.
    digest=hashlib.sha256(json.dumps(row,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    f=p/"threads"/(ts+"."+digest+".json.gz")
    if not f.exists():atomic(f,row,compressed=True)
    blob=f.read_bytes()
    if json.loads(gzip.decompress(blob))!=row:raise ValueError("Failed Slack archive readback")
    return {"artifact":"threads/"+f.name,"sha256":hashlib.sha256(blob).hexdigest()}

def new_link(messages, roots, profiles, read):
    """Bind a new thread only when its address and a second party identifier agree."""
    from field_evidence import subject,words
    root=messages[0].get("text","")
    if not root or len(root)>400:return None
    text=" ".join(m.get("text","") for m in messages)
    explicit=set(re.findall(r"https://leo\.sm3marketing\.com/leads/([0-9a-f-]{36})(?:[>?#|\s]|$)",text))
    if len(explicit)>1:return None
    if explicit:
        try:
            if str(UUID(next(iter(explicit))))!=next(iter(explicit)):return None
        except ValueError:
            return None
    matched_root=roots.get(words(root),set())
    if explicit and matched_root and not explicit.issubset(matched_root):return None
    matched=explicit or matched_root
    if len(matched)!=1:return None
    lid=next(iter(matched))
    if lid not in profiles:profiles[lid]=read("leo_lead_get",{"id":lid})
    pro=profiles[lid]
    if pro.get("lead_id")!=lid or (pro.get("lead") or {}).get("id")!=lid or not subject(pro,root):return None
    postal=re.search(r"\b[A-Z]{2}\s+(\d{5})(?:-\d{4})?\b",root,re.I)
    if postal and str(pro["lead"].get("property_zip") or pro.get("property_postal_code") or "")[:5]!=postal[1]:return None
    seller=pro.get("contact") or {};cid=pro["lead"].get("contact_id")
    if not cid or seller.get("id")!=cid:return None
    phones={r["e164"] for r in pro.get("phones",[]) if r.get("e164") and not r.get("bad_at")}
    numbers={re.sub(r"\D","",v)[-10:] for v in re.findall(r"(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}",text)}
    exact=[number for number in phones if number[-10:] in numbers]
    email=str(seller.get("email") or pro.get("email") or "").strip().casefold()
    email_evidence=email and email in {e.casefold() for e in re.findall(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}",text)}
    if len(exact)==1:phone=exact[0]
    elif (explicit or email_evidence) and len(phones)==1:phone=next(iter(phones))
    else:return None
    return {"lead_id":lid,"channel":CHANNEL,"thread_ts":messages[0]["ts"],"address":pro["property_address"],
            "contact_id":cid,"phone":phone,"root_text":root}

def address_aliases(row):
    from field_evidence import words
    address=row.get("property_address") or row.get("propertyAddress") or row.get("address")
    data=address if isinstance(address,dict) else {}
    def first(*values):
        return next((str(v).strip() for v in values if isinstance(v,(str,int)) and not isinstance(v,bool) and str(v).strip()),"")
    street=first(data.get("line1"),data.get("street"),data.get("address1"),row.get("propertyLine1"),row.get("property_line1"))
    city=first(data.get("city"),row.get("propertyCity"),row.get("property_city"))
    state=first(data.get("state"),row.get("propertyState"),row.get("property_state"))
    postal=first(data.get("postalCode"),data.get("zip"),data.get("postal_code"),row.get("propertyZip"),row.get("property_zip"))
    unit=first(data.get("unit"),row.get("propertyUnit"),row.get("property_unit"))
    values=set()
    if street and city and state:
        line=street
        if unit and words(unit) not in {words(x) for x in re.findall(r"(?:unit|apt|suite|#)\s*([\w-]+)",street,re.I)}:
            line+=" unit "+unit
        values.add(words(" ".join((line,city,state))))
        if postal:values.add(words(" ".join((line,city,state,postal))))
    formatted=first(address,data.get("formatted"),data.get("formattedAddress"))
    if formatted and (not unit or re.search(r"(?:unit|apt|suite|#)\s*"+re.escape(unit)+r"\b",formatted,re.I)):
        values.add(words(formatted))
        if re.search(r"\d{5}(?:-\d{4})?$",formatted):
            values.add(words(re.sub(r"\s+\d{5}(?:-\d{4})?$","",formatted)))
    return {v for v in values if re.match(r"^\d+[a-z]?\s+\S+",v)}

def property_roots(read):
    result={};cursor=None;seen=set()
    while True:
        args={"archived":"any","limit":100}
        if cursor:args["cursor"]=cursor
        page=read("leo_leads_list",args)
        for row in page["leads"]:
            lid=row.get("id") or row.get("lead_id")
            if lid:
                for address in address_aliases(row):
                    result.setdefault(address,set()).add(str(UUID(lid)))
        cursor=page.get("next_cursor")
        if not cursor:return result
        if cursor in seen:raise ValueError("Repeated property index cursor")
        seen.add(cursor)

ROTATION_LIMIT=16
SYNC_VERSION=2

def archived(p,ref,ts):
    path=ref["artifact"]
    if not re.fullmatch(r"threads/"+re.escape(ts)+r"(?:\.[a-f0-9]{64})?\.json\.gz",path):
        raise ValueError("Unexpected private thread path")
    blob=(p/path).read_bytes()
    if hashlib.sha256(blob).hexdigest()!=ref["sha256"]:raise ValueError("Slack archive checksum mismatch")
    row=json.loads(gzip.decompress(blob))
    if row.get("channel")!=CHANNEL or row.get("thread_ts")!=ts:raise ValueError("Slack archive identity mismatch")
    return row

def marker_for(parent):
    ts=parent["ts"]
    count=parent.get("reply_count",0)
    latest=parent.get("latest_reply")
    if type(count) is not int or count<0 or (count and (not isinstance(latest,str) or not TS.fullmatch(latest) or latest<=ts)) or (not count and latest):
        raise ValueError("Invalid Slack parent metadata")
    return [latest,count,(parent.get("edited") or {}).get("ts")]

def thread_matches(rows,parent):
    if not rows or rows[0].get("ts")!=parent["ts"] or rows[0].get("text","").strip()!=parent.get("text","").strip():
        return False
    times=[r.get("ts") for r in rows]
    if not all(isinstance(t,str) and TS.fullmatch(t) for t in times):return False
    return (len(times)==len(set(times)) and times==sorted(times)
            and all(r.get("thread_ts",parent["ts"])==parent["ts"] for r in rows)
            and len(rows)-1==parent.get("reply_count",0) and (len(rows)==1 or times[-1]==parent.get("latest_reply")))

def refresh_index(p,data,fetch,read,now):
    from daily_evidence import atomic,PACIFIC
    index=p/"index.json";day=now.astimezone(PACIFIC).date().isoformat()
    parents=all_messages(fetch,"conversations.history",{"channel":CHANNEL})
    by_ts={m["ts"]:m for m in parents};lookup=None;profiles={}
    matched=data["threads"];full=data.setdefault("live_day_by_thread",{})
    # Freeze today's rotation across an interrupt. Choose oldest verified full
    # reads first; normal changed/new roots are always checked immediately.
    rotation=data.get("rotation",{})
    if rotation.get("date")!=day:
        eligible=sorted((ts for ts in matched if ts in by_ts and not matched[ts].get("excluded")),key=lambda ts:(full.get(ts,""),ts))
        rotation={"date":day,"threads":eligible[:ROTATION_LIMIT]}
        data["rotation"]=rotation;atomic(index,data)
    rotate=set(rotation["threads"]);unmatched=0;refreshed=0;skipped=0;vis=set()
    unmatched_refs=data.setdefault("unmatched_root_markers",{})
    links={}
    for lid,thread_ids in data["by_lead"].items():
        for ts in thread_ids:links.setdefault(ts,[]).append(lid)
    for parent in parents:
        ts=parent["ts"]
        try:
            marker=marker_for(parent)
        except ValueError:
            marker=["invalid",parent.get("reply_count"),parent.get("latest_reply")]
        root=parent.get("text","").strip()
        root_digest=hashlib.sha256(root.encode()).hexdigest()
        ref=matched.get(ts)
        if ref:
            vis.add(ts)
            try:
                existing=archived(p,ref,ts)
            except (FileNotFoundError,ValueError,gzip.BadGzipFile):
                matched[ts]={**ref,"excluded":"Original archive identity or checksum failed"}
                atomic(index,data);unmatched+=1;continue
            if links.get(ts)!=[existing.get("lead_id")]:
                matched[ts]={**ref,"excluded":"Archive deal cross-reference differs"}
                atomic(index,data);unmatched+=1;continue
            if existing.get("root_text","").strip()!=root:
                if ref.get("excluded")!="Root address or identity changed":
                    matched[ts]={**ref,"excluded":"Root address or identity changed"}
                    atomic(index,data)
                unmatched+=1;continue
            if ref.get("held_marker")==[root_digest,marker] and ref.get("held_date")==day:
                unmatched+=1;continue
            historical_match=thread_matches(existing.get("messages",[]),parent)
            unchanged=historical_match and ref.get("marker",marker)==marker and not ref.get("excluded")
            if unchanged and (ts not in rotate or full.get(ts)==day):
                if ref.get("marker")!=marker:
                    matched[ts]={**ref,"marker":marker}
                skipped+=1;continue
        else:
            # Revisit a newly active thread while it can still be matched. A
            # malformed date cannot admit a cross-property source.
            recent=Decimal(str(now.timestamp()))-7*86400
            if marker[0]=="invalid" or Decimal(parent.get("latest_reply") or ts)<recent or parent.get("subtype"):
                unmatched+=1;continue
            last=unmatched_refs.get(ts,{})
            if last.get("marker")==marker and last.get("root")==root_digest and last.get("date")==day:
                unmatched+=1;continue
        cp=p/"page-cache"/(ts+".json")
        try:
            rows=all_messages(fetch,"conversations.replies",{"channel":CHANNEL,"ts":ts},checkpoint=cp,marker=[ts,root_digest,marker])
            if marker[0]=="invalid" or not thread_matches(rows,parent):
                raise ThreadMismatch("Complete reply traversal disagrees with parent metadata")
        except ThreadMismatch:
            if ref:
                matched[ts]={**ref,"excluded":"Complete reply set could not be verified","held_marker":[root_digest,marker],"held_date":day}
            else:
                unmatched_refs[ts]={"marker":marker,"root":root_digest,"date":day,"reason":"Complete reply set could not be verified"}
            atomic(index,data);cp.unlink(missing_ok=True);unmatched+=1;continue
        if not ref:
            if lookup is None:lookup=property_roots(read)
            existing=new_link(rows,lookup,profiles,read)
            if not existing:
                unmatched_refs[ts]={"marker":marker,"root":root_digest,"date":day}
                atomic(index,data);cp.unlink(missing_ok=True);unmatched+=1;continue
            by_lead=data["by_lead"].setdefault(existing["lead_id"],[])
            if ts not in by_lead:by_lead.append(ts)
        existing["messages"]=[{k:r.get(k,"") for k in ("ts","user","text")} for r in rows]
        matched[ts]={**save_thread(p,existing),"marker":marker}
        vis.add(ts);full[ts]=day;unmatched_refs.pop(ts,None);refreshed+=1
        atomic(index,data);cp.unlink(missing_ok=True)
    for ts in set(matched)-vis:
        matched[ts]["excluded"]="Original thread no longer visible"
    eligible_count=sum(not matched[ts].get("excluded") for ts in vis)
    data.update(eligible_threads=eligible_count,live_at=now.isoformat(),live_date=day,sync_version=SYNC_VERSION,unmatched_parents=unmatched,missing_historical=len(set(matched)-vis))
    atomic(index,data)
    return {"status":"Current matched threads","threads":eligible_count,"excluded":len(matched)-eligible_count,"refreshed":refreshed,"unchanged":skipped,
            "unmatched_parents":unmatched,"captured_at":data["live_at"]}

def sync():
    from daily_evidence import PACIFIC
    p=folder()
    index=p/"index.json"
    if not index.is_file():return {"status":"Historical archive unavailable"}
    with archive_lock(p):
        data=json.loads(index.read_bytes())
        if data.get("channel")!=CHANNEL:raise ValueError("Unexpected underwriting channel")
        if not KEY.is_file():
            if data.get("live_at") or data.get("live_day_by_thread"):
                raise RuntimeError("Previously active Slack reader unavailable")
            return {"status":"Historical archive only","threads":len(data["threads"]),"captured_at":data["seed_at"]}
        now=datetime.now(timezone.utc)
        day=now.astimezone(PACIFIC).date().isoformat()
        if data.get("live_date")==day and data.get("sync_version")==SYNC_VERSION:
            return {"status":"Current today","threads":data["eligible_threads"],"captured_at":data["live_at"],
                    "unmatched_parents":data.get("unmatched_parents",0)}
        fetch=client(key_from_file(KEY),retry_budget=75,pace=1.0)
        fetch("auth.test",{})
        from leo_http import direct_reader
        read=direct_reader(Path(os.environ["FHB_LEO_READ_KEY_FILE"]))
        return refresh_index(p,data,fetch,read,now)
