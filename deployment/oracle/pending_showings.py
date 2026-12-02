"""Record a single buyer showing request and its primary seller's explicit reply."""
from datetime import datetime, timedelta, timezone
import re
from uuid import UUID

from cris_handoffs import instant, pages
from record_upkeep import property_zone, write_showing
from showing_outcomes import update as update_showing

DAY = r"(?P<day>monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
TIME = r"(?P<hour>1[0-2]|[1-9])(?::(?P<minute>[0-5]\d))?\s*(?P<meridian>am|pm)?"
SLOT = DAY + r"\s+(?:at\s+)?" + TIME
WEEK = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
AGENT = re.compile(
    r"(?:i (?:have|have got)|we have|have) (?:a |an |some )?(?P<party>buyer|buyers|someone) "
    r"(?:asking|wanting|who wants|looking) to (?:see|tour|view) "
    r"(?P<street>[\w .'-]+?) (?:on )?" + SLOT + r"[.!?]?", re.I)
ASK = re.compile(
    r"(?:(?:hey|hi) (?P<name>[\w'-]+)[,.!]\s*)?(?:we (?:have|received)|there is|there's) "
    r"(?:a |an )?(?:buyer )?(?:showing|walkthrough|tour) request for " + SLOT +
    r"[.,!]?\s*(?:can you (?:please )?confirm|does (?:that|this) (?:time )?work(?: for you)?|is that (?:ok|okay))\?", re.I)
BUYER_QUESTION = re.compile(r"(?:ok(?:ay)?[,. ]+checking[,. ]+)?what (?:type|kind) of buyer (?:are they|is (?:it|this))\?", re.I)
ANSWER = {
    "approved": re.compile(r"(?:yes(?:[, ]+(?:that works(?: for me)?|that is fine|confirmed|please))?|that works(?: for me)?|confirmed|approved)[.! ]*", re.I),
    "declined": re.compile(r"(?:no(?:[, ]+(?:that (?:does not|doesn't|won't) work(?: for me)?|sorry))?|(?:that|that time) (?:doesn't|does not|won't) work(?: for me)?|declined)[.! ]*", re.I),
}
CONCERN = re.compile(r"\b(?:showings?|visits?|walk.?through|tour|buyers?|inspect\w*|apprais\w*|photos?|shoot|contractor|cancel\w*|reschedul\w*|instead|change(?:d)?|moved|confirm\w*|another|different|later|earlier|no longer|come by|access)\b", re.I)
EXCLUDED_CONTEXT = re.compile(r"\b(?:inspect\w*|apprais\w*|photos?|photograph\w*|shoot|contractor|final|agent.only|agent preview|broker tour|open house|appraiser|surveyor|cancel\w*|reschedul\w*|instead|moved|correction|different property)\b", re.I)
HISTORY = timedelta(days=8)
def current_answer(recorded, now, zone):
    return instant(recorded).astimezone(zone).date() == now.astimezone(zone).date()

def text(row):
    return " ".join((row.get("body") or "").replace("’", "'").strip().split())

def street_key(value):
    pieces = value.casefold().strip(" .").split()
    if not pieces:
        return ""
    ending = {"road":"rd","street":"st","lane":"ln","drive":"dr","avenue":"ave","court":"ct","place":"pl","boulevard":"blvd"}
    pieces[-1] = ending.get(pieces[-1], pieces[-1])
    return " ".join(pieces)

def street_fits(words, lead, board):
    full = street_key(lead.get("property_line1") or "")
    short = re.sub(r"^\d+[a-z]?\s+", "", full)
    reported = street_key(words)
    if not short or short == full or reported not in {full, short}:
        return False
    def same_address(deal):
        other = street_key((deal.get("address") or "").split(",")[0])
        return (other if reported == full else re.sub(r"^\d+[a-z]?\s+", "", other)) == reported
    return [r.get("lead_id") for r in board["deals"] if same_address(r)] == [lead["id"]]

