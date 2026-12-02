"""Find evidence for seller welcomes and confirmed visits on the current Leo board."""
from datetime import date, datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo

CRIS = "302908da-d375-44a3-a70f-e483eba19658"
SHOW = re.compile(r"\b(showing|buyer (?:visit|tour|walkthrough)|property tour|showingtime)\b", re.I)
STOP = re.compile(r"\b(tentative|propos\w*|pending|awaiting|unconfirmed|not confirmed|not yet confirmed|needs? confirmation|cancel\w*|reschedul\w*|denied|declined|request\w*|if confirmed)\b", re.I)
YES = re.compile(r"\b(confirmed|approved)\b", re.I)
HOLD = re.compile(r"\b(do not (?:contact|call|text)|don't (?:contact|call|text)|no (?:contact|texts?|sms)|dnc|hold off|wait for .{0,35}(?:go.ahead|approval)|do not reach out)\b", re.I)
TIME = re.compile(r"\b(20\d\d-\d\d-\d\d|\d{1,2}/\d{1,2}/20\d\d)\s*(?:at\s*|[,T]\s*)?(\d{1,2})(?::(\d\d))?\s*(am|pm)\b",re.I)

def instant(value):
    if not value: return None
    value=str(value).replace("Z","+00:00")
    if re.search(r"[+-]\d\d$",value): value+=":00"
    at=datetime.fromisoformat(value)
    if at.tzinfo is None: raise ValueError("A timestamp is missing its timezone")
    return at.astimezone(timezone.utc)

def pages(fetch,name,params,field):
    rows=[]; cursors=set()
    while True:
        page=fetch(name,params)
        rows.extend(page[field])
        cursor=page.get("next_cursor")
        if not cursor: return rows
        if cursor in cursors: raise ValueError("Repeated Leo cursor")
        cursors.add(cursor); params={**params,"cursor":cursor}

def signed_file(row):
    name=str(row.get("name") or "").lower()
    return (bool(re.search(r"\b(?:signed|executed)\b",name)) and
            bool(re.search(r"(?:purchase agreement|\bpsa(?:fhb)?\b|purchase and sale)",name)) and
            not re.search(r"\b(?:buyer|preliminary|unsigned|unexecuted|amendment|addendum|draft|partially|partly|pending|not signed)\b",name))

def seller_result(fetch,board,profile,observed):
    lid=board["lead_id"]; lead=profile["lead"]
    files=fetch("leo_lead_files_list",{"id":lid})["files"]
    if len(files)>=500: raise ValueError("Incomplete contract file list")
    signed=sorted(instant(f["created_at"]) for f in files if signed_file(f))
    stage=str(board.get("stage") or "").strip().lower()
    stage_at=instant(lead.get("stage_entered_at")) if stage in {"under contract","welcome call"} else None
    anchors=[(t,label) for t,label in [(stage_at,"stage entry"),(signed[0] if signed else None,"signed agreement upload"),(instant(observed),"first observed on the signed board")] if t]
    if not anchors:return {"state":"Timing unavailable","owner":"Review","summary":"Verify when the seller handoff began."}
    start,label=min(anchors)
    query={"lead_id":lid,"since":start.isoformat(),"limit":100}
    seller=lead.get("contact_id")
    if not seller or seller!=profile["contact"].get("id"):raise ValueError("Primary seller not verified")
    owner=(profile["owners"].get("transaction_coordinator") or {}).get("user_id")
    texts=pages(fetch,"leo_messages_list",{**query,"include_logged":"true"},"messages")
    calls=pages(fetch,"leo_calls_list",query,"calls")
    notes=pages(fetch,"leo_notes_list",{"lead_id":lid,"updated_since":(start-timedelta(days=2)).isoformat(),"limit":100},"notes")
    def on_file(row):
        return row.get("leadId")==lid and row.get("contactId")==seller
    texts=[m for m in texts if on_file(m) and instant(m["createdAt"])>=start]
    calls=[c for c in calls if on_file(c) and instant(c["startedAt"])>=start and c.get("answeredByUserId")==CRIS]
    manual=sorted((m for m in texts if m.get("direction")=="outbound" and m.get("status")=="delivered" and
                   m.get("purpose")=="manual" and not m.get("logged") and not m.get("isReaction") and m.get("body")),key=lambda m:m["createdAt"])
    personal=next((m for m in manual if (m.get("sentBy") or {}).get("id")==CRIS),None)
    rep=(profile["owners"].get("acquisitions") or {}).get("user_id")
    intro=next((m for m in manual if rep and (m.get("sentBy") or {}).get("id")==rep and
                re.search(r"\b(cris|cristian|chris)\b",m["body"],re.I) and
                re.search(r"contact|number|call|reach|text|\d{3}",m["body"],re.I)),None)
    connected=sorted((c for c in calls if c.get("status")=="completed" and c.get("answeredAt") and
                      (c.get("durationSec") or 0)>0 and c.get("voicemail") is False and
                      not re.search(r"voicemail|no.answer|wrong.number",str(c.get("outcome") or ""),re.I)),key=lambda c:c["startedAt"])
    held=any(m.get("isOptOut") for m in texts) or HOLD.search(str(profile.get("tags",[]))) or any(HOLD.search(str(n.get("body") or "")) for n in notes)
    common={"anchor":start.isoformat(),"clock":label,"intro":intro["createdAt"] if intro else None,
            "personal":personal["createdAt"] if personal else None,"connected":connected[0]["startedAt"] if connected else None,
            "attempt":min((c["startedAt"] for c in calls if c.get("direction")=="outbound"),default=None)}
    if not owner: return {**common,"state":"Owner unclear","owner":"Tim","summary":"Confirm who owns the welcome handoff in Leo."}
    if owner!=CRIS: return {**common,"state":"Other coordinator","owner":"Assigned coordinator","summary":"Another coordinator owns this handoff."}
    if held:return {**common,"state":"Check contact hold","owner":"Cris","summary":"Check the contact restriction or hold in Leo before any outreach."}
    if personal:return {**common,"state":"Text delivered","owner":"Cris","summary":"Cris’s personal text reached the primary seller."}
    if connected:return {**common,"state":"Connected call only","owner":"Cris","summary":"Seller call connected. Verify whether the personal welcome text is still needed."}
    return {**common,"state":"Text not recorded","owner":"Cris","summary":"Check the seller handoff. Leo has no delivered personal text from Cris after the recorded handoff."}

