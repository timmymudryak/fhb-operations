"""Produce original, dated evidence for blank acquisition fields using only Leo reads.

scan(fetch, now, previous) is the host runner entry point. No write API or login is accepted.
The cursor advances only after a complete source read. Results belong in private host state.
"""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import re
from uuid import UUID


ALIASES = {
    "property_beds": ("beds", "bedrooms"),
    "property_baths": ("baths", "bathrooms"),
    "property_sqft": ("sqft", "livingArea"),
    "property_year_built": ("yearBuilt", "year_built"),
}
MONEY = r"\$?\s*([1-9]\d{0,2}(?:,\d{3})+(?:\.\d{1,2})?|[1-9]\d{0,7}(?:\.\d{1,2})?)\s*(k|thousand)?"
MODIFIERS = re.compile(r"\b(?:not|never|maybe|if|less than|at least|no more than|instead|offer|net|counter|comp|example|other (?:house|property)|rent|per month|equity|payoff|assessment|apprais\w*|credit karma|between|approximately|about|hoping)\b", re.I)
LABELED_PHRASES = {
    "asking_price": re.compile(r"(?:my asking price is|our asking price is|(?:i am|i'm|we are|we're) asking(?: for)?|asking price\s*:)\s*" + MONEY, re.I),
    "mortgage": re.compile(r"(?:i owe|we owe|(?:my|our) (?:current )?mortgage balance is)\s*" + MONEY + r"(?:\s+on (?:my|the|our) (?:house|home|mortgage))?", re.I),
    "property_beds": re.compile(r"(?:(?:my|our|the) (?:house|home|property) has|it has|bedrooms\s*:)\s*(\d{1,2})(?: bedrooms?| beds?)?", re.I),
    "property_baths": re.compile(r"(?:(?:my|our|the) (?:house|home|property) has|it has|bathrooms\s*:)\s*(\d{1,2}(?:\.5)?)(?: bathrooms?| baths?)?", re.I),
    "property_sqft": re.compile(r"(?:(?:my|our|the) (?:house|home) is|(?:the )?living area(?: is|\s*:))\s*([1-9]\d{2,4}|[1-9]\d?,\d{3})\s*(?:square feet|sq\.?\s*ft\.?)", re.I),
    "property_year_built": re.compile(r"(?:(?:my|our|the) (?:house|home|property) was built in|it was built in|year built\s*:)\s*((?:18|19|20)\d{2})", re.I),
}
ADDRESS_SUFFIXES = {"street":"st","road":"rd","avenue":"ave","lane":"ln","drive":"dr","court":"ct",
                    "place":"pl","circle":"cir","boulevard":"blvd","trail":"trl","parkway":"pkwy",
                    "north":"n","south":"s","east":"e","west":"w","apt":"unit","apartment":"unit",
                    "suite":"unit"}
ADDRESS_TOKEN = re.compile(r"\b\d+[a-z]?\s+(?:[\w'-]+\s+){1,5}?(?:st|rd|ave|ln|dr|ct|pl|cir|blvd|trl|pkwy)\b",re.I)
PAGE_LIMIT = {"calls": 15, "messages": 100, "notes": 100}
DAY = timedelta(days=1)
UW_CHANNEL = "C0B92TL2H2S"
UW_AUTHORS = {"U09KEPCUTB3","U0AEB0ATT89","U0860L61YUV","U0C70KFLM0C","U06H63AKTAM"}
UNSTRUCTURED = re.compile(r"\b(?:asking price|mortgage (?:amount|balance)|square feet|bedrooms?|bathrooms?|built in|I (?:need|want|owe) \$|official payoff|maximum allowable offer|repair budget)\b",re.I)