def local_slot(match, recorded, zone, meridian):
    day = instant(recorded).astimezone(zone).date()
    day += timedelta(days=(WEEK.index(match["day"].lower()) - day.weekday()) % 7)
    hour = int(match["hour"]) % 12 + (12 if meridian.lower() == "pm" else 0)
    when = datetime(day.year, day.month, day.day, hour, int(match["minute"] or 0), tzinfo=zone)
    if when.utcoffset() != when.replace(fold=1).utcoffset():
        return None
    return when

def manual(row, direction, contact, lead, phones, office, coordinator, *, other_property_photos=False):
    if (row.get("leadId") != lead or row.get("contactId") != contact or row.get("direction") != direction
            or row.get("purpose") != "manual" or row.get("logged") is not False or row.get("isReaction") is not False
            or row.get("isOptOut") is not False or row.get("errorCode") or (row.get("media") and not other_property_photos)
            or not row.get("conversationId") or not row.get("id") or not row.get("createdAt")
            or not office or not re.fullmatch(r"\+[1-9]\d{7,14}", office)):
        return False
    if direction == "inbound":
        return row.get("status") == "received" and row.get("fromE164") in phones and row.get("toE164") == office
    return (row.get("status") == "delivered" and row.get("toE164") in phones and row.get("fromE164") == office
            and (row.get("sentBy") or {}).get("id") == coordinator)

def identity(profile, board):
    lead = profile["lead"]
    lid = profile["lead_id"]
    active = [r for r in board["deals"] if r.get("lead_id") == lid]
    seller = profile.get("contact") or {}
    tc = (profile.get("owners", {}).get("transaction_coordinator") or {}).get("user_id")
    if (len(active) != 1 or active[0].get("stuck") is not False or not profile.get("property_address") or active[0].get("address") != profile["property_address"]
            or lead.get("id") != lid or lead.get("archived_at") or lead.get("property_unit")
            or profile.get("board", {}).get("slug") != "transaction" or profile.get("stage", {}).get("category") != "active"
            or not seller.get("id") or seller.get("id") != lead.get("contact_id") or seller.get("contact_type") != "seller"
            or not tc or tc != lead.get("tc_assigned_to")):
        return None
    phones = {r["e164"] for r in profile.get("phones", []) if r.get("is_primary") is True and not r.get("bad_at") and r.get("e164")}
    if len(phones) != 1:
        return None
    zone = property_zone(lead)
    return (lid, seller, phones, tc, zone) if zone else None

def note_for(request):
    return (request["wall"] + " " + request["zone"] + ". Buyer showing requested by linked agent "
            + request["agent_name"] + ". Primary seller asked to confirm. Leo messages "
            + request["agent_source"] + " and " + request["request_source"] + ".")

def foreign_agent_context(rows, board, profile, agent, agent_phones, office, ask):
    """Recognize a short, explicitly named second-property exchange on a shared agent thread.

    The subject mention can only be an unspecific internal acknowledgement. It
    contributes no approval. Unattributed answers, times and changed plans hold.
    """
    subject = profile["lead"]
    subject_name = re.sub(r"^\d+[a-z]?\s+", "", street_key(subject["property_line1"]))
    owners = {r.get("user_id") for r in profile.get("owners", {}).values() if isinstance(r,dict)}
    addresses = {d["lead_id"]:d["address"].split(",")[0] for d in board["deals"]}
    foreign = [r for r in rows if r.get("leadId") != subject["id"]]
    refs = []
    for index, row in enumerate(foreign):
        lid = row.get("leadId")
        if (lid not in addresses or row.get("contactId") != agent["contactId"] or
                row.get("conversationId") != agent["conversationId"] or instant(row["createdAt"]) <= instant(ask["createdAt"])):
            return []
        street = re.sub(r"^\d+[a-z]?\s+", "", street_key(addresses[lid]))
        if not street_fits(street, {"id":lid,"property_line1":addresses[lid]}, board) or street == subject_name:
            return []
        sender = (row.get("sentBy") or {}).get("id")
        if row["direction"] == "outbound" and sender in owners and manual(row,"outbound",agent["contactId"],lid,agent_phones,office,sender):
            parts = re.split(r"\n\s*\n",(row.get("body") or "").strip(),maxsplit=1)
            if len(parts) != 2 or not re.fullmatch(r"yes on "+re.escape(subject_name)+r"[.!]?",parts[0].strip(),re.I):
                return []
            second = parts[1]
            if not re.search(r"\b"+re.escape(street)+r"\b",second,re.I):
                return []
        elif index and manual(row,"inbound",agent["contactId"],lid,agent_phones,office,None,other_property_photos=True):
            if any(m.get("kind") != "image" or m.get("contentType") not in {"image/jpeg","image/png"}
                   for m in row.get("media", [])):
                return []
            previous = foreign[index-1]
            if (previous["direction"] != "outbound" or previous.get("leadId") != lid or
                    instant(row["createdAt"])-instant(previous["createdAt"]) > timedelta(minutes=30)):
                return []
            second = text(row)
            if not re.search(r"\b(?:locks?|lockbox|photos?|kitchen|bathroom|title|payoffs?)\b",second,re.I):
                return []
        else:
            return []
        if re.search(r"\b"+re.escape(subject_name)+r"\b",second,re.I) or re.search(
                r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|tomorrow|noon|midnight|"
                r"confirm\w*|approv\w*|declin\w*|cancel\w*|reschedul\w*|instead|appointment|showing|inspection|walkthrough)\b|"
                r"\d{1,2}(?::\d{2}|\s*[ap]m)|\d{1,2}/\d{1,2}",second,re.I):
            return []
        refs.append({k:row[k] for k in ("id","leadId","contactId","direction","conversationId","createdAt","body")})
    return refs

