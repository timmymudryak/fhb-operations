"""Monitor a verified cross-file conversation and preserve the actual Leo property on each message."""
import json
from uuid import UUID

from deal_evidence import fingerprint, record_index, review_instant

FEED = "linked_correspondence"


def messages(fetch, link, target):
    start=review_instant(link["since"])
    for field in ("contact","conversation","source","anchor","counterpart"):
        UUID(link[field])
    if link["source"]==target:
        raise ValueError("The linked source must have a different property ID")
    args={"contact_id":link["contact"],"since":link["since"],"include_logged":"true","limit":40}
    seen,cursors,rows=set(),set(),[]
    anchor=False
    while True:
        page=fetch("leo_messages_list",args)
        for row in page["messages"]:
            k=row["id"]
            if k in seen:raise ValueError("Repeated message in linked correspondence")
            seen.add(k)
            if row.get("contactId")!=link["contact"] or row.get("conversationId")!=link["conversation"]:
                continue
            if review_instant(row["createdAt"])<start or row.get("leadId")!=link["source"]:
                continue
            if k==link["anchor"]:
                anchor=row.get("leadId")==link["source"] and fingerprint(row.get("body"))==link["anchorBodyHash"]
            fields=("id","leadId","contactId","conversationId","direction","createdAt","body","status","isOptOut","transcript")
            sender=row.get("sentBy")
            rows.append({**{name:row.get(name) for name in fields},"sender":sender.get("name") if isinstance(sender,dict) else None})
        cursor=page.get("next_cursor")
        if not cursor:break
        if cursor in cursors:raise ValueError("Repeated linked correspondence cursor")
        cursors.add(cursor);args={**args,"cursor":cursor}
    if not anchor:raise ValueError("The confirmed cross-file message or its wording could not be verified")
    return sorted(rows,key=lambda r:r["id"])


def apply_links(fetch, path, details, evidence):
    if not path.is_file():return
    links=json.loads(path.read_text())
    if links.get("schema")!=1:raise ValueError("Unknown correspondence link format")
    groups={}
    for link in links["links"]:
        groups.setdefault(link["target"],[]).append(link)
    for target,refs in groups.items():
        current=evidence.get(target)
        if not current or not current.get("complete"):continue
        try:
            combined={}
            for ref in refs:
                # Require an actual message in the target file and a matching external conversation.
                anchor_page=fetch("leo_messages_list",{"lead_id":target,"since":ref["targetSince"],"include_logged":"true","limit":50})
                seen=set()
                while not any(row["id"]==ref["counterpart"] and row.get("leadId")==target and row.get("contactId")==ref["contact"]
                              and row.get("conversationId")==ref["conversation"] for row in anchor_page["messages"]):
                    cursor=anchor_page.get("next_cursor")
                    if not cursor or cursor in seen:raise ValueError("The target property's conversation evidence could not be verified")
                    seen.add(cursor)
                    anchor_page=fetch("leo_messages_list",{"lead_id":target,"since":ref["targetSince"],"include_logged":"true","limit":50,"cursor":cursor})
                first=messages(fetch,ref,target)
                second=messages(fetch,ref,target)
                if first!=second:raise ValueError("The linked conversation changed during verification")
                for row in second:
                    previous=combined.setdefault(row["id"],row)
                    if previous!=row:raise ValueError("Conflicting copies of linked correspondence")
            data=sorted(combined.values(),key=lambda r:r["id"])
            current["feeds"][FEED]={"sha256":fingerprint(data),"count":len(data)}
            current["fingerprint"]=fingerprint(current["feeds"])
            current["record_index"].update(record_index({FEED:data},target))
            if details is not None:details[target][FEED]=data
        except (KeyError,ValueError,RuntimeError,TimeoutError) as error:
            evidence[target]={"schema":1,"complete":False,"reason":str(error)[:180]}
            if details is not None:details.pop(target,None)
