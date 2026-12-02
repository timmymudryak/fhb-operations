"""Maintain confirmed showing times and a private view of live TC checklists."""
import json
import re
from datetime import timedelta
from pathlib import Path
from urllib.request import Request, build_opener
from uuid import UUID
from zoneinfo import ZoneInfo

from cris_handoffs import SHOW, STOP, YES, explicit_slot, instant, pages, visit_result

# Properties in split-zone states require a time zone on the Leo record.
SINGLE_ZONE = {"NC":"America/New_York", "SC":"America/New_York", "GA":"America/New_York",
               "VA":"America/New_York", "NJ":"America/New_York", "NY":"America/New_York",
               "OH":"America/New_York", "PA":"America/New_York", "MA":"America/New_York",
               "WA":"America/Los_Angeles", "CA":"America/Los_Angeles", "IL":"America/Chicago",
               "MN":"America/Chicago", "WI":"America/Chicago", "OK":"America/Chicago",
               "AR":"America/Chicago", "MO":"America/Chicago", "CO":"America/Denver"}
EXCLUDE = re.compile(r"\b(photo\w*|apprais\w*|inspect\w*|final walk\w*|open house|not|never|could|might|maybe|unless|instead|previous|earlier|originally|moved|different property|denies|withdraw\w*|called off|hold off|wrong|can't|cannot|won't|unavailable|declin\w*)\b|\?",re.I)
SELLER_OK = re.compile(r"\b(?:seller|owner)\s+(?:has\s+)?(?:approved|confirmed)\s+(?:the\s+|this\s+|a\s+)?(?:buyer\s+)?(?:showing|tour|visit)\b|\b(?:showing|tour|visit)\s+(?:was\s+)?(?:confirmed|approved)\s+by\s+(?:the\s+)?(?:seller|owner)\b",re.I)
PLATFORM = re.compile(r"\b(showingtime|showingsmart)\b",re.I)
CONFLICT = re.compile(r"\b(cancel\w*|reschedul\w*|called off|declin\w*|do not come|cannot make|can't make|moved to|change (?:of |the )?time)\b",re.I)


def property_zone(lead):
    name = lead.get("timezone") or SINGLE_ZONE.get(str(lead.get("property_state") or "").upper())
    return ZoneInfo(name) if name else None


def safe_confirmation(text, primary_seller=False):
    if not text or EXCLUDE.search(text) or STOP.search(text) or CONFLICT.search(text):
        return False
    if (not SHOW.search(text) or re.search(r"\b(if|but|except|another|previously|only if|hold|not|no|can you|can we|let me know)\b|n[’']t\b",text,re.I)
        or re.search(r"\b(?:PST|PDT|EST|EDT|CST|CDT|MST|MDT|UTC|GMT|ET|CT|MT|PT|eastern|central|pacific|mountain)\b",text,re.I)):
        return False
    if SELLER_OK.search(text):
        return True
    direct=re.search(r"\b(?:(?:I (?:have )?)?(?:approved?|confirmed?) (?:the |this |a )?(?:buyer )?(?:showing|tour|visit)|(?:showing|tour|visit) (?:is |was )?(?:confirmed|approved))\b",text,re.I)
    if primary_seller and direct:
        return True
    # On a native confirmed appointment the slot itself is confirmed, but only
    # explicit approval establishes the seller's answer on Listing Management.
    return bool(PLATFORM.search(text) and (re.search(r"\b(?:showing (?:is )?(?:confirmed|approved)|confirmed showing)\b",text,re.I)
        or re.search(r"\bshowing scheduled[.!].+?[.!]\s*confirmed[.!]?(?:\s|$)",text,re.I)))