REPORT_ANSWER = re.compile(
    r"(?:hi (?P<greeting>[\w'-]+), )?(?P<yes>yes[, ]+(?:that would be fine|that works|that is fine))[,.! ]+"
    r"(?:question[, ]+what was wrong with the (?:chimney|roof|furnace|foundation)\? )?"
    r"(?:is there a possibility i can get|could you send me|can i get) a copy of the "
    r"(?:inspection|chimney|roof|foundation) report\?", re.I)
REPORT_TAIL = [
    ("inbound",r"and i'll give you a call in a little bit[. !]*"),
    ("outbound",r"yes[, ]+let me look at my email and retrieve it[. !]*"),
    ("inbound",r"great[, ]+thanks[. !]*"),
]

def separate_report_exchange(rows, ask, seller, lid, phones, office, coordinator):
    """The question about an existing report begins after a complete assent.

    Only the immediately following documented document-retrieval exchange is
    separate. Requests to schedule an inspection or alter access never match.
    """
    same = [r for r in rows if r.get("conversationId") == ask["conversationId"]]
    if not same or len(same) > 1+len(REPORT_TAIL):
        return None, []
    reply = same[0]
    match = REPORT_ANSWER.fullmatch(text(reply))
    name = ((ask.get("sentBy") or {}).get("name") or "").casefold().split()
    greetings = set(name[:1])
    if greetings & {"cris","cristian","chris","christian"}:
        greetings.update({"cris","chris"})
    if (not match or (match["greeting"] and match["greeting"].casefold() not in greetings)
            or not manual(reply,"inbound",seller,lid,phones,office,coordinator)):
        return None, []
    last = instant(reply["createdAt"])
    for row,(direction,pattern) in zip(same[1:],REPORT_TAIL):
        at = instant(row["createdAt"])
        if (not last < at <= instant(reply["createdAt"])+timedelta(minutes=5)
                or not re.fullmatch(pattern,text(row),re.I)
                or not manual(row,direction,seller,lid,phones,office,coordinator)):
            return None, []
        last = at
    return reply, same[1:]