def instant(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Leo source date must include a timezone")
    return parsed.astimezone(timezone.utc)


def digest(value):
    raw=json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def source_rows(fetch, feed, start, lid=None):
    args = {"since" if feed == "calls" else "updated_since": start.isoformat(), "limit": PAGE_LIMIT[feed]}
    if lid:
        args["lead_id"]=lid
    if feed == "calls":
        args["include"] = "transcript"
    if feed == "messages":
        args["include_logged"] = "true"
    seen = set()
    while True:
        page = fetch("leo_" + feed + "_list", args.copy())
        if not isinstance(page.get(feed), list) or "next_cursor" not in page:
            raise ValueError("Incomplete Leo source page")
        yield from page[feed]
        cursor = page["next_cursor"]
        if not cursor:
            return
        if cursor in seen:
            raise ValueError("Repeated Leo cursor")
        seen.add(cursor)
        args["cursor"] = cursor


def words(value):
    return " ".join(ADDRESS_SUFFIXES.get(w,w) for w in re.findall(r"[a-z0-9]+", (value or "").casefold().replace("#"," unit ")))


def subject(profile, content):
    lead = profile["lead"]
    street = words((lead.get("property_line1") or profile.get("property_street") or "").split(",")[0])
    unit = words(lead.get("property_unit"))
    data = words(content)
    if not re.match(r"^\d+[a-z]?\s+\S+", street) or not (lead.get("property_city") and lead.get("property_state")):
        return False
    # When an original supplies a city and state, both must agree with the current property.
    city_state=re.search(r",\s*([A-Za-z .'-]{2,45}),\s*([A-Z]{2})(?:\s+\d{5})?\b",content)
    if city_state and (words(city_state[1])!=words(lead["property_city"]) or
                       city_state[2].casefold()!=lead["property_state"].casefold()):
        return False
    groups = list(ADDRESS_TOKEN.finditer(data))
    if any(not street.startswith(m[0]) and not m[0].startswith(street) for m in groups):
        return False
    if not unit and re.search(r"\bunit (?:[a-z]\b|[a-z0-9]*\d[a-z0-9]*\b)",data) and not re.search(r"\bunit (?:[a-z]\b|[a-z0-9]*\d[a-z0-9]*\b)",street):
        return False
    # A qualifier identifying an additional property invalidates even an otherwise exact street match.
    if re.search(r"\b(?:other (?:house|property|address)|second (?:house|property)|comparable|subject to|comp at)\b",data):
        return False
    if unit and not street.endswith(" "+unit):
        unit = unit.removeprefix("unit ")
        street += r" (?:unit )?" + re.escape(unit)
    else:
        street = re.escape(street)
    return bool(re.search(r"(?<!\w)"+street+r"(?!\w)", data))


def extract(text, year):
    """Only complete, affirmative first-person or explicitly labelled statements are understood."""
    facts = []
    if re.search(r"\b(?:example|hypothetical|comparable|other property|other house)\b",text,re.I):
        return facts
    # A correction, completed repair, hypothetical, or a different structure cannot support an unresolved repair.
    repair_uncertain = re.search(r"\b(?:had (?:them|the shingles?) (?:replaced|fixed|repaired)|already (?:repaired|fixed|replaced)|"
            r"(?:fixed|repaired|replaced) (?:them|the (?:missing )?shingles?|already)|no (?:more |missing )?shingles? (?:missing|need)|"
            r"no (?:missing|damaged) shingles?|shingles? (?:are|were) (?:all )?(?:repaired|fixed)|hypothetical|suppose|"
            r"other (?:house|roof)|garage only)\b",text,re.I)
    # Adjacent sentences from a single seller turn can identify the object and then describe damage.
    if (not repair_uncertain and re.search(r"\bshingle tabs?\b.{0,180}\bblew (?:a (?:few|couple) (?:of )?(?:the )?)?(?:shingles?|tabs?) off\b",text,re.I)
            and not re.search(r"\b(?:if|suppose|hypothetical|already repaired|no tabs were lost)\b",text,re.I)):
        facts.append(("property_condition","Some roof shingles need repair."))
    for line in re.split(r"(?:[!?;\n]|(?<!\d)\.\s+|(?<=\d)\.\s+(?=[A-Z]))", text):
        line = line.strip().strip(".").strip()
        if not line or MODIFIERS.search(line):
            continue
        if (not repair_uncertain and re.search(r"\b(?:shingles?|shingle tabs?)\b",line,re.I)
                and re.search(r"\b(?:missing|need(?:s)? (?:to be )?(?:replaced|replacing|replacement)|blown off|blew (?:a (?:few|couple) (?:of )?(?:the )?)?(?:shingles?|tabs?) off)\b",line,re.I)
                and not re.search(r"\b(?:previously repaired|fixed|replaced already|repaired already|were replaced|no missing|roof on another)\b",line,re.I)):
            facts.append(("property_condition","Some roof shingles need repair."))
        combo = re.fullmatch(r"(?:(?:my|our|the) (?:house|home|property) has|it has)\s+(\d{1,2}) (?:bedrooms?|beds?) and (\d{1,2}(?:\.5)?) (?:bathrooms?|baths?)",line,re.I)
        if combo:
            facts.extend([("property_beds",int(combo[1])),("property_baths",float(combo[2]))])
        for field, rule in LABELED_PHRASES.items():
            m = rule.fullmatch(line)
            if not m:
                continue
            if field in {"property_beds","property_baths"} and ":" not in line:
                expected = "bed" if field == "property_beds" else "bath"
                if expected not in line.casefold():
                    continue
            if field == "mortgage" and "mortgage" not in line.casefold():
                continue
            value = Decimal(m[1].replace(",", ""))
            if field in ("asking_price","mortgage"):
                if m[2]:
                    value *= 1000
                if value < 1000 or value > 50000000:
                    continue
            if field == "property_year_built" and value > year:
                continue
            value = int(value) if value == int(value) else float(value)
            facts.append((field,value))
    return facts


def source_statements(kind, content):
    """A seller's short answer has meaning only with an immediately preceding, unambiguous question."""
    if kind!="calls":
        yield from content.splitlines()
        return
    prior=""
    for line in content.splitlines():
        speaker,sep,body=line.partition(":")
        body=body.strip()
        if speaker=="Seller" and sep:
            yield body
            if re.fullmatch(r"(?:what is|what.s) (?:your|the) asking price(?: (?:for|on) (?:the|your) (?:house|home|property))?[?!. ]*",prior,re.I):
                yield "My asking price is "+body
            if re.fullmatch(r"(?:how many|what number of) (bedrooms?|bathrooms?) (?:does|are) (?:the|in the|your|in your) (?:house|home|property)(?: have)?[?!. ]*",prior,re.I):
                which="bedrooms" if "bedroom" in prior.lower() else "bathrooms"
                ans=re.fullmatch(r"(\d{1,2}(?:\.5)?)(?: "+which+r"?)?[. ]*",body,re.I)
                if ans:yield which+": "+ans[1]
            if re.fullmatch(r"(?:what|which) year was (?:the|your) (?:house|home|property) built[?!. ]*",prior,re.I):
                yield "Year built: "+body
        prior=body if speaker=="Rep" else ""


def original(row, kind):
    if kind == "messages":
        if (row.get("direction") != "inbound" or row.get("status") != "received" or row.get("logged") is not False
                or row.get("isOptOut") is not False or row.get("isReaction") is not False or row.get("errorCode")):
            return None
        return (row.get("body") or "",row.get("createdAt"),row.get("fromE164"),row.get("conversationId"))
    if kind == "calls":
        transcript=row.get("transcript") or ""
        if row.get("direction") not in {"inbound","outbound"} or not re.search(r"(?m)^Seller:\s*\S",transcript):
            return None
        phone=row.get("fromE164") if row["direction"]=="inbound" else row.get("toE164")
        return (transcript,row.get("startedAt"),phone,None)
    return None


def read_sources(fetch, now, start, counts, lid=None):
    events=defaultdict(list)
    for kind in PAGE_LIMIT:
        for r in source_rows(fetch,kind,start,lid):
            counts[kind]+=1
            if not r.get("leadId") or not r.get("id"):
                continue
            if kind=="notes":
                # Only an identified human's own labeled note may corroborate a direct seller source.
                author=r.get("author") or {}
                body=r.get("body") or ""
                if (not isinstance(author,dict) or not author.get("id") or r.get("kind")!="text"
                        or re.search(r"\b(?:AI|summary|migration|previous CRM fields|historical review)\b",body,re.I)):
                    continue
                stamp=r.get("createdAt")
                if not stamp or not (start<=instant(stamp)<=now):
                    continue
                events[r["leadId"]].append(("notes",r,body,stamp,None,None))
                continue
            raw=original(r,kind)
            if not raw:
                continue
            content,stamp,phone,conversation=raw
            if not content or not stamp or not (start<=instant(stamp)<=now) or not re.fullmatch(r"\+[1-9]\d{7,14}",phone or ""):
                continue
            if kind=="calls": counts["calls_with_seller_transcript"]+=1
            events[r["leadId"]].append((kind,r,content,stamp,phone,conversation))
    return events


def attributed(profile, lid, row, phone):
    lead=profile["lead"]
    seller=profile.get("contact") or {}
    current={p.get("e164") for p in profile.get("phones",[]) if not p.get("bad_at")}
    return (profile.get("lead_id")==lead.get("id")==lid==row.get("leadId") and seller.get("id")
            and seller.get("id")==lead.get("contact_id")==row.get("contactId") and phone in current)


def field_values(profile,field):
    lead=profile["lead"]
    if field in {"mortgage","property_condition","reason_for_selling"}:
        rows=[r for r in profile.get("additional_details",[]) if r.get("key")==field]
        if len(rows)!=1:
            return None
        values=[rows[0].get("value"),profile.get(field),lead.get(field),
                (lead.get("custom_fields") or {}).get(field),(lead.get("property_edits") or {}).get(field)]
        if field=="property_condition":
            values.extend([profile.get("condition"),lead.get("condition"),(lead.get("property_edits") or {}).get("condition")])
        return values
    if field not in lead:
        return None
    values=[lead[field],profile.get(field)]
    for group in ("property_edits","property_facts"):
        section=lead.get(group) or {}
        for k in (field,*ALIASES.get(field,())):
            values.append(section.get(k))
    return values


def same_number(a,b):
    if isinstance(a,bool):
        return False
    try:
        return Decimal(str(a))==Decimal(str(b))
    except (InvalidOperation,ValueError):
        return False


def property_record(profile,field,value):
    if field not in ALIASES:
        return None,None
    owner=(profile["lead"].get("property_facts") or {}).get("owner") or {}
    details=owner.get("details") or {}
    if owner.get("match")!="matched" or not owner.get("source") or not owner.get("at") or not details.get("apn"):
        return None,None
    found=[section[k] for section in (owner,details,owner.get("listingDetails") or {}) for k in ALIASES[field]
           if section.get(k) is not None and section[k]!=""]
    if not found:return None,None
    ref={"type":"matched_property_record","provider":owner["source"],"id":details["apn"],"at":owner["at"]}
    ref["sha256"]=digest({"provider":ref["provider"],"id":ref["id"],"at":ref["at"],"field":field,"values":found})
    return all(same_number(v,value) for v in found),ref


def observations(profile,lid,events,year):
    # A seller's statement may refer to the address explicitly named in the same original record.
    # For an SMS reply the seller must have named the subject within the same conversation in the prior 24 hours.
    anchored={}
    group=defaultdict(list)
    for kind,row,content,stamp,phone,conversation in sorted(events,key=lambda e:instant(e[3])):
        direct=kind!="notes"
        if direct and not attributed(profile,lid,row,phone):
            continue
        has_address=subject(profile,content)
        # A second or ambiguous address breaks previously established text-thread context.
        alternate=not has_address and bool(ADDRESS_TOKEN.search(words(content)) or
                                            re.search(r"\b(?:other (?:house|property|address)|second (?:house|property))\b",content,re.I))
        if kind=="messages" and conversation and alternate:
            anchored.pop(conversation,None)
        if kind=="messages" and conversation and has_address:
            anchored[conversation]=(instant(stamp),row["id"],digest(content))
        anchor=anchored.get(conversation) if kind=="messages" else None
        verified_subject=has_address or (anchor and instant(stamp)-anchor[0]<=DAY)
        if not verified_subject:
            continue
        for line in source_statements(kind,content):
            if kind=="notes" and not re.match(r"\s*(?:asking price|bedrooms|bathrooms|year built|living area)\s*:",line,re.I):
                continue
            for field,value in extract(line,year):
                ref={"type":kind,"id":row["id"],"at":stamp,"sha256":digest(content)}
                if anchor and not has_address:
                    ref["same_conversation_address_source"]=anchor[1]
                    ref["address_source_sha256"]=anchor[2]
                if phone:
                    ref.update(phone=phone,contact_id=row["contactId"],current_seller_phone_matched=True)
                group[field].append((value,ref))
    return group


def slack_evidence(profile,lid,underwriting,now):
    if underwriting is None:
        try:
            from underwriting_slack import for_lead
        except ImportError:
            return {}
        rows=for_lead(lid)
    else:
        rows=underwriting.get(lid,[])
    found=defaultdict(list)
    for item in rows:
        canonical=profile.get("property_address") or ""
        if (item.get("channel")!=UW_CHANNEL or item.get("lead_id")!=lid or
            item.get("contact_id")!=profile["lead"].get("contact_id") or
            item.get("phone") not in {p.get("e164") for p in profile.get("phones",[]) if not p.get("bad_at")} or
            not subject(profile,item.get("address","")) or not canonical):
            continue
        msgs=item.get("messages") or []
        parent=item.get("thread_ts")
        roots=[r for r in msgs if r.get("ts")==parent]
        if len(roots)!=1 or not subject(profile,roots[0].get("text") or ""):
            continue
        # The archived thread is corroboration only. Stable IDs plus hashes let a recheck catch edits.
        for r in msgs:
            ts=r.get("ts");body=r.get("text") or ""
            if not re.fullmatch(r"\d{10}\.\d{5,9}",ts or "") or r.get("user") not in UW_AUTHORS:
                continue
            at=datetime.fromtimestamp(float(ts),timezone.utc)
            if at>now or re.search(r"\b(?:comp|comparable|neighbor|example|hypothetical|other house|other property|net|payoff|range)\b",body,re.I):
                continue
            lines=[line.strip() for line in body.splitlines() if line.strip()]
            result=[]
            # April/older figures remain dated sources; money must also be corroborated by a timely seller statement.
            for line in lines:
                match=re.fullmatch(r"(?:seller (?:is )?asking|asking)(?: price)?\s*[: ]\s*"+MONEY+r"[.]?",line,re.I)
                if match:result+=extract("My asking price is "+match[0][match.start(1):],at.year)
                result+=extract(line,at.year)
            if len(lines)>=2:
                beds=re.fullmatch(r"(\d{1,2})/(\d{1,2}(?:\.5)?)",lines[0])
                area=re.fullmatch(r"([1-9][\d,]{2,6})\s*(?:sf|sq ft|sqft|square feet)",lines[1],re.I)
                if beds and area:
                    result.extend([("property_beds",int(beds[1])),("property_baths",float(beds[2])),
                                   ("property_sqft",int(area[1].replace(",","")))])
                    if len(lines)>2:
                        built=re.fullmatch(r"built (?:in )?((?:18|19|20)\d{2})",lines[2],re.I)
                        if built and int(built[1])<=at.year:result.append(("property_year_built",int(built[1])))
            for field,value in result:
                found[field].append((value,{"type":"slack_underwriting","id":ts,"at":at.isoformat(),"channel":UW_CHANNEL,
                    "thread_ts":parent,"author":r["user"],"sha256":digest(body),"subject_sha256":digest(roots[0]["text"])}))
    return found


def screen(fetch,lid,events,now,start,underwriting=None):
    # Skip unrelated records without loading a native profile merely to discover no possible field values.
    parsed=any(extract(line,now.year) for kind,_,text,*_ in events for line in source_statements(kind,text))
    material=[(kind,row,body,t) for kind,row,body,t,*_ in events if kind!="notes" and UNSTRUCTURED.search(body)]
    if not parsed and not material:
        return [],[],False
    profile=fetch("leo_lead_get",{"id":lid})
    if profile.get("lead_id")!=lid or (profile.get("lead") or {}).get("id")!=lid:
        raise ValueError("Fresh Leo profile identity mismatch")
    candidates=[];holds=[]
    observations_by_field=observations(profile,lid,events,now.year)
    if not observations_by_field:
        primary=[{"type":kind,"id":row["id"],"at":stamp,"sha256":digest(body)} for kind,row,body,stamp in material]
        reason="unstructured seller evidence outside supported extraction" if not parsed else "statement lacks verified original seller and exact subject or unit"
        holds.append({"lead_id":lid,"reason":reason,"sources":primary})
    extra=slack_evidence(profile,lid,underwriting,now) if observations_by_field else {}
    for field,items in observations_by_field.items():
        direct_at=[instant(r["at"]) for _,r in items if r["type"] in ("messages","calls")]
        for v,source in extra.get(field,[]):
            if field in ALIASES or any(abs(instant(source["at"])-t)<=2*DAY for t in direct_at):
                items.append((v,source))
        values={v for v,r in items}
        refs=sorted({(r["type"],r["id"]):r for _,r in items}.values(),key=lambda r:(r["type"],r["id"]))
        base={"lead_id":lid,"contact_id":profile["lead"].get("contact_id"),"address":profile.get("property_address"),
              "field":"custom_fields."+field if field in {"mortgage","property_condition"} else field,"sources":refs,"read_at":profile.get("delivered_at")}
        if not any(r["type"] in ("messages","calls") for r in refs):
            holds.append({**base,"reason":"no original seller statement"});continue
        # A later price correction, renegotiation or ambiguous price must invalidate an earlier firm ask.
        if field=="asking_price":
            first=min(instant(r["at"]) for r in refs)
            cited={(r["type"],r["id"]) for r in refs}
            ambiguous=False
            for kind,row,body,t,phone,conv in events:
                if instant(t)<first or kind=="notes" or not attributed(profile,lid,row,phone):continue
                lines=body.splitlines() if kind=="messages" else [line[7:] for line in body.splitlines() if line.startswith("Seller:")]
                for line in lines:
                    if re.search(r"(?:no longer|changed my mind|no longer selling|not (?:going to |willing to )?sell|counteroffer|bottom (?:line|dollar)|lowest|new price|at least|net proceeds|would (?:take|accept)|instead)",line,re.I):
                        ambiguous=True
                    if (kind,row["id"]) not in cited and re.search(r"(?:asking|my price|for sale for|I need|I want|want to get|would sell for).{0,25}(?:\$|\d)",line,re.I):
                        ambiguous=True
            if ambiguous:
                holds.append({**base,"reason":"seller price has a later or same-window qualification"});continue
        if field=="property_condition":
            earliest=min(direct_at)
            changed=False
            for kind,row,body,t,phone,conversation in events:
                if kind=="notes" or instant(t)<earliest or not attributed(profile,lid,row,phone):continue
                for line in source_statements(kind,body):
                    if re.search(r"\b(?:shingles?|roof)\b.{0,40}\b(?:have been (?:fixed|replaced)|are fixed|were just fixed|no longer need repair)\b|"
                                 r"\b(?:just|now|already) (?:repaired|fixed|replaced) (?:the |those |all )?(?:shingles?|roof)\b",line,re.I):
                        changed=True
            if changed:
                holds.append({**base,"reason":"seller also reported a roof repair or correction"});continue
        if len(values)!=1:
            holds.append({**base,"reason":"different original values in source window"});continue
        value=next(iter(values))
        observed=field_values(profile,field)
        if observed is None:
            holds.append({**base,"reason":"native field unavailable"});continue
        protected=[v for v in observed if v is not None and v!=""]
        if protected:
            reason="already populated" if all(same_number(v,value) for v in protected) else "protected populated value"
            holds.append({**base,"reason":reason});continue
        matched,parcel=property_record(profile,field,value)
        if matched is False:
            holds.append({**base,"reason":"conflicting parcel or listing data","sources":refs+[parcel]});continue
        kinds={r["type"] for r in refs}
        if not matched and len(kinds)<2:
            holds.append({**base,"reason":"independent corroboration missing"});continue
        at=max((r["at"] for r in refs if r["type"] in ("messages","calls")),key=instant)
        if field=="property_condition":
            value=f"On {at[:10]}, the seller reported that some roof shingles needed repair."
        if field=="mortgage":
            value=f"Seller reported a mortgage balance of ${value:,.2f} on {at[:10]}."
        source_refs=refs+([parcel] if matched else [])
        seller_phones={r["phone"] for r in refs if "phone" in r}
        if len(seller_phones)!=1:
            holds.append({**base,"reason":"multiple or missing source phone identities"});continue
        candidate={**base,"value":value,"before":None,"event_at":at,"sources":source_refs,
                   "phone":next(iter(seller_phones)),"evidence_from":start.isoformat(),
                   "state":"verified evidence for a blank native field"}
        candidate["fingerprint"]=digest({k:candidate[k] for k in ("lead_id","contact_id","phone","address","field","value","event_at","sources")})
        candidates.append(candidate)
    return candidates,holds,True


def history_window(fetch, now, previous, seeds):
    """Revisit one queued source checkpoint and two portfolio records each day, including archived records."""
    old=(previous or {}).get("historical") or {}
    today=now.date().isoformat()
    if old.get("date")==today:
        return old
    if seeds is None:
        folder=Path(os.environ.get("FHB_CLOUD_SYSTEM","/srv/fhb/system"))/"runtime-state/cloud-jobs"
        seedfile=folder/"field-evidence-replay.json"
        seeds=json.loads(seedfile.read_text()) if seedfile.exists() else {"version":1,"records":[]}
    if seeds.get("version")!=1 or not isinstance(seeds.get("records"),list):
        raise ValueError("Invalid historical source-checkpoint index")
    indexed=seeds["records"]
    batch=[]
    offset=int(old.get("seed_offset",0))
    if indexed:
        entry=indexed[offset%len(indexed)]
        if set(entry)!={"lead_id","since","witnesses"} or not entry["witnesses"]:
            raise ValueError("Historical seed must name source records, without proposed values")
        UUID(entry["lead_id"])
        instant(entry["since"])
        if any(set(w)!={"type","id"} or w["type"] not in {"calls","messages","notes","slack_underwriting"} or not w["id"] for w in entry["witnesses"]):
            raise ValueError("Historical seed has an unknown witness")
        batch.append(entry)
        offset=(offset+1)%len(indexed)
    args={"limit":2,"archived":"any"}
    if old.get("next_cursor"):
        args["cursor"]=old["next_cursor"]
    page=fetch("leo_leads_list",args)
    if "next_cursor" not in page or not isinstance(page.get("leads"),list):
        raise ValueError("Incomplete historical portfolio page")
    for row in page["leads"]:
        lid=str(UUID(row["id"]))
        if any(e["lead_id"]==lid for e in batch):continue
        batch.append({"lead_id":lid,"since":"1970-01-01T00:00:00+00:00","witnesses":[]})
    return {"date":today,"batch":batch,"seed_offset":offset,"next_cursor":page["next_cursor"]}


def scan(fetch, now, previous, *, underwriting=None, replay=None):
    """Read current sources and recheck native blanks. A failed pass never advances the prior cursor."""
    if now.tzinfo is None:
        raise ValueError("An aware run timestamp is required")
    now=now.astimezone(timezone.utc)
    prior=(previous or {}).get("cursor")
    # One-day overlap catches delayed processing and prevents a midnight/rerun gap.
    start=min(instant(prior)-DAY,now-DAY) if prior else now-2*DAY
    counts=Counter()
    result={"cursor":prior,"candidates":[],"holds":[],"coverage":{"complete":False,"from":start.isoformat(),
            "through":now.isoformat(),"counts":counts,"live_writes":0,"scope":"read-only Leo seller texts and existing call transcripts; identified human notes may corroborate",
            "unsupported":["Slack processing requires a separately available matched underwriting archive","this source reader cannot submit changes",
                           "late transcripts from calls before the overlap cannot be discovered by call modification date",
                           "ARV, MAO, official payoff, offer delivery, signature, funding, closed profit and general free-form outcomes are not derived"]}}
    try:
        events=read_sources(fetch,now,start,counts)
        counts["deals_with_sources"]=len(events)
        for lid,items in sorted(events.items()):
            candidates,holds,checked=screen(fetch,lid,items,now,start,underwriting)
            counts["fresh_native_profiles"]+=int(checked)
            result["candidates"].extend(candidates)
            result["holds"].extend(holds)
        historical=history_window(fetch,now,previous,replay)
        result["historical"]=historical
        for checkpoint in historical["batch"]:
            lid=checkpoint["lead_id"]
            since=instant(checkpoint["since"])
            past_counts=Counter()
            past=read_sources(fetch,now,since,past_counts,lid)
            cc,hh,checked=screen(fetch,lid,past.get(lid,[]),now,since,underwriting)
            counts["historical_deals"]+=1
            counts["historical_native_profiles"]+=int(checked)
            counts["historical_source_records"]+=sum(past_counts[k] for k in PAGE_LIMIT)
            # Broader history supersedes the daily partial view for this record.
            result["candidates"]=[r for r in result["candidates"] if r["lead_id"]!=lid]
            result["holds"]=[r for r in result["holds"] if r["lead_id"]!=lid]
            for candidate in cc:
                refs={(ref["type"],ref["id"]) for ref in candidate["sources"]}
                if any((w["type"],w["id"]) not in refs for w in checkpoint["witnesses"]):
                    hh.append({"lead_id":lid,"field":candidate["field"],"reason":"audited checkpoint witnesses do not support this candidate"})
                else:result["candidates"].append(candidate)
            result["holds"].extend(hh)
        result["cursor"]=now.isoformat()
        result["coverage"]["complete"]=True
    except (KeyError,TypeError,ValueError,RuntimeError,OSError) as error:
        # The host logs only diagnostic categories. Source content and credentials stay private.
        result["coverage"]["error"]=type(error).__name__
        counts["incomplete_reads"]+=1
    counts["candidate_fields"]=len(result["candidates"]);counts["held_fields"]=len(result["holds"])
    return result


def refresh_candidate(fetch, now, candidate, *, underwriting=None):
    """Independently reread original sources and the native profile; fail closed on any changed proof."""
    if now.tzinfo is None:
        raise ValueError("An aware run timestamp is required")
    now=now.astimezone(timezone.utc)
    start=instant(candidate["evidence_from"])
    if start>now or not candidate.get("fingerprint"):
        return None
    lid=candidate["lead_id"]
    events=read_sources(fetch,now,start,Counter(),lid)
    choices,_,_=screen(fetch,lid,events.get(lid,[]),now,start,underwriting)
    return next((c for c in choices if c["fingerprint"]==candidate["fingerprint"] and
                 all(c.get(k)==candidate.get(k) for k in ("lead_id","contact_id","phone","address","field","value","event_at","sources"))),None)