SHORT_YES=re.compile(r"(?:yes|yes please|yes that(?:'s| is) fine|that(?:'s| is) fine|confirmed|approved|that works|yes that works|yes confirmed)[.! ]*",re.I)
ASK=re.compile(r"\b(?:please confirm|can (?:you|we) confirm|does (?:that|this) (?:time )?work|is (?:that|this) (?:time )?(?:ok|okay)|can (?:we|they|the buyer) (?:show|visit|tour|come))\b",re.I)

def seller_pairs(messages,lead,seller,zone,now):
    """Match an explicit seller reply only to the immediately preceding question."""
    streams={}
    for r in messages:
        if r.get('leadId')!=lead or r.get('contactId')!=seller or not r.get('conversationId'):continue
        streams.setdefault(r['conversationId'],[]).append(r)
    found=[]
    for rows in streams.values():
        rows.sort(key=lambda r:instant(r['createdAt']))
        for ask,reply in zip(rows,rows[1:]):
            if ask.get('direction')!='outbound' or ask.get('status')!='delivered' or reply.get('direction')!='inbound':continue
            if any(r.get('logged') or r.get('isReaction') or r.get('isOptOut') for r in (ask,reply)):continue
            if not ask.get('toE164') or not ask.get('fromE164') or (ask['toE164'],ask['fromE164'])!=(reply.get('fromE164'),reply.get('toE164')):continue
            words=ask.get('body') or ''
            if not SHOW.search(words) or not ASK.search(words) or not SHORT_YES.fullmatch((reply.get('body') or '').strip()):continue
            if EXCLUDE.search(words.replace('?','')) or CONFLICT.search(words) or re.search(r"\b(or|instead|if|except|other property|PST|EST|CST|MST|EDT|CDT|PDT|MDT|UTC|eastern|central|pacific|mountain)\b",words,re.I):continue
            if words.count('?')>1 or len(words)>350 or re.search(r"\b(?:call|offer|contract|photos?|appraisal)\b",words,re.I):continue
            start=instant(ask['createdAt']);end=instant(reply['createdAt'])
            if not timedelta(0)<end-start<=timedelta(hours=12):continue
            at=explicit_slot(words,zone,ask['createdAt'])
            if at and now<=at<=now+timedelta(days=30):
                found.append({'lead':lead,'ref':reply['id'],'request':ask['id'],'at':at.isoformat(),'zone':zone.key,
                              'approval':True,'recorded':reply['createdAt'],'platform':None,'source':'seller reply to dated showing request'})
    return found


def tc_snapshot(board, previous, now):
    templates={t["slug"]:t["checklist"] for t in board["deal_types"]}
    result={}
    for deal in board["deals"]:
        lead=deal["lead_id"]
        raw=deal.get("checklist") or {}
        template=templates.get(deal.get("deal_type"),[])
        if not isinstance(raw,dict):
            raise ValueError("Unexpected checklist format")
        steps={}
        for s in template:
            if not s.get("active"):
                continue
            flag=s.get("applies_when")
            if flag and not (flag in {"double_close","flat_fee"} and deal.get(flag) is True):
                continue
            value=raw.get(s["slug"])
            steps[s["slug"]]={"label":s["label"],"completion":value if isinstance(value,dict) and value.get("done_at") else None}
        result[lead]={"address":deal["address"],"type":deal.get("deal_type"),"owner":deal.get("tc"),
                      "steps":steps,"frozen":{k:v for k,v in raw.items() if k not in steps}}
    events=list(previous.get("changes",[]))
    old=previous.get("files",{})
    for lid,file in result.items():
        if lid not in old:continue
        for slug,step in file["steps"].items():
            prior=old[lid]["steps"].get(slug)
            if prior and prior["completion"]!=step["completion"]:
                events.append({"at":now.isoformat(),"lead":lid,"step":slug,"before":prior["completion"],"after":step["completion"]})
    return {"checked":now.isoformat(),"files":result,"changes":events[-2000:]}