def verify_pair(fetch, board, profile, messages, agent, ask, now, seed):
    """Return the matched request and, only for a single immediate exchange, its answer."""
    parties = identity(profile, board)
    if not parties:
        return None, "Active property, seller, coordinator or time zone could not be matched"
    lid, seller, seller_phones, tc, zone = parties
    a, q = AGENT.fullmatch(text(agent)), ASK.fullmatch(text(ask))
    if not a or not q or not q["meridian"]:
        return None, "Missing exact buyer request or timed seller question"
    if not street_fits(a["street"], profile["lead"], board):
        return None, "Street does not uniquely match the active file"
    if q["name"] and q["name"].casefold() != (seller.get("first_name") or "").casefold():
        if not (seed and seed.get("agent_source") == agent["id"] and seed.get("request_source") == ask["id"]):
            return None, "Seller greeting disagrees with primary contact"
    meridian = q["meridian"]
    local = local_slot(q, ask["createdAt"], zone, meridian)
    from_agent = local_slot(a, agent["createdAt"], zone, a["meridian"] or meridian)
    if not local or not from_agent or local != from_agent or local <= now:
        return None, "Different, ambiguous or past local time"
    start, sent = instant(agent["createdAt"]), instant(ask["createdAt"])
    if not timedelta(0) < sent-start <= timedelta(hours=2) or not sent <= now < local:
        return None, "Messages are not one prospective request"
    links = [r for r in profile.get("related_contacts", []) if r.get("contact_id") == agent.get("contactId") and r.get("role") in {"realtor","agent"}]
    if len(links) != 1 or links[0]["contact_id"] == seller["id"]:
        return None, "Agent does not match a distinct linked contact"
    contact = fetch("leo_contact_get", {"id":links[0]["contact_id"]})["contact"]
    if (contact.get("id") != links[0]["contact_id"] or contact.get("contactType") not in {"realtor","agent"} or not contact.get("fullName")
            or contact["fullName"].casefold() != (links[0].get("full_name") or "").casefold()):
        return None, "Linked agent identity disagrees with contact"
    agent_phones = {p["e164"] for p in contact.get("phones", []) if p.get("e164") and not p.get("badAt")}
    office = ask.get("fromE164")
    if not manual(agent, "inbound", contact["id"], lid, agent_phones, office, tc) or not manual(ask, "outbound", seller["id"], lid, seller_phones, office, tc):
        return None, "Participant, phone route, manual sending or delivery failed"
    if len({agent["conversationId"], ask["conversationId"]}) != 2:
        return None, "Agent and seller threads overlap"
    # Cross-file traffic can share a contact and a phone line. Read both full
    # contact streams, including logged or unrelated messages that block context.
    parties_messages = {}
    for who in (contact["id"], seller["id"]):
        rows = pages(fetch, "leo_messages_list", {"contact_id":who,"since":(start-timedelta(hours=2)).isoformat(),"limit":200,"include_logged":"true"}, "messages")
        parties_messages.update({r["id"]:r for r in rows})
    union = {r["id"]:r for r in messages}
    if any(id_ in union and union[id_] != row for id_, row in parties_messages.items()):
        return None, "Evidence changed between reads"
    if any(parties_messages.get(r["id"]) != r for r in (ask, agent)):
        return None, "Original request was not found on both reads"
    union.update(parties_messages)
    # Keep earlier conflicting topic changes in either relevant phone thread.
    relevant_rows = [r for r in union.values() if r.get("leadId") == lid or
                     r.get("contactId") in {seller["id"], contact["id"]}]
    earlier = [r for r in relevant_rows if start-timedelta(hours=2) <= instant(r["createdAt"]) < start]
    if any(CONCERN.search(text(r)) or EXCLUDED_CONTEXT.search(text(r)) for r in earlier):
        return None, "Nearby prior conversation describes another visit or purpose"
    since = sorted((r for r in relevant_rows if instant(r["createdAt"]) >= start and r["id"] not in {agent["id"],ask["id"]}), key=lambda r: instant(r["createdAt"]))
    foreign = foreign_agent_context(since,board,profile,agent,agent_phones,office,ask)
    foreign_ids = {r["id"] for r in foreign}
    report_answer, followups = separate_report_exchange(since,ask,seller["id"],lid,seller_phones,office,tc)
    followup_ids = {r["id"] for r in followups}
    answer = None
    bridge = []
    for row in since:
        if row["id"] in foreign_ids or row["id"] in followup_ids:
            continue
        when = instant(row["createdAt"])
        if row.get("conversationId") == agent["conversationId"]:
            if (start < when < sent and BUYER_QUESTION.fullmatch(text(row)) and
                    manual(row, "outbound", contact["id"], lid, agent_phones, office, tc)):
                bridge.append(row)
                continue
            return None, "Additional activity in the agent exchange"
        if row.get("conversationId") == ask["conversationId"]:
            words = text(row)
            status = next((k for k, rx in ANSWER.items() if rx.fullmatch(words)),None)
            if report_answer and row["id"] == report_answer["id"]:
                status = "approved"
            if (timedelta(0) < when-sent <= timedelta(hours=12) and when <= now and status and answer is None and
                    manual(row, "inbound", seller["id"], lid, seller_phones, office, tc)):
                answer = {"status":status,"row":row}
                continue
            return None, "Seller answer is ambiguous or the conversation continued"
        if row.get("contactId") in {contact["id"],seller["id"]} or CONCERN.search(text(row)) or EXCLUDED_CONTEXT.search(text(row)):
            return None, "Another participant conversation changes the context"
    if answer and any(instant(r["createdAt"]) >= instant(answer["row"]["createdAt"]) for r in foreign):
        return None, "A later mixed-property conversation needs review"
    if len(bridge)>1 or (a["party"].casefold() == "someone" and len(bridge) != 1):
        return None, "No independent buyer context for the unnamed visitor"
    notes = pages(fetch, "leo_notes_list", {"lead_id":lid,"updated_since":start.isoformat(),"limit":100}, "notes")
    if any(CONCERN.search(text(r)) or EXCLUDED_CONTEXT.search(text(r)) for r in notes if r.get("leadId") == lid):
        return None, "A newer property note may change the request"
    appointments = pages(fetch, "leo_appointments_list", {"lead_id":lid,"from":start.isoformat(),"limit":100}, "appointments")
    if any(r.get("leadId") == lid and instant(r["startAt"]).astimezone(zone).date() == local.date() for r in appointments):
        return None, "Another native appointment on this date"
    calls = pages(fetch, "leo_calls_list", {"lead_id":lid,"since":start.isoformat(),"limit":100}, "calls")
    if any(r.get("leadId") == lid and r.get("contactId") in {seller["id"],contact["id"]} for r in calls):
        return None, "A newer call may contain a different agreement"
    if answer and not current_answer(answer["row"]["createdAt"],now,zone):
        return None, "Historical answer cannot be stamped now"
    wall = local.strftime("%Y-%m-%dT%H:%M")
    proof = {"lead":lid,"address":profile["property_address"],"seller":seller["id"],"agent":contact["id"],
             "agent_name":contact["fullName"],"agent_source":agent["id"],"request_source":ask["id"],
             "sources":[agent, *bridge, ask],"foreign_context":foreign,"report_followups":followups,"wall":wall,"zone":zone.key,"local":local.isoformat(),"answer":answer}
    return proof, None

