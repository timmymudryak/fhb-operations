"""Notify Tim's own verified Slack DM only for a genuine business decision or run failure."""
import argparse
from datetime import datetime
import fcntl
import html
import json
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler,Request,build_opener
from uuid import UUID,uuid5,NAMESPACE_URL
from zoneinfo import ZoneInfo

from daily_evidence import atomic,reader_for_host
from ppc_highlevel import hash_value
from ppc_nightly import events
from ppc_unit_health import health_stamp,read_units,unit_condition

TEAM="T06GCSTE2UX"
TIM="U0AEB0ATT89"
SELF="D0AEB0B9Y8Z"
PACIFIC=ZoneInfo("America/Los_Angeles")
FOLDER=Path("/srv/fhb/system/runtime-state/cloud-jobs/ppc-grading")
KEY=Path("/srv/fhb/keys/slack-operations-user.disabled")
DESK="https://github.com/timmymudryak/fhb-operations/blob/main/outputs/FHB%20Operations%20Studio/Open%20PPC%20review.command"
PERMALINK="https://fasthomebuyer.slack.com/archives/"+SELF+"/p"


def load(path):
    return json.loads(path.read_bytes()) if path.is_file() else {}


class Rejected(Exception):
    """Slack definitively rejected the request before posting."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):
        raise RuntimeError("unexpected Slack redirect")


class Slack:
    def __init__(self,path=KEY):
        found=re.fullmatch(r"\s*(?:[A-Za-z_]+=)?(xoxp-[A-Za-z0-9-]+)\s*",path.read_text())
        if not found:raise ValueError("private Slack enrollment unavailable")
        self.key=found[1]
        self.opener=build_opener(NoRedirect())

    def call(self,method,params):
        permitted={"auth.test","chat.getPermalink","chat.postMessage"}
        if method not in permitted or (method!="auth.test" and params.get("channel")!=SELF):
            raise ValueError("private Slack destination rejected")
        url="https://slack.com/api/"+method
        headers={"Authorization":"Bearer "+self.key,"Content-Type":"application/json; charset=utf-8"}
        if method=="chat.getPermalink":
            req=Request(url+"?"+urlencode(params),headers=headers,method="GET")
        else:
            req=Request(url,data=json.dumps(params).encode(),method="POST",headers=headers)
        try:
            with self.opener.open(req,timeout=20) as res:
                scopes=set((res.headers.get("X-OAuth-Scopes") or "").split(","))
                data=json.load(res)
        except HTTPError as exc:
            if exc.code==429:raise Rejected("rate_limited") from None
            raise
        if not data.get("ok"):
            reason=data.get("error","unknown")
            safe={"rate_limited","missing_scope","invalid_auth","channel_not_found","invalid_arguments","no_permission","not_authed","is_archived"}
            if reason in safe:raise Rejected(reason)
            raise RuntimeError("Slack could not confirm the request")
        if method=="auth.test" and (data.get("team_id")!=TEAM or data.get("user_id")!=TIM or data.get("bot_id") or "chat:write" not in scopes):
            raise ValueError("Slack did not verify Tim identity and send permission")
        return data


def signals(folder):
    health=load(folder/"health.json")
    if health.get("state") in {"failed","access_blocked"}:
        event=hash_value([health["state"],health.get("reason"),health.get("first_seen")])
        reason=str(health.get("reason") or "the underlying service is unavailable")
        return {event:{"kind":"health","reason":reason}}
    if health.get("state")!="completed":return {}
    data=load(folder/"unresolved.json");items={}
    from ppc_provider_health import material
    provider_issue=material(folder)
    if provider_issue:
        items[hash_value(["provider_quota",provider_issue["first_seen"]])]={"kind":"provider_health","reason":provider_issue["reason"]}
    for oid,version in data.get("signal_cases",{}).items():
        item=data.get("open",{}).get(oid)
        if not item or item.get("previous_review") or oid in data.get("source_holds",{}):continue
        reason=item.get("reason","")
        if not (reason=="A rep requested Tim's decision on pursuing or grading this lead" or
                reason.startswith("Same-time primary sources disagree on the PPC grade: ")):continue
        try:lead=str(UUID(item["leo_id"]))
        except (KeyError,ValueError,TypeError):continue
        items[hash_value([oid,version])]={"kind":"review","reason":reason,"lead":lead,"stage":item.get("stage",""),"refs":item.get("refs",[])}
    return items


def compact(text,limit):
    # Never interpret evidence as Slack markup, mentions or URLs.
    text=re.sub(r"https?://\S+|<[^>]+>|@[\w.-]+","[reference]",str(text or ""))
    text=re.sub(r"\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b|(?:\+?1[ -]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}","[contact]",text)
    return html.escape(" ".join(text.split())[:limit],quote=False)


def describe(item,sources):
    if item["kind"]=="provider_health":return compact(item["reason"],220)+"."
    if item["kind"]=="health":
        return "The nightly PPC run needs attention. "+compact(item["reason"],150)+"."
    link="<https://leo.sm3marketing.com/leads/"+item["lead"]+"|Open the Leo file>"
    question=(compact(item["reason"],155)+". Current GHL grade: "+compact(item["stage"],55)+".")
    source=sources(item["lead"])
    index={r["id"]:r for group in source.values() for r in group}
    snippets=[]
    for kind,rid in item["refs"][:2]:
        r=index.get(rid)
        if not r:continue
        when=datetime.fromisoformat((r.get("createdAt") or r["startedAt"]).replace("Z","+00:00")).astimezone(PACIFIC).strftime("%b %d, %I:%M %p PT")
        label={"seller_text":"Seller text","outbound_human_text":"Rep text","note":"Rep note","call":"Call"}.get(kind,"Source")
        snippet=compact(r.get("body"),170)
        snippets.append(f'{label}, {when}'+(f' “{snippet}”' if snippet else ""))
    return question+" "+link+"."+(("\n"+"\n".join(snippets)) if snippets else "")


def verify_permalink(slack,ts):
    res=slack.call("chat.getPermalink",{"channel":SELF,"message_ts":ts})
    expected=PERMALINK+ts.replace(".","")
    if res.get("channel")!=SELF or res.get("permalink")!=expected:
        raise RuntimeError("Slack message permalink did not match the enrolled private DM")
    return expected


def monitored_signals(folder,ledger,units,now):
    try:
        health=load(folder/"health.json")
    except (ValueError,UnicodeDecodeError):
        health={}
    observed=unit_condition(units,health,now)
    state=observed["state"]
    episode=ledger.get("nightly_outage")
    if state=="running":
        return {},episode
    if state=="completed":
        return signals(folder),None
    if state=="application_failure":
        item={"kind":"health","reason":str(health.get("reason") or "the underlying service is unavailable")}
        # Retain the deployed application-health identity for already confirmed notifications.
        event=hash_value([health["state"],health.get("reason"),health.get("first_seen")])
    else:
        item={"kind":"health","reason":observed["reason"]}
        event=hash_value(["nightly unit failure",observed["at"]])
    if (episode and health.get("state")=="completed" and
            episode["at"]<health_stamp(health)<observed["at"]):
        # A fresh application completion between two polls closes the earlier outage.
        episode=None
    if not episode:
        episode={"event":event,"at":observed["at"]}
    return {episode["event"]:item},episode


def deliver(folder,slack,now,preview=False,sources=None,units=None):
    file=folder/"slack-alerts.json";ledger=load(file)
    if units is None:
        current=signals(folder)
    else:
        current,episode=monitored_signals(folder,ledger,units,now)
        if episode!=ledger.get("nightly_outage") and not preview:
            if episode is None:ledger.pop("nightly_outage",None)
            else:ledger["nightly_outage"]=episode
            atomic(file,ledger)
    confirmed=ledger.get("confirmed",{}); pending=ledger.get("pending")
    uncertain=ledger.get("unconfirmed",{})
    held={case for record in uncertain.values() for case in record.get("cases",[])}
    fresh={k:v for k,v in current.items() if k not in confirmed and k not in held}
    if preview:return {"new_conditions":len(fresh),"pending":bool(pending),"confirmed_conditions":len(confirmed)}
    if not fresh and not pending:return {"status":"quiet"}
    slack.call("auth.test",{})
    if not pending:
        first=dict(list(sorted(fresh.items()))[:4])
        if sources is None and any(item["kind"]=="review" for item in first.values()):
            read=reader_for_host()
            sources=lambda lid:events(read,lid)
        body="FHB PPC review\n"+"\n\n".join(describe(item,sources) for item in first.values())+f"\n<{DESK}|Private review on an enrolled computer>."
        stable_id=str(uuid5(NAMESPACE_URL,"fhb-ppc-owner:"+hash_value(sorted(first))))
        pending={"cases":list(first),"body":body,"client_msg_id":stable_id,"status":"ready"}
        ledger["pending"]=pending;atomic(file,ledger)
    if pending["status"]=="ready":
        if not set(pending["cases"]).issubset(current):
            ledger["pending"]=None;atomic(file,ledger)
            return {"status":"stale unposted condition removed"}
        pending.update(status="awaiting acknowledgement",attempt_at=now);atomic(file,ledger)
        try:
            result=slack.call("chat.postMessage",{"channel":SELF,"text":pending["body"],"client_msg_id":pending["client_msg_id"],
                                "unfurl_links":False,"unfurl_media":False,"parse":"none"})
        except Rejected:
            pending["status"]="ready";atomic(file,ledger)
            raise
        ts=result.get("ts","");msg=result.get("message",{})
        if not re.fullmatch(r"\d{10}\.\d{6}",ts) or result.get("channel")!=SELF:
            raise RuntimeError("Slack post identity unconfirmed")
        pending.update(ts=ts,response_hash=hash_value(msg.get("text","")))
        if msg.get("user")!=TIM or msg.get("ts")!=ts or msg.get("text")!=pending["body"]:
            atomic(file,ledger)
            raise RuntimeError("Slack post body or author unconfirmed")
        pending["status"]="posted";atomic(file,ledger)
    if pending["status"]!="posted":
        # The endpoint does not promise exactly-once delivery for replayed writes.
        # Keep an ambiguous intent for authenticated history reconciliation; do not duplicate it.
        if now-pending.get("attempt_at",now)>=120:
            uncertain[pending["client_msg_id"]]={"cases":pending["cases"],"attempt_at":pending.get("attempt_at"),"ts":pending.get("ts"),"body_sha256":hash_value(pending["body"])}
            ledger.update(unconfirmed=uncertain,pending=None);atomic(file,ledger)
        return {"status":"delivery unconfirmed"}
    ts=pending["ts"];permalink=verify_permalink(slack,ts)
    for key in pending["cases"]:
        confirmed[key]={"channel":SELF,"slack_ts":ts,"permalink":permalink,"response_sha256":pending["response_hash"],"verified_at":now}
    ledger.update(confirmed=confirmed,pending=None);atomic(file,ledger)
    return {"status":"private Slack message verified","conditions":len(pending["cases"])}


def main():
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--probe",action="store_true")
    group.add_argument("--preview",action="store_true")
    args=parser.parse_args()
    os.umask(0o077);slack=Slack()
    if args.probe:
        slack.call("auth.test",{})
        # This pre-existing owner's message was independently located with the signed-in Slack directory.
        verify_permalink(slack,"1788461393.186069")
        print("Verified Tim identity, chat:write, and independent permalink to the enrolled self-DM.")
        return
    with (FOLDER/"slack.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        print(json.dumps(deliver(FOLDER,slack,int(time.time()),args.preview,units=read_units())))


if __name__=="__main__":main()