def write_showing(lid, body):
    from leo_http import endpoint,key_from_file,SameOriginOnly
    key=key_from_file(Path("/srv/fhb/keys/leo-showings"))
    url=endpoint("leo_lead_showings_list",{"id":lid})
    req=Request(url,data=json.dumps(body).encode(),method="POST",
                headers={"X-Leo-Api-Key":key,"Content-Type":"application/json","Accept":"application/json"})
    with build_opener(SameOriginOnly()).open(req,timeout=40) as response:
        return json.load(response)


def reconcile_showing(lid, slot, fetch, create, ledger, persist, now):
    """Never recreate a human move/deletion or retry a POST with unknown outcome."""
    ref=str(UUID(slot["ref"]))
    at=instant(slot["at"])
    zone=ZoneInfo(slot["zone"])
    when=at.astimezone(zone)
    wall=when.strftime("%Y-%m-%dT%H:%M")
    if at < now or when.second or when.microsecond or when.utcoffset()!=when.replace(fold=1).utcoffset():
        return "Review time"
    key=lid+":"+wall
    native=fetch("leo_lead_showings_list",{"id":lid})["showings"]
    exact=[r for r in native if r.get("showing_at")==wall]
    matching=[r for r in exact if r.get("status")=="approved" and not any(x.get("replaces_id")==r["id"] for x in native)]
    before=ledger.get(key)
    if before:
        found=next((r for r in matching if r["id"]==before.get("id") or
                    (not before.get("id") and r.get("note")==before["note"])),None)
        if found:
            if before["state"]!="Verified":
                before.update(state="Verified",id=found["id"]);persist()
            return "Verified"
        return "Review prior attempt or human change"
    if exact or visit_result(at,native,zone,now)!="Missing showing":
        return "Already recorded" if matching else "Review existing time"
    if any(other.get("reference")==ref for other in ledger.values()):
        return "Review changed source"
    if not slot.get("approval"):
        return "Review seller approval"
    note="FHB Operations. Confirmed buyer showing. Leo source "+ref+"."
    if slot.get("request"):note+=" Showing request "+str(UUID(slot["request"]))+"."
    record={"reference":ref,"note":note,"state":"Pending","at":now.isoformat(),"id":None}
    ledger[key]=record
    persist()
    body={"showing_at":wall,"status":"approved","note":note}
    if slot.get("platform"):body["platform"]=slot["platform"]
    response=create(lid,body)
    if response.get("ok") is not True or response.get("lead_id")!=lid or not response.get("showing_id"):
        raise ValueError("Unverified Leo showing response")
    record.update(id=str(UUID(response["showing_id"])),created=response.get("created"),warnings=[x.get("code") for x in response.get("warnings",[])])
    persist()
    native=fetch("leo_lead_showings_list",{"id":lid})["showings"]
    if not any(r.get("id")==record["id"] and r.get("status")=="approved" and r.get("showing_at")==wall
               and (not record["created"] or r.get("note")==note) for r in native):
        return "Review readback"
    record["state"]="Verified"
    persist()
    return "Verified"

# Exact, affirmative statements in a file's team notes. Each names one milestone.
# The native checkbox remains authoritative. Passive evidence is kept separately.
TC_RECEIPTS = [
    (("welcome_call","client_care_call"),r"(?:completed (?:the )?welcome call with (?:the )?seller|welcome call (?:with (?:the )?seller )?completed)"),
    (("seller_intake_form","complete_seller_intake_form"),r"(?:completed seller intake form received|seller intake form completed and received)"),
    (("photos_completed_and_received","photos_and_property_access_ready"),r"(?:listing photos completed and received|listing photos received from (?:the )?photographer)"),
    (("cma_received_and_reviewed",),r"(?:agent(?:'s)? cma received and reviewed|cma received and reviewed)"),
    (("property_listed",),r"(?:property (?:is now |went )?live on (?:the )?mls|listing (?:is now |went )?live on (?:the )?mls)"),
]