def activity(fetch, lid, cut):
    sources = (("appointments","leo_appointments_list",{"from":cut}),
               ("messages","leo_messages_list",{"since":cut,"direction":"outbound"}),
               ("tasks","leo_tasks_list",{"status":"any"}))
    return {field:sorted(r["id"] for r in pages(fetch, tool, {"lead_id":lid,"limit":200,**args},field))
            for field, tool, args in sources}

def native_rows(fetch, lid):
    data = fetch("leo_lead_showings_list", {"id":lid})
    rows = data["showings"]
    if data.get("next_cursor") or len(rows) >= 500 or len({r["id"] for r in rows}) != len(rows) or any(r.get("lead_id") != lid for r in rows):
        raise ValueError("Incomplete showing list or mixed identities")
    return rows

def blank_answer(row):
    return (row.get("status") == "requested" and row.get("source") == "api" and row.get("created_by") is None
            and row.get("proposed_by_us") is False and row.get("replaces_id") is None
            and all(k in row and row[k] is None for k in ("answered_at","answer_source","answered_by"))
            and row.get("notes") == [])

def concurrent_slot(rows, proof, pinned):
    wall = datetime.fromisoformat(proof["wall"])
    for row in rows:
        if row["id"] == pinned:
            continue
        when = datetime.fromisoformat(row["showing_at"])
        if when.date() == wall.date() or (pinned and row.get("replaces_id") == pinned):
            return True
    return False

