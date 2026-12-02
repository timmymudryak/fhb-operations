"""Attach a documented showing finish to an existing, approved native visit."""
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
import re
from urllib.request import Request, build_opener
from uuid import UUID

from cris_handoffs import instant, pages
from record_upkeep import CONFLICT, property_zone

SLOT = r"(?P<weekday>Mon|Tue|Wed|Thu|Fri|Sat|Sun),? (?P<day>\d{1,2}/\d{1,2}) (?P<hour>\d{1,2}):(?P<minute>\d{2})\s*(?P<ampm>[AP])M?"
LINK = r"https://home\.appt\.show/[A-Za-z0-9]+"
FINISH = re.compile(r"The agent indicated that their "+SLOT+r" Showing on your property is finished\. More info "+LINK,re.I)
CONFIRM = re.compile(r"SHOWING CONF "+SLOT+r"\s*-\s*\d{1,2}:\d{2}(?:\s*[AP]M?)?\s*\n(?P<address>[^\n]+)\nInfo: "+LINK,re.I)
MISSED_VISIT = re.compile(
    r"\b(?:turned (?:them |him |her |both )?away|denied (?:entry|access)|"
    r"(?:no[ -]?one|nobody) (?:came|showed|arrived)|no[ -]show(?:ed)?|"
    r"(?:did not|didn.t|never) (?:show(?: up)?|come|arrive|get in)|"
    r"(?:could not|couldn.t|couldnt|unable to) (?:get in|enter)|refused (?:entry|access))\b", re.I
)


def reported_missed_visits(messages, lead, contact, start, end):
    return [row["id"] for row in messages
            if row.get("leadId") == lead and row.get("contactId") == contact
            and row.get("direction") == "inbound" and row.get("status") == "received"
            and not row.get("logged") and not row.get("isReaction")
            and start <= instant(row["createdAt"]) <= end
            and MISSED_VISIT.search(row.get("body") or "")]


def clean(s):
    return " ".join((s or "").casefold().strip().rstrip(".").split())
def address_key(text):
    parts=clean(text).split(",")
    if len(parts)!=2:return None
    street=parts[0].split()
    if not street or not parts[1].strip():return None
    endings={"road":"rd","street":"st","avenue":"ave","drive":"dr","lane":"ln","court":"ct","boulevard":"blvd"}
    street[-1]=endings.get(street[-1].rstrip("."),street[-1].rstrip("."))
    return " ".join(street),parts[1].strip()
def trusted(row, sender):
    return (row.get("direction")=="inbound" and row.get("status")=="received" and not row.get("logged")
            and not row.get("isReaction") and not row.get("isOptOut") and row.get("contactId")==sender["contact"]
            and row.get("fromE164")==sender["from"] and row.get("toE164")==sender["to"]
            and row.get("conversationId")==sender["conversation"] and row.get("id") and row.get("createdAt"))
def slot_matches(m,when):
    return (when.strftime("%a").lower()==m["weekday"].lower() and m["day"]==f"{when.month}/{when.day}"
            and int(m["hour"])==int(when.strftime("%I")) and m["minute"]==when.strftime("%M")
            and m["ampm"].upper()==when.strftime("%p")[0])
def matching(rows,finish,board):
    m=FINISH.fullmatch(finish["body"].strip())
    if not m:return
    ft=instant(finish["createdAt"])
    confirms=[]
    for row in rows:
        c=CONFIRM.fullmatch((row.get("body") or "").replace("\r","").strip())
        if c and c["weekday"].lower()==m["weekday"].lower() and [c[x].lower() for x in ("day","hour","minute","ampm")]==[m[x].lower() for x in ("day","hour","minute","ampm")] and ft-timedelta(days=14)<=instant(row["createdAt"])<=ft:
            confirms.append((row,c["address"]))
    addresses={address_key(a) for _,a in confirms}
    if len(addresses)!=1 or None in addresses:return
    addr=addresses.pop()
    # The feed can carry several properties. A conflicting thread event holds the slot.
    since=min(instant(r["createdAt"]) for r,_ in confirms)
    if any(instant(r["createdAt"])>=since and CONFLICT.search(r.get("body") or "") for r in rows):return
    candidates=[]
    for r in board["deals"]:
        line=r.get("address") or ""
        parts=line.split(",")
        if len(parts)>=2 and address_key(",".join(parts[:2]))==addr:candidates.append(r["lead_id"])
    if len(candidates)!=1:return
    return candidates[0],m,confirms[-1][0]