def tc_evidence(snapshot, notes, appointments, now):
    findings={}
    for lid,file in snapshot["files"].items():
        if file["type"] not in {"novation","assignment"}:
            continue
        supported={}
        for row in notes.get(lid,[]):
            if row.get("leadId")!=lid or not row.get("id"):continue
            body=(row.get("body") or "").strip()
            # Freeform notes can contain copied, conditional, or conflicting history.
            # Only a standalone, definite statement is proof for this overlay.
            for slugs,pattern in TC_RECEIPTS:
                if re.fullmatch(pattern+r"[.!]?",body,re.I):
                    for slug in slugs:supported[slug]={"kind":"Leo team note","id":row["id"]}
        for a in appointments:
            if a.get("leadId")!=lid or a.get("status") in {"canceled","cancelled","rescheduled","declined"}:continue
            title=a.get("title") or ""
            if (re.fullmatch(r"(?:confirmed )?(?:agent|listing) photo (?:appointment|shoot)(?: confirmed)?",title,re.I)
                and not (STOP.search(a.get("notes") or "") or CONFLICT.search(a.get("notes") or ""))
                and a.get("status") in {"scheduled","confirmed","approved"} and instant(a["startAt"])>=now):
                supported["agent_photo_appointment_scheduled"]={"kind":"Leo appointment","id":a["id"]}
        for slug,ref in supported.items():
            if slug in file["steps"] and not file["steps"][slug]["completion"]:
                findings[lid+":"+slug]={"lead":lid,"step":slug,**ref}
    return findings


def fresh_slot(fetch,lid,slot,now):
    """Re-read the source and surrounding changes on this file before writing."""
    lookback=(now-timedelta(days=36)).isoformat()
    profile=fetch("leo_lead_get",{"id":lid})
    if profile["lead_id"]!=lid or profile["lead"].get("archived_at"):return False
    zone=property_zone(profile["lead"])
    if not zone or zone.key!=slot["zone"]:return False
    notes=pages(fetch,"leo_notes_list",{"lead_id":lid,"updated_since":lookback,"limit":100},"notes")
    messages=pages(fetch,"leo_messages_list",{"lead_id":lid,"since":lookback,"limit":100},"messages")
    appointments=pages(fetch,"leo_appointments_list",{"lead_id":lid,"from":now.isoformat(),"limit":100},"appointments")
    ref=slot["ref"]
    at=instant(slot["at"])
    related={profile["contact"]["id"]}|{c.get("contact_id") for c in profile.get("related_contacts",[]) if c.get("role") in {"realtor","agent","seller","buyer"}}
    eligible=False
    if slot.get('request'):
        eligible=any(r['ref']==ref and r['request']==slot['request'] and instant(r['at'])==at
                     for r in seller_pairs(messages,lid,profile['contact']['id'],zone,now))
    for row in appointments:
        if row.get("leadId")!=lid:continue
        body=(row.get("title") or "")+" "+(row.get("notes") or "")
        if abs((instant(row["startAt"])-at).total_seconds())>300:continue
        if row.get("status") in {"declined","canceled","cancelled","rescheduled"} or CONFLICT.search(body):return False
        if row["id"]==ref and safe_confirmation(body):eligible=True
    for row in notes+messages:
        if row.get("leadId")!=lid:continue
        body=row.get("body") or ""
        is_message="direction" in row
        if is_message and (row.get("logged") or row.get("isReaction") or row.get("contactId") not in related):continue
        other=explicit_slot(body,zone,row.get("createdAt"))
        if CONFLICT.search(body) and (other is None or other==at):
            created=instant(row.get("updatedAt") or row.get("createdAt"))
            if created is None or created>=instant(slot["recorded"]):return False
        if row.get("id")!=ref or other!=at:continue
        if is_message and row.get("direction")!="inbound":continue
        primary=is_message and row.get("contactId")==profile["contact"]["id"]
        eligible=safe_confirmation(body,primary_seller=primary)
    return eligible