def read_commit(fetch, entry, now):
    """Resolve ambiguous writes only by reading. Never resubmit a recorded intent."""
    attempt = entry["intent"]
    rows = native_rows(fetch, entry["lead"])
    before = {r["id"]:r for r in attempt["before"]}
    after = {r["id"]:r for r in rows}
    if attempt["kind"] == "create":
        added = after.keys()-before.keys()
        if len(added) != 1 or any(after.get(k) != v for k,v in before.items()):
            return False
        row = after[added.pop()]
        if (row.get("showing_at") != entry["wall"] or row.get("note") != attempt["payload"]["note"] or not blank_answer(row)
                or (attempt.get("response_id") and row["id"] != attempt["response_id"])
                or not instant(row.get("created_at")) or instant(row["created_at"]) < instant(attempt["submitted_at"])-timedelta(seconds=2)):
            return False
    else:
        sid = entry["id"]
        if before.keys() != after.keys() or any(after[k] != v for k,v in before.items() if k != sid):
            return False
        row = after[sid]
        stamp = instant(row.get("answered_at"))
        fields = {"status","answered_at","answer_source","answered_by"}
        if ({k:v for k,v in row.items() if k not in fields} != {k:v for k,v in before[sid].items() if k not in fields}
                or row.get("status") != attempt["payload"]["status"] or row.get("answer_source") != "api"
                or row.get("answered_by") is not None or not stamp
                or not instant(attempt["submitted_at"])-timedelta(seconds=2) <= stamp <= instant(attempt["submitted_at"])+timedelta(minutes=2)):
            return False
    effects = activity(fetch, entry["lead"], attempt["at"])
    # Track actual write-period changes; a later unrelated call or task does not
    # authorize physically reversing a showing. Preserve both snapshots for review.
    attempt["after_activity"] = effects
    attempt["after"] = rows
    attempt["verified_at"] = now.isoformat()
    if any(set(effects[k])-set(v) for k,v in attempt["before_activity"].items()):
        entry["state"] = "Activity requires review"
        return False
    entry.update(id=row["id"], baseline=row, state="Awaiting seller" if attempt["kind"] == "create" else "Answer verified")
    entry.setdefault("history", []).append(entry.pop("intent"))
    return True

def recheck_messages(fetch, lid, original, as_of):
    rows = pages(fetch, "leo_messages_list", {"lead_id":lid,"since":as_of,"limit":200,"include_logged":"true"}, "messages")
    baseline = {r["id"]:r for r in original if instant(r["createdAt"]) >= instant(as_of)}
    return baseline == {r["id"]:r for r in rows}

