"""Keep the reviewed #uw evidence on Oracle. Never connect the Slack sender."""
from datetime import datetime, timezone
from decimal import Decimal
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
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
        blob=(p/item["artifact"]).read_bytes()
        if hashlib.sha256(blob).hexdigest()!=item["sha256"]:
            raise ValueError("Underwriting archive checksum differs")
        row=json.loads(gzip.decompress(blob))
        if row["lead_id"]!=lead_id or row["thread_ts"]!=ts or row["channel"]!=CHANNEL:
            raise ValueError("Underwriting thread identity differs")
        out.append(row)
    return out

def client(key):
    if not key.startswith("xoxb-"):
        raise ValueError("The underwriting reader needs its own channel-member bot")
    transport=build_opener(SameOriginOnly())
    def fetch(method,args):
        if method not in ("auth.test","conversations.history","conversations.replies"):
            raise ValueError("Unknown Slack read")
        if method!="auth.test" and args.get("channel")!=CHANNEL:
            raise ValueError("Unexpected Slack channel")
        req=Request("https://slack.com/api/"+method+"?"+urlencode(args),headers={"Authorization":"Bearer "+key})
        with transport.open(req,timeout=35) as resp:
            data=json.load(resp)
            scopes={x.strip() for x in resp.headers.get("x-oauth-scopes","").split(",") if x.strip()}
        if not data.get("ok"):
            raise RuntimeError("Slack underwriting read was denied or unavailable")
        if method=="auth.test" and (data.get("team_id")!=WORKSPACE or not data.get("bot_id") or scopes!={"channels:history"}):
            raise ValueError("Unexpected underwriting Slack grant")
        return data
    return fetch