MONTH_SLOT=re.compile(r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(20\d\d))?[, ]+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b",re.I)
SHORT_SLOT=re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![/\d])[, ]+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b",re.I)

def explicit_slot(text,zone,as_of=None):
    # An unqualified year is safe only against the source timestamp. A second
    # time or proposed alternative makes the visit ambiguous.
    if len(re.findall(r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b",text,re.I))!=1:return None
    try:
        full=TIME.search(text); month=MONTH_SLOT.search(text); short=SHORT_SLOT.search(text)
        if not (full or month or short) and as_of:
            relative=re.search(r"\b(today|tomorrow)\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b",text,re.I)
            if not relative:return None
            day=instant(as_of).astimezone(zone).date()+timedelta(days=int(relative[1].lower()=="tomorrow"))
            h,minute,meridian=relative[2],relative[3],relative[4]
        elif full:
            day=date.fromisoformat(full[1]) if "-" in full[1] else datetime.strptime(full[1],"%m/%d/%Y").date()
            h,minute,meridian=full[2],full[3],full[4]
        elif month or short:
            base=instant(as_of).astimezone(zone).date() if as_of else None
            if month:
                m=datetime.strptime(month[1][:3],"%b").month; d=int(month[2])
                y=int(month[3]) if month[3] else None
                h,minute,meridian=month[4],month[5],month[6]
            else:
                m,d,y=int(short[1]),int(short[2]),None
                h,minute,meridian=short[3],short[4],short[5]
            if y:day=date(y,m,d)
            elif base:
                possible=[date(year,m,d) for year in (base.year,base.year+1)]
                days=[v for v in possible if base<=v<=base+timedelta(days=30)]
                if len(days)!=1:return None
                day=days[0]
            else:return None
        else:return None
        if not 1<=int(h)<=12:return None
        local=datetime(day.year,day.month,day.day,int(h)%12+(12 if meridian.lower()=="pm" else 0),int(minute or 0),tzinfo=zone)
        if local.replace(fold=1).utcoffset()!=local.utcoffset():return None
        return local.astimezone(timezone.utc)
    except (ValueError,TypeError):return None

def visit_candidates(appointments,signals,zone,now):
    candidates=[]; uncertain=0
    for a in appointments:
        title=a.get("title") or ""; note=a.get("notes") or ""; body=title+" "+note
        if not SHOW.search(body):continue
        if a.get("status") in {"canceled","cancelled","declined","rescheduled"} or STOP.search(body) or "?" in body:continue
        when=instant(a["startAt"])
        if when<now or when>now+timedelta(days=30):continue
        if a.get("status") not in {"approved","confirmed"} and not YES.search(body):uncertain+=1;continue
        candidates.append((when,"confirmed Leo appointment",a["id"]))
    for row in signals:
        body=row.get("body") or ""
        if not SHOW.search(body) or not YES.search(body) or "?" in body or STOP.search(body):continue
        at=explicit_slot(body,zone,row.get("created"))
        if at and now<=at<=now+timedelta(days=30):candidates.append((at,"dated confirmation in Leo",row["id"]))
        elif at is None:uncertain+=1
    return candidates,uncertain

def visit_result(at,raw,zone,now):
    replaced={r.get("replaces_id") for r in raw if r.get("replaces_id")}
    near=[]
    for row in raw:
        if row["id"] in replaced:continue
        t=datetime.fromisoformat(str(row["showing_at"]).replace("Z","+00:00"))
        if t.tzinfo is None:t=t.replace(tzinfo=zone)
        if abs((t.astimezone(timezone.utc)-at).total_seconds())<=300:near.append(row.get("status") or "unknown")
    if not near:return "Missing showing"
    if all(s in {"approved","confirmed","completed"} for s in near):return "Time recorded"
    return "Verify showing status"