def process(fetch, board, lid, book, persist, seed, clock, create, update):
    now = clock()
    profile = fetch("leo_lead_get", {"id":lid})
    if profile.get("lead_id") != lid or not identity(profile, board):
        return "Active property or parties could not be verified"
    messages = pages(fetch, "leo_messages_list", {"lead_id":lid,"since":(now-HISTORY).isoformat(),"limit":200,"include_logged":"true"}, "messages")
    messages = [r for r in messages if r.get("leadId") == lid]
    asks = [r for r in messages if r.get("direction") == "outbound" and ASK.fullmatch(text(r))]
    agents = [r for r in messages if r.get("direction") == "inbound" and AGENT.fullmatch(text(r))]
    holds = [{"agent":r["id"],"reason":"No matching timed seller question"}
             for r in agents if not any(timedelta(0) < instant(q["createdAt"])-instant(r["createdAt"]) <= timedelta(hours=2) for q in asks)]
    for ask in asks:
        agent_rows = [r for r in agents if timedelta(0) < instant(ask["createdAt"])-instant(r["createdAt"]) <= timedelta(hours=2)]
        if not agent_rows:
            holds.append({"request":ask["id"],"reason":"No matching agent request"});continue
        if len(agent_rows) != 1:
            holds.append({"request":ask["id"],"reason":"Competing agent requests"});continue
        agent = agent_rows[0]
        entry = book.get(ask["id"])
        if entry and entry["state"] != "Awaiting seller":
            continue
        now = clock()
        proof, why = verify_pair(fetch,board,profile,messages,agent,ask,now,seed)
        if not proof and not entry and seed and seed.get("request_source") == ask["id"] and seed.get("agent_source") == agent["id"]:
            historic_now = instant(ask["createdAt"])
            # Read the active profile and native row now, and compare to the
            # full independent source-verified creation receipt. This indexes
            # the existing row only; source ambiguity still blocks a write.
            row = seed["row"]
            if (row.get("lead_id") == lid and blank_answer(row) and row in native_rows(fetch,lid)
                    and all(x["id"] in (row.get("note") or "") for x in (agent,ask))
                    and row["showing_at"] and instant(row.get("created_at")) and instant(row["created_at"]) >= historic_now):
                selected = seed.get("original",[])
                if (len(selected) < 2 or selected[0] != agent or selected[-1] != ask or
                        not all(r in messages and r.get("leadId") == lid for r in selected)):
                    holds.append({"request":ask["id"],"reason":"Enrolled source record has changed"});continue
                zone = property_zone(profile["lead"])
                entry = {"lead":lid,"wall":row["showing_at"],"local":datetime.fromisoformat(row["showing_at"]).replace(tzinfo=zone).isoformat(),
                         "sources":[agent["id"],ask["id"]],"original":selected,"address":profile["property_address"],
                         "seller":profile["contact"]["id"],"agent":agent["contactId"],"id":row["id"],"baseline":row,
                         "state":"Awaiting seller","enrolled_at":clock().isoformat()}
                book[ask["id"]] = entry;persist()
        if not proof:
            related = [{"id":r["id"],"at":r["createdAt"]} for r in messages if instant(r["createdAt"]) >= instant(agent["createdAt"])]
            holds.append({"request":ask["id"],"agent":agent["id"],"reason":why,"context":related})
            continue
        sources = [proof["agent_source"],proof["request_source"]]
        rows = native_rows(fetch,lid)
        if not entry:
            pinned = None
            if seed and [seed.get("agent_source"),seed.get("request_source")] == sources:
                pinned = seed["row"]
                if not (pinned in rows and blank_answer(pinned) and pinned["showing_at"] == proof["wall"] and pinned["lead_id"] == lid
                        and all(ref in (pinned.get("note") or "") for ref in sources)):
                    holds.append({"request":ask["id"],"reason":"Pinned native row changed"});continue
            if concurrent_slot(rows,proof,pinned["id"] if pinned else None):
                holds.append({"request":ask["id"],"reason":"Native record already occupies this date"});continue
            entry = {"lead":lid,"wall":proof["wall"],"local":proof["local"],"sources":sources,"original":proof["sources"],
                     "address":proof["address"],"seller":proof["seller"],"agent":proof["agent"],"other_file_context":proof["foreign_context"]}
            if pinned:
                entry.update(id=pinned["id"],baseline=pinned,state="Awaiting seller",enrolled_at=clock().isoformat())
                book[ask["id"]] = entry; persist()
        if entry["sources"] != sources or entry["lead"] != lid or entry["wall"] != proof["wall"] or entry["original"] != proof["sources"]:
            holds.append({"request":ask["id"],"reason":"Original source changed"});continue
        if entry.get("id"):
            if not proof["answer"]:
                continue
            if not (entry["baseline"] in rows and blank_answer(entry["baseline"]) and not concurrent_slot(rows,proof,entry["id"])):
                holds.append({"request":ask["id"],"reason":"Native response, note or competing time changed"});continue
            kind = "answer"
            payload = {"status":proof["answer"]["status"]}
        else:
            kind = "create"
            payload = {"showing_at":proof["wall"],"status":"requested","note":note_for(proof)}
        start_at = clock()
        baseline_activity = activity(fetch,lid,start_at.isoformat())
        if not recheck_messages(fetch,lid,messages,agent["createdAt"]):
            holds.append({"request":ask["id"],"reason":"Message changed before write"});continue
        fresh_profile = fetch("leo_lead_get",{"id":lid})
        fresh, _ = verify_pair(fetch,board,fresh_profile,messages,agent,ask,clock(),seed)
        if fresh != proof or fresh_profile["lead"] != profile["lead"] or native_rows(fetch,lid) != rows:
            holds.append({"request":ask["id"],"reason":"Native file changed before write"});continue
        commit_at = clock()
        if commit_at >= instant(proof["local"]) or (proof["answer"] and not current_answer(proof["answer"]["row"]["createdAt"], commit_at, property_zone(profile["lead"]))):
            holds.append({"request":ask["id"],"reason":"Prospective time or answer freshness expired"});continue
        entry["state"] = "Write awaiting readback"
        entry["intent"] = {"kind":kind,"at":start_at.isoformat(),"before":rows,"before_activity":baseline_activity,
                           "payload":payload,"reply":proof["answer"],"other_file_context":proof["foreign_context"],"separate_report_discussion":proof["report_followups"],"submitted_at":commit_at.isoformat()}
        book[ask["id"]] = entry; persist()
        if kind == "create":
            response = create(lid,payload)
            if response.get("ok") is not True or response.get("created") is not True or response.get("lead_id") != lid:
                raise ValueError("Unexpected showing creation response")
            entry["intent"]["response_id"] = str(UUID(response["showing_id"]))
            persist()
        else:
            update(lid,entry["id"],payload)
        read_commit(fetch,entry,clock());persist()
    return holds