def all_messages(fetch,method,args):
    out={};seen=set()
    while True:
        page=fetch(method,{**args,"limit":100})
        for msg in page["messages"]:
            ts=msg.get("ts","")
            if not TS.fullmatch(ts) or ts in out:
                raise ValueError("Invalid or repeated Slack message")
            out[ts]=msg
        cursor=(page.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            if page.get("has_more"):
                raise ValueError("Incomplete Slack page")
            return list(out.values())
        if cursor in seen:raise ValueError("Repeated Slack cursor")
        seen.add(cursor);args={**args,"cursor":cursor}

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
    from field_evidence import subject
    root=messages[0].get("text","")
    if not root or len(root)>400:return None
    text=" ".join(m.get("text","") for m in messages)
    explicit=set(re.findall(r"https://leo\.sm3marketing\.com/leads/([0-9a-f-]{36})(?:[>?#|\s]|$)",text))
    if len(explicit)>1:return None
    matched=explicit or roots.get(" ".join(re.findall(r"[a-z0-9]+",root.casefold())),set())
    if len(matched)!=1:return None
    lid=next(iter(matched))
    if lid not in profiles:profiles[lid]=read("leo_lead_get",{"id":lid})
    pro=profiles[lid]
    if pro.get("lead_id")!=lid or not subject(pro,root):return None
    seller=pro.get("contact") or {};cid=pro["lead"].get("contact_id")
    if not cid or seller.get("id")!=cid:return None
    phones={r["e164"] for r in pro.get("phones",[]) if r.get("e164") and not r.get("bad_at")}
    numbers={re.sub(r"\D","",v)[-10:] for v in re.findall(r"(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}",text)}
    exact=[number for number in phones if number[-10:] in numbers]
    email=str(pro.get("email") or "").strip().casefold()
    email_evidence=email and email in {e.casefold() for e in re.findall(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}",text)}
    if len(exact)==1:phone=exact[0]
    elif (explicit or email_evidence) and len(phones)==1:phone=next(iter(phones))
    else:return None
    return {"lead_id":lid,"channel":CHANNEL,"thread_ts":messages[0]["ts"],"address":pro["property_address"],
            "contact_id":cid,"phone":phone,"root_text":root}

def property_roots(read):
    result={};cursor=None;seen=set()
    while True:
        args={"archived":"any","limit":100}
        if cursor:args["cursor"]=cursor
        page=read("leo_leads_list",args)
        for row in page["leads"]:
            address=row.get("property_address") or row.get("propertyAddress") or row.get("address") or ""
            lid=row.get("id") or row.get("lead_id")
            if address and lid:result.setdefault(" ".join(re.findall(r"[a-z0-9]+",address.casefold())),set()).add(str(UUID(lid)))
        cursor=page.get("next_cursor")
        if not cursor:return result
        if cursor in seen:raise ValueError("Repeated property index cursor")
        seen.add(cursor)

def sync():
    from daily_evidence import atomic, PACIFIC
    p=folder()
    index=p/"index.json"
    if not index.is_file():return {"status":"Historical archive unavailable"}
    data=json.loads(index.read_bytes())
    if not KEY.is_file():
        return {"status":"Historical archive only","threads":len(data["threads"]),"captured_at":data["seed_at"]}
    day=datetime.now(timezone.utc).astimezone(PACIFIC).date().isoformat()
    if data.get("live_date")==day:return {"status":"Current today","threads":len(data["threads"]),"captured_at":data["live_at"]}
    fetch=client(key_from_file(KEY));fetch("auth.test",{})
    parents=all_messages(fetch,"conversations.history",{"channel":CHANNEL})
    from leo_http import direct_reader
    read=direct_reader(Path(os.environ["FHB_LEO_READ_KEY_FILE"]))
    profiles={};roots=None
    unmatched=0;updated=0;visible=set()
    for parent in parents:
        ts=parent["ts"]
        ref=data["threads"].get(ts)
        if not ref:
            recent=Decimal(str(datetime.now(timezone.utc).timestamp()))-7*86400
            if Decimal(parent.get("latest_reply") or ts)<recent or parent.get("subtype"):
                unmatched+=1;continue
            rows=all_messages(fetch,"conversations.replies",{"channel":CHANNEL,"ts":ts})
            if not rows or rows[0]["ts"]!=ts or len(rows)-1!=int(parent.get("reply_count",0)):
                raise ValueError("Incomplete new underwriting thread")
            if roots is None:roots=property_roots(read)
            new=new_link(rows,roots,profiles,read)
            if not new:
                unmatched+=1;continue
            new["messages"]=[{k:r.get(k,"") for k in ("ts","user","text")} for r in rows]
            ref=save_thread(p,new);data["threads"][ts]=ref
            data["by_lead"].setdefault(new["lead_id"],[]).append(ts)
            atomic(index,data)
        visible.add(ts)
        marker=[parent.get("latest_reply"),parent.get("reply_count",0),(parent.get("edited") or {}).get("ts")]
        # Rotate a full re-read as replies may be edited without a new latest_reply.
        last=data.get("live_day_by_thread",{}).get(ts)
        if not ref.get("excluded") and ref.get("marker")==marker and last and (datetime.fromisoformat(day)-datetime.fromisoformat(last)).days<7:continue
        existing=json.loads(gzip.decompress((p/ref["artifact"]).read_bytes()))
        messages=all_messages(fetch,"conversations.replies",{"channel":CHANNEL,"ts":ts})
        if not messages or messages[0]["ts"]!=ts or len(messages)-1!=int(parent.get("reply_count",0)):
            raise ValueError("Incomplete or changing underwriting thread")
        if any(m.get("thread_ts",ts)!=ts for m in messages):raise ValueError("Mixed underwriting thread")
        if not existing.get("root_text") or existing["root_text"].strip()!=parent.get("text","").strip():
            data["threads"][ts]={**ref,"excluded":"Root address or identity changed"}
            atomic(index,data)
            unmatched+=1;continue
        existing["messages"]=[{k:m.get(k,"") for k in ("ts","user","text")} for m in sorted(messages,key=lambda m:Decimal(m["ts"]))]
        ref={**save_thread(p,existing),"marker":marker}
        data["threads"][ts]=ref;data.setdefault("live_day_by_thread",{})[ts]=day;updated+=1
        atomic(index,data)
    for ts in set(data["threads"])-visible:
        data["threads"][ts]["excluded"]="Original thread no longer visible"
    data.update(live_at=datetime.now(timezone.utc).isoformat(),live_date=day,unmatched_parents=unmatched,missing_historical=len(set(data["threads"])-visible))
    atomic(index,data)
    return {"status":"Current matched threads","threads":len(visible),"refreshed":updated,"unmatched_parents":unmatched,
            "captured_at":data["live_at"]}
