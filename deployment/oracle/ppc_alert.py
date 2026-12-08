"""Deliver material PPC exceptions only to the independently verified owner self-DM."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import time
from urllib.request import HTTPRedirectHandler,Request,build_opener
from uuid import UUID

from daily_evidence import atomic
from ppc_highlevel import hash_value as fingerprint

TEAM="T06GCSTE2UX"
TIM="U0AEB0ATT89"
SELF="D0AEB0B9Y8Z"
FOLDER=Path("/srv/fhb/system/runtime-state/cloud-jobs/ppc-grading")
DESK="https://github.com/timmymudryak/fhb-operations/blob/main/outputs/FHB%20Operations%20Studio/Open%20PPC%20review.command"


def load(path):
    return json.loads(path.read_bytes()) if path.is_file() else {}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):
        raise RuntimeError("unexpected Slack redirect")


class Slack:
    def __init__(self,path):
        found=re.fullmatch(r"\s*(?:[A-Za-z_]+=)?(xoxp-[A-Za-z0-9-]+)\s*",path.read_text())
        if not found:
            raise ValueError("private Slack enrollment unavailable")
        self.key=found[1]
        self.opener=build_opener(NoRedirect())

    def call(self,method,params):
        permitted={"auth.test","chat.scheduledMessages.list","chat.scheduleMessage"}
        if method not in permitted or (method!="auth.test" and params.get("channel")!=SELF):
            raise ValueError("private Slack destination rejected")
        req=Request("https://slack.com/api/"+method,data=json.dumps(params).encode(),method="POST",
                    headers={"Authorization":"Bearer "+self.key,"Content-Type":"application/json; charset=utf-8"})
        with self.opener.open(req,timeout=20) as res:
            scopes=set((res.headers.get("X-OAuth-Scopes") or "").split(","))
            data=json.load(res)
        if not data.get("ok"):
            error=data.get("error","unknown")
            raise RuntimeError(error if isinstance(error,str) and re.fullmatch(r"[a-z_]{1,64}",error) else "Slack error")
        if method=="auth.test" and (data.get("team_id")!=TEAM or data.get("user_id")!=TIM or data.get("bot_id") or "chat:write" not in scopes):
            raise ValueError("Slack did not verify the enrolled Tim identity and send permission")
        return data

    def scheduled(self):
        args={"channel":SELF,"limit":100}
        rows=[]; seen=set()
        while True:
            data=self.call("chat.scheduledMessages.list",args)
            group=data["scheduled_messages"]
            if any(x.get("channel_id")!=SELF for x in group):
                raise ValueError("unexpected private Slack conversation")
            rows.extend(group)
            cursor=(data.get("response_metadata") or {}).get("next_cursor")
            if not cursor:return rows
            if cursor in seen or not group:
                raise ValueError("private Slack queue query incomplete")
            seen.add(cursor);args["cursor"]=cursor


def signals(folder):
    health=load(folder/"health.json")
    if health.get("state") in {"failed","access_blocked"}:
        event=fingerprint([health["state"],health.get("reason"),health.get("first_seen")])
        return {event:"The nightly PPC grading run could not finish. Open the private Operations Studio review for the recorded cause."}
    if health.get("state")!="completed":
        return {}
    data=load(folder/"unresolved.json");result={}
    for oid,version in data.get("signal_cases",{}).items():
        item=data.get("open",{}).get(oid)
        if not item or item.get("previous_review") or oid in data.get("source_holds",{}):
            continue
        refs=item.get("refs",[])
        usable={label for label,rid in refs if label in {"note","seller_text","call","outbound_human_text"} and rid}
        if not usable:continue
        try:
            native_id=str(UUID(item["leo_id"]))
        except (KeyError,ValueError,TypeError):
            continue
        labels={"note":"rep note","seller_text":"seller text","call":"call record","outbound_human_text":"rep text"}
        summary=" / ".join(labels[x] for x in sorted(usable))
        key=fingerprint([oid,version])
        result[key]=f"Newest {summary} leaves the PPC grade unresolved. <https://leo.sm3marketing.com/leads/{native_id}|Open the Leo file>."
    return result


def deliver(folder,slack,now,preview=False):
    file=folder/"slack-alerts.json";ledger=load(file)
    current=signals(folder); confirmed=ledger.get("confirmed",{}); pending=ledger.get("pending")
    fresh={k:v for k,v in current.items() if k not in confirmed}
    if preview:return {"new_conditions":len(fresh),"pending":bool(pending),"confirmed_conditions":len(confirmed)}
    if not fresh and not pending:return {"status":"quiet"}
    slack.call("auth.test",{})
    if not pending:
        # Limit one alert to four linked cases so each message stays readable on a phone.
        first=dict(list(sorted(fresh.items()))[:4])
        body="FHB PPC review\n"+"\n".join(first.values())+f"\n<{DESK}|Open the private owner review on an enrolled computer>."
        pending={"cases":list(first),"body":body,"post_at":now+600,"attempts":0}
        ledger["pending"]=pending;atomic(file,ledger)
    def matching(queue):
        return [e for e in queue if e.get("text")==pending["body"] and int(e.get("post_at",0))==pending["post_at"]]
    found=matching(slack.scheduled())
    if len(found)>1:raise RuntimeError("duplicate entries in private Slack schedule")
    if not found and pending.get("attempts",0) and now>=pending["post_at"]-90:
        pending["status"]="post outcome could not be independently recovered";atomic(file,ledger)
        return {"status":"delivery unconfirmed"}
    if not found and (pending["attempts"]==0 or now-pending["last_attempt"]>=120):
        if pending["attempts"]==0:
            # A service interruption before the first network call cannot expire an unsent reservation.
            if pending["post_at"]-now<300:pending["post_at"]=now+600
        pending["attempts"]+=1;pending["last_attempt"]=now;atomic(file,ledger)
        answer=slack.call("chat.scheduleMessage",{"channel":SELF,"post_at":pending["post_at"],"text":pending["body"],"unfurl_links":False,"unfurl_media":False})
        if answer.get("channel")!=SELF or not answer.get("scheduled_message_id"):
            raise RuntimeError("private Slack scheduling acknowledgement incomplete")
        pending["provider_id"]=answer["scheduled_message_id"];atomic(file,ledger)
        found=matching(slack.scheduled())
    if len(found)==1:
        saved=found[0];identifier=saved["id"]
        if pending.get("provider_id") and identifier!=pending["provider_id"]:
            raise RuntimeError("Slack private schedule ID changed")
        for key in pending["cases"]:
            confirmed[key]={"channel":SELF,"scheduled_id":identifier,"post_at":pending["post_at"],"verified_at":now}
        ledger.update(confirmed=confirmed,pending=None);atomic(file,ledger)
        return {"status":"private Slack schedule verified","conditions":len(pending["cases"])}
    return {"status":"waiting for private Slack schedule readback"}


def main():
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--probe",action="store_true")
    group.add_argument("--preview",action="store_true")
    args=parser.parse_args()
    os.umask(0o077)
    slack=Slack(Path(os.environ["CREDENTIALS_DIRECTORY"])/"slack-user")
    if args.probe:
        slack.call("auth.test",{});slack.scheduled()
        print("Verified Tim identity, chat:write, and access to the pinned self-DM schedule.")
        return
    with (FOLDER/"slack.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        print(json.dumps(deliver(FOLDER,slack,int(time.time()),args.preview)))


if __name__=="__main__":
    main()