def maintain(folder, fetch, board, now, read, save, *, clock=None, create=write_showing, update=update_showing):
    clock = clock or (lambda: datetime.now(timezone.utc))
    path = folder/"pending-showings.json"
    state = read(path,{})
    book = state.setdefault("requests",{})
    holds = state.setdefault("holds",{})
    seeds = read(folder/"pending-showings-seed.json",{})
    def persist():
        save(path,state)
    active = {r["lead_id"] for r in board["deals"]}
    since = max(now-HISTORY,instant(state["checked"])-timedelta(minutes=10)) if state.get("checked") else now-timedelta(days=2)
    changed = pages(fetch,"leo_messages_list",{"updated_since":since.isoformat(),"limit":200,"include_logged":"true"},"messages")
    leads = {r["leadId"] for r in changed if r.get("leadId") in active and (ASK.fullmatch(text(r)) or AGENT.fullmatch(text(r)))}
    leads.update(lid for lid,seed in seeds.items() if seed["request_source"] not in book and seed["row"]["showing_at"][:10] >= (now-timedelta(days=1)).date().isoformat())
    leads.update(r["lead"] for r in book.values() if r["state"] == "Awaiting seller" and instant(r["local"]) >= now)
    failed = []
    for entry in book.values():
        if entry["state"] == "Write awaiting readback":
            try:
                read_commit(fetch,entry,clock()); persist()
            except (KeyError,TypeError,ValueError,RuntimeError,OSError):
                failed.append(entry["lead"])
    for lid in sorted(active & leads):
        try:
            previous = set(book)
            held = process(fetch,board,lid,book,persist,seeds.get(lid),clock,create,update)
            # If the fresh answer arrived before discovery, verify the newly
            # created row by ID and re-run all evidence checks without waiting.
            if any(r["state"] == "Awaiting seller" and any(h.get("reply") for h in r.get("history",[]))
                   for k,r in book.items() if k not in previous):
                held = process(fetch,board,lid,book,persist,seeds.get(lid),clock,create,update)
            if held:
                holds[lid] = held
            else:
                holds.pop(lid,None)
        except (KeyError,TypeError,ValueError,RuntimeError,OSError):
            failed.append(lid)
    if not failed:
        state["checked"] = now.isoformat()
    state["failed"] = sorted(set(failed))
    persist()
    return {"checked":now.isoformat(),"state":"Incomplete" if failed else "Checked",
            "awaiting_seller":sum(r["state"]=="Awaiting seller" and instant(r["local"]) >= now for r in book.values()),
            "answers_verified":sum(r["state"]=="Answer verified" for r in book.values()),
            "unverified_writes":sum("intent" in r for r in book.values()),"held_files":len(holds),"failed_reads":len(set(failed))}