def proof(fetch,board,rows,finish,sender,now):
    match=matching(rows,finish,board)
    if not match:return
    lid,m,confirmation=match
    profile=fetch("leo_lead_get",{"id":lid});lead=profile["lead"]
    if profile.get("lead_id")!=lid or lead.get("archived_at") or lead.get("property_unit"):return
    c=CONFIRM.fullmatch(confirmation["body"].replace("\r","").strip())
    if address_key(c["address"])!=address_key((lead.get("property_line1") or "")+", "+(lead.get("property_city") or "")):return
    zone=property_zone(lead)
    if not zone:return
    rows_native=fetch("leo_lead_showings_list",{"id":lid})["showings"]
    exact=[]
    for r in rows_native:
        wall=datetime.fromisoformat(r["showing_at"]).replace(tzinfo=zone)
        if slot_matches(m,wall) and wall.utcoffset()==wall.replace(fold=1).utcoffset() and timedelta(0)<=instant(finish["createdAt"])-wall<=timedelta(hours=5):
            exact.append((r,wall))
    if len(exact)!=1:return
    r,wall=exact[0]
    if r.get("lead_id")!=lid or r["status"]!="approved" or any(o.get("replaces_id")==r["id"] for o in rows_native):return
    if r.get("platform") not in (None,"","ShowingTime") or r.get("note") or r.get("notes"):return
    msgs=pages(fetch,"leo_messages_list",{"lead_id":lid,"since":(wall-timedelta(days=14)).isoformat(),"limit":200},"messages")
    date=wall.strftime("%B ")+str(wall.day)+wall.strftime(", %Y")
    local=wall.strftime("%I:%M %p").lstrip("0")
    seller=profile["contact"]["id"]
    seller_msgs=[x for x in msgs if x.get("leadId")==lid and x.get("contactId")==seller and not x.get("logged") and not x.get("isReaction")]
    sent=[x for x in seller_msgs if x.get("direction")=="outbound" and x.get("status")=="delivered"
          and instant(x["createdAt"])<=wall and "showing" in clean(x.get("body")) and date.lower()+" "+local.lower() in clean(x.get("body"))
          and not re.search(r"\?|\b(if|maybe|tentative|cancel\w*|reschedul\w*|photo\w*|inspect\w*)\b",x.get("body") or "",re.I)]
    if not sent:return
    if any(CONFLICT.search(x.get("body") or "") for x in seller_msgs if min(instant(y["createdAt"]) for y in sent)<=instant(x["createdAt"])<=instant(finish["createdAt"])):return
    if reported_missed_visits(seller_msgs, lid, seller, wall-timedelta(hours=1), min(now, wall+timedelta(hours=36))):
        return
    refs=[confirmation["id"],finish["id"],sent[0]["id"]]
    note=wall.strftime("%Y-%m-%d %H:%M %Z")+". ShowingTime reported the agent marked the buyer showing finished. Leo messages "+", ".join(refs)+"."
    extra=sender.get("reviewed_feedback",{}).get(finish["id"])
    if extra:
        same=next((x for x in msgs if x.get("id")==extra["id"] and x.get("leadId")==lid and x.get("contactId")==extra["contact"] and x.get("direction")=="inbound" and x.get("status")=="received" and not x.get("logged") and not x.get("isReaction")),None)
        if same and hashlib.sha256(same["body"].encode()).hexdigest()==extra["sha256"]:
            note=extra["note"];refs.append(same["id"])
    patch={"note":note}
    if r.get("platform") in (None,""):patch["platform"]="ShowingTime"
    return lid,r,patch,refs
