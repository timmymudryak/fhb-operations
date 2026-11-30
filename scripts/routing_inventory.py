"""Read actual Leo call and text senders without retaining recipients or message content."""
import argparse
from collections import defaultdict
from datetime import datetime,timezone
import json
import os
from pathlib import Path

from portfolio_census import paced_reader, reader, stamp
from paths import atomic


def instant(value):
    t=datetime.fromisoformat(value.replace("Z","+00:00"))
    if not t.tzinfo:
        raise ValueError("A routing event needs a timezone")
    return t.astimezone(timezone.utc)


def events(fetch,kind,since,until):
    params={"since":since,"limit":80}
    if kind=="messages":
        params["include_logged"]="true"
    records={}
    cursors=set()
    pages=0
    while True:
        try:
            data=fetch("leo_"+kind+"_list",params)
        except json.JSONDecodeError:
            # Some long message bodies exceed the connector's page size even without transcripts.
            if params["limit"]<=1:raise
            params["limit"]=max(1,params["limit"]//2)
            continue
        pages+=1
        for r in data[kind]:
            at=r["createdAt"] if kind=="messages" else r["startedAt"]
            if not instant(since)<=instant(at)<instant(until):
                continue
            key=r["id"]
            if key in records:
                raise ValueError("An event was returned twice within a source window")
            outbound=r["direction"]=="outbound" or (kind=="calls" and r["direction"]=="ai_voice")
            is_logged=bool(r.get("logged") or r["direction"]=="manual_log")
            origin=(r.get("fromE164") or "") if outbound and not is_logged else ""
            dest=(r.get("toE164") or "") if outbound and not is_logged else ""
            key_number=origin.removeprefix("+1")
            public_line=(key_number[:3]+"-"+key_number[-4:]) if origin.startswith("+1") and len(key_number)==10 else None
            records[key]={"id":key,"at":at,"kind":kind,"deal":r.get("leadId"),"direction":r["direction"],
                          "logged":is_logged,"line":public_line,"destination":dest,
                          "purpose":r.get("purpose"),"status":r.get("status"),"voicemail":r.get("voicemail") is True,
                          "answered":bool(r.get("answeredAt")),"conversation":r.get("conversationId")}
        cursor=data.get("next_cursor")
        if not cursor:
            return records,pages
        if cursor in cursors:
            raise ValueError("Repeated routing event cursor")
        cursors.add(cursor)
        params["cursor"]=cursor


def capture(fetch,since,until,config):
    start=stamp()
    line_keys=[r["line"] for r in config["lines"]]
    if len(line_keys)!=len(set(line_keys)):
        raise ValueError("Configured lines share an area code and suffix")
    by_kind={};page_counts={}
    for kind in ("messages","calls"):
        previous,first=events(fetch,kind,since,until)
        for attempt in range(3):
            current,last=events(fetch,kind,since,until)
            if current==previous:break
            previous=current
        else:
            raise ValueError("The event source kept changing. Refresh the fixed window.")
        by_kind[kind]=current
        page_counts[kind]=[first,last]
    rows=sorted([r for v in by_kind.values() for r in v.values()],key=lambda r:(r["at"],r["kind"],r["id"]))
    destinations=defaultdict(dict)
    for r in rows:
        dest=r.pop("destination")
        if r["deal"] and dest:
            group=destinations[r["deal"]]
            if dest not in group:group[dest]=len(group)+1
            r["recipientOnDeal"]=group[dest]
        else:r["recipientOnDeal"]=None
        if r["line"] not in line_keys:
            r["line"]="Unmatched" if r["line"] else None
    return {"schema":1,"started":start,"ended":stamp(),"from":since,"until":until,"pages":page_counts,
            "configRead":config["read"],"rows":rows}


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("config",type=Path)
    ap.add_argument("output",type=Path)
    ap.add_argument("--since",required=True)
    ap.add_argument("--until",required=True)
    ap.add_argument("--private-work",required=True,type=Path)
    args=ap.parse_args()
    os.umask(0o077)
    if args.output.exists():ap.error("Use a fresh output")
    if not instant(args.since)<instant(args.until)<=datetime.now(timezone.utc):
        ap.error("Use a closed past window with an explicit timezone")
    conf=json.loads(args.config.read_text())
    with reader(portfolio=True) as fetch:
        result=capture(paced_reader(fetch,args.private_work),args.since,args.until,conf)
    atomic(args.output,json.dumps(result,separators=(",",":"))+"\n")
    print(f"Verified {len(result['rows'])} call and text records across two full reads per source.")