def update(lid,sid,patch):
    from leo_http import SameOriginOnly,endpoint,key_from_file
    url=endpoint("leo_lead_showings_list",{"id":lid})+"/"+str(UUID(sid))
    req=Request(url,data=json.dumps(patch).encode(),method="PATCH",headers={"X-Leo-Api-Key":key_from_file(Path("/srv/fhb/keys/leo-showings")),"Content-Type":"application/json","Accept":"application/json"})
    with build_opener(SameOriginOnly()).open(req,timeout=35) as response:return json.load(response)
def maintain(folder,fetch,board,now,read,save):
    sender=read(folder/"showing-provider.json",{})
    if not sender:return {"state":"Provider not enrolled"}
    path=folder/"showing-outcomes.json";book=read(path,{})
    rows=pages(fetch,"leo_messages_list",{"contact_id":sender["contact"],"since":(now-timedelta(days=14)).isoformat(),"limit":200},"messages")
    rows=[r for r in rows if trusted(r,sender)]
    for row in rows:
        if not FINISH.fullmatch((row.get("body") or "").strip()) or instant(row["createdAt"])<now-timedelta(days=3):continue
        if row["id"] in book:continue
        result=proof(fetch,board,rows,row,sender,now)
        if not result:continue
        lid,prior,patch,refs=result
        candidate={"lead":lid,"showing":prior["id"],"at":now.isoformat(),"before":prior,"patch":patch,"sources":refs,"state":"Pending"}
        book[row["id"]]=candidate;save(path,book)
        update(lid,prior["id"],patch)
    for entry in book.values():
        if entry["state"]!="Pending":continue
        native=fetch("leo_lead_showings_list",{"id":entry["lead"]})["showings"]
        after=next((r for r in native if r["id"]==entry["showing"]),None)
        if not after:continue
        if any(after.get(k)!=v for k,v in entry["patch"].items()):continue
        if any(after.get(k)!=v for k,v in entry["before"].items() if k not in {"note","notes","platform"}):continue
        entry.update(state="Verified",after=after,verified_at=now.isoformat());save(path,book)
    # New seller feedback can follow an otherwise valid platform completion.
    # Keep the native history and surface the contradiction in the private ledger.
    finishes = {r["id"]: r for r in rows}
    for finish_id, entry in book.items():
        finish = finishes.get(finish_id)
        if entry["state"] != "Verified" or not finish:
            continue
        ended = instant(finish["createdAt"])
        if now - ended > timedelta(days=3):
            continue
        profile = fetch("leo_lead_get", {"id": entry["lead"]})
        if profile.get("lead_id") != entry["lead"]:
            continue
        seller = profile["contact"]["id"]
        zone = property_zone(profile["lead"])
        if not zone:
            continue
        visit = datetime.fromisoformat(entry["before"]["showing_at"]).replace(tzinfo=zone)
        messages = pages(fetch, "leo_messages_list", {"lead_id": entry["lead"], "since": (visit-timedelta(hours=1)).isoformat(), "limit": 200}, "messages")
        refs = reported_missed_visits(messages, entry["lead"], seller, visit-timedelta(hours=1), min(now, visit+timedelta(hours=36)))
        if refs and sorted(set(refs)) != entry.get("review_sources"):
            entry["review_sources"] = sorted(set(refs))
            entry["review_reason"] = "Seller reported a missed visit near the recorded event. Verify which slot was affected."
            save(path, book)
    return {"review":sum(bool(e.get("review_sources")) for e in book.values()),"checked":now.isoformat(),"verified":sum(e["state"]=="Verified" for e in book.values()),"pending":sum(e["state"]=="Pending" for e in book.values())}
