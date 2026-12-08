"""Conservative, repeatable PPC grading from identified first-party evidence."""
from datetime import datetime,timezone
import hashlib
import re
from ppc_highlevel import Closed
from field_evidence import attributed
from ppc_outcomes import amount,documented_rejection,active_seller,turns,outside_sale,postponed_intent

def norm(s):
    return " ".join(str(s or "").lower().split())

def phone(s):
    if isinstance(s,dict):
        s=s.get("e164") or s.get("number") or s.get("phone")
    value=re.sub(r"\D","",s or "")
    if len(value)==11 and value[0]=="1":
        value=value[1:]
    return value if len(value)==10 else ""


_SUFFIX={"road":"rd","street":"st","avenue":"ave","drive":"dr","lane":"ln","court":"ct","boulevard":"blvd","unit":"#","apartment":"#","apt":"#",
         "north":"n","south":"s","west":"w","east":"e","northwest":"nw","northeast":"ne","southeast":"se","southwest":"sw",
         "highway":"hwy","terrace":"ter","trail":"trl","parkway":"pkwy","circle":"cir","place":"pl","way":"way","suite":"#","square":"sq"}
_STATES=dict(pair.split("=") for pair in
    "alabama=al;alaska=ak;arizona=az;arkansas=ar;california=ca;colorado=co;connecticut=ct;delaware=de;district of columbia=dc;florida=fl;georgia=ga;hawaii=hi;idaho=id;illinois=il;indiana=in;iowa=ia;kansas=ks;kentucky=ky;louisiana=la;maine=me;maryland=md;massachusetts=ma;michigan=mi;minnesota=mn;mississippi=ms;missouri=mo;montana=mt;nebraska=ne;nevada=nv;new hampshire=nh;new jersey=nj;new mexico=nm;new york=ny;north carolina=nc;north dakota=nd;ohio=oh;oklahoma=ok;oregon=or;pennsylvania=pa;rhode island=ri;south carolina=sc;south dakota=sd;tennessee=tn;texas=tx;utah=ut;vermont=vt;virginia=va;washington=wa;west virginia=wv;wisconsin=wi;wyoming=wy".split(";"))

def street(value):
    text=re.sub(r"\b([ns])[. ]+([ew])\b",r"\1\2",norm(value))
    text=re.sub(r"\bco\.? (?:rd|road)\b","county rd",text)
    return " ".join(_SUFFIX.get(w,w) for w in re.findall(r"[a-z0-9]+|#",text))

def state_code(value):
    return _STATES.get(norm(value),norm(value))

def addresses(profile):
    lead=profile["lead"]; first=clean_address(profile.get("property_street") or lead.get("property_line1"))
    unit=street(lead.get("property_unit")).removeprefix("# ").strip()
    if unit and not re.search(r"#\s*"+re.escape(unit)+r"$",first):
        first+=" # "+unit
    if not first:return set()
    city=street(profile.get("property_city") or lead.get("property_city")); state=state_code(profile.get("property_state") or lead.get("property_state"))
    zipcode=str(profile.get("property_postal_code") or lead.get("property_zip") or "")[:5]
    states={state}|{street(k) for k,v in _STATES.items() if v==state}
    bases={first}
    for st in states:
        for suffix in ([city,st,zipcode],[city,st],[st,zipcode]):
            tail=" "+" ".join(suffix)
            if all(suffix) and first.endswith(tail):
                stripped=first[:-len(tail)]
                if re.match(r"^\d+[a-z]? .+ .+",stripped):bases.add(stripped)
    forms=set(bases)
    for s in states:
        for suffix in ([city,s,zipcode],[city,s],[s,zipcode],[city,zipcode],[city],[zipcode]):
            if all(suffix):
                forms.update(" ".join([subject,*suffix]) for subject in bases)
    return forms


def clean_address(raw):
    no_country=re.sub(r"(?:,?\s+(?:usa|u\.?s\.?a?\.?|united states(?: of america)?))\s*$","",raw or "",flags=re.I)
    return street(re.sub(r"\b(\d{5})-\d{4}\s*$",r"\1",no_country))


def time_at(value):
    d=datetime.fromisoformat(str(value).replace("Z","+00:00"))
    if d.tzinfo is None:
        raise Closed("source date has no timezone")
    return d.astimezone(timezone.utc)


def identity_gap(contact,profile,binding=None,inquiry=None,unique_phone=False):
    gh_phone=phone(contact.get("phone")); lead=profile["lead"]; seller=profile.get("contact") or {}
    phones={phone(p.get("e164")) for p in profile.get("phones",[]) if not p.get("bad_at")}
    lid=profile.get("lead_id")
    if not lid or lead.get("id")!=lid or not seller.get("id") or lead.get("contact_id")!=seller["id"]:
        return "native seller and property IDs do not agree"
    if not gh_phone or gh_phone not in phones:return "current GHL phone differs from all verified Leo seller phones"
    email=(norm(contact.get("email")),norm(profile.get("email") or seller.get("email")))
    submitted=clean_address(contact.get("address1")); native=addresses(profile)
    binding=binding or {}
    def digest(value):return hashlib.sha256(value.encode()).hexdigest()
    stable=(binding.get("ghl_contact")==contact.get("id") and binding.get("leo_lead")==lid and
            binding.get("leo_contact")==seller["id"] and binding.get("source_phone_sha")==digest(gh_phone))
    if email[0] and email[1] and email[0]!=email[1]:
        verified=binding.get("reviewed_email_variance") or {}
        if not (unique_phone and stable and submitted and submitted in native and
                verified.get("ghl_email")==digest(email[0]) and verified.get("leo_email")==digest(email[1]) and
                verified.get("native_street")==digest(street(profile.get("property_street") or lead.get("property_line1")))):
            return "populated GHL and Leo email identities disagree"
    if submitted and native and submitted not in native:
        return "submitted address differs from the native subject property or unit"
    conflicts=[]
    for label,gh_value,leo_value in (
        ("city",norm(contact.get("city")),norm(profile.get("property_city") or lead.get("property_city"))),
        ("state",state_code(contact.get("state")),state_code(profile.get("property_state") or lead.get("property_state"))),
        ("ZIP",str(contact.get("postalCode") or "")[:5],str(profile.get("property_postal_code") or lead.get("property_zip") or "")[:5])):
        if gh_value and leo_value and gh_value!=leo_value:conflicts.append(label)
    if conflicts:return "populated location differs in "+", ".join(conflicts)
    if (email[0] and email[0]==email[1]) or (submitted and submitted in native):return None
    if not stable:return "no historical cross-system binding or second current source"
    if not unique_phone:return "seller phone shared across deals or absent from exact search"
    if not inquiry or not lead.get("created_at"):return "original inquiry timestamp missing"
    if time_at(inquiry).replace(second=0,microsecond=0)!=time_at(lead["created_at"]).replace(second=0,microsecond=0):
        return "historical identity known but original inquiry minute is uncorroborated"
    return None


def identity(contact,profile,binding=None,inquiry=None,unique_phone=False):
    return identity_gap(contact,profile,binding,inquiry,unique_phone) is None


def protected(profile):
    lead=profile["lead"]
    stage=norm(profile["stage"].get("name")); board=norm(profile["board"].get("kind"))
    if not stage or not board:
        raise Closed("missing Leo stage or board")
    return (stage in {"sold","canceled","cancelled"} or
            bool(re.search(r"\b(under contract|closed|funded|executed|welcome call|cancelled contract)\b",stage)) or
            board in {"dispo","disposition","dispositions","transaction","transactions","closed","funded"} or
            any(lead.get(k) for k in ("contract_date","closing_date","contract_credit_revoked_at","first_leg_id","contract_price")))


def note_target(body,profile):
    label,_,reason=body.partition(":")
    label=norm(label); reason=norm(reason)
    if "\n" in body or len(body)>350 or re.search(r"\b(maybe|unless|actually|but|might|possibly|not sure|probably|if|however)\b",reason):
        return None
    direct={"dead, not selling":"Not Interested","dead, opted out":"Not Interested","dead, spam":"Spam",
            "dead, out of market":"Out Of Area"}
    affirmations={
        "dead, not selling":r"(?:(?:seller|owner) (?:is not selling|is keeping (?:the|their) (?:house|property)))[.! ]*",
        "dead, opted out":r"(?:seller (?:opted out|requested no contact)|do not contact)[.! ]*",
        "dead, spam":r"(?:spam|(?:verified |confirmed )?(?:spam|non[- ]seller)(?: caller)?)[.! ]*",
        "dead, out of market":r"(?:outside (?:our|fhb) (?:service area|market)|out of area)[.! ]*",
    }
    if label in direct and (not reason or re.fullmatch(affirmations[label],reason)):
        return direct[label]
    if label in {"dead, fhb passed","dead, underwriting"}:
        if re.fullmatch(r"(?:(?:the )?(?:seller|owner) )?(?:owe[sd]? too much|(?:is )?underwater|(?:has )?negative equity)[.! ]*",reason):
            return "Owes Too Much"
        if re.fullmatch(r"(?:(?:the |this )?(?:property|house|home) (?:is |has |is in ))?(?:mixed[- ]use|commercial|poor condition|uninhabitable)[.! ]*",reason):
            return "Bust"
    if documented_rejection(body,profile):return "Offer Made - Cold"
    if label=="cold, offer is too low" and amount(profile["lead"].get("offer_amount")) is not None:
        return "Offer Made - Cold"
    return None


SELLER_TERMINAL=re.compile(r"(?:i(?:'m| am) (?:not interested(?: in selling(?: (?:my|the) (?:house|property))?)?|keeping (?:my|the) (?:house|property))|i (?:do not|don't) want to sell(?: (?:my|the) (?:house|property))?|(?:please )?(?:remove me from your list|stop (?:texting|calling|contacting) me))[.! ]*",re.I)


def seller_target(text):
    if SELLER_TERMINAL.fullmatch(text):
        return "Not Interested"
    for pattern,target in (
        (r"(?:i am|i'm) (?:a|the) wholesaler[.! ]*","Wholesaler"),
        (r"i own the (?:mobile|manufactured) home (?:but |and )?(?:i )?(?:do not|don't) own the land[.! ]*","Doesn't Own Land"),
        (r"(?:my|the) (?:house|property) is (?:currently )?listed (?:with (?:my|an?) (?:realtor|agent)|on the mls)[.! ]*","Listed"),
        (r"i (?:only want|will only accept) (?:full )?retail (?:value|price)[.! ]*","Seller Asking Retail"),
        (r"i (?:do )?want to sell (?:my|the) (?:house|property)[.! ]*","Opportunity")):
        if re.fullmatch(pattern,text,re.I):
            return target
    return None


def attorney_listing_plans(messages,profile,lid):
    """Identify an attributable seller's consecutive messages about attorney control and a future listing."""
    rows=sorted((m for m in messages if m.get("leadId")==lid),key=lambda m:(m.get("createdAt",""),m.get("id","")))
    targets=set()
    for prev,curr in zip(rows,rows[1:]):
        if any(m.get("direction")!="inbound" or m.get("isReaction") or m.get("logged") or
               not attributed(profile,lid,m,m.get("fromE164")) for m in (prev,curr)):
            continue
        if not 0<=(time_at(curr["createdAt"])-time_at(prev["createdAt"])).total_seconds()<=300:
            continue
        a,b=(norm(m.get("body")).replace("’","'") for m in (prev,curr))
        if re.search(r"\b(?:other|different|another|second|previous) (?:property|house|home)|\b(?:already listed|currently listed|on the mls)\b",a+" "+b):
            continue
        control=(re.search(r"\b(?:attorney|lawyer)\b.{0,60}\b(?:taking|in) control\b",a)
                 and re.search(r"\b(?:zero|no) control over (?:the|my) property\b",a))
        planned=re.fullmatch(r"(?:he|she|the attorney|my attorney)'?s? (?:is )?going to be listing it soon[.! ]*(?:i (?:would )?think (?:worst|worse)[ -](?:case )?scenario (?:this |next )?(?:spring|summer|fall|winter)[.! ]*)?",b)
        if control and planned:
            targets.add(curr["id"])
        if (prev["id"] in targets and re.fullmatch(r"(?:to make things worse,? )?(?:my |the )?(?:lawyer|attorney) only (?:talks|speaks) to my (?:sister|brother|mother|father)(?: because my family is nothing but drama)?[.! ]*",b)):
            targets.add(curr["id"])
    return targets


def classify(profile,streams,since,stage,known_unresolved=False,revised=(),implicit_subject=False):
    """Only an exact dated disposition or unqualified first-person outcome qualifies."""
    lid=profile["lead_id"]; facts=[]; unanswered=[]; had_contact=False; owner_requests=set()
    subject=profile.get("property_street") or profile["lead"].get("property_line1") or ""
    unit=profile["lead"].get("property_unit")
    if unit and str(unit).lower() not in subject.lower().split():subject+=" unit "+str(unit)
    can_qualify=not stage.startswith("Offer Made") and not (profile["lead"].get("offer_amount_at") and amount(profile["lead"].get("offer_amount")))
    future_listing=attorney_listing_plans(streams["messages"],profile,lid)
    engaged=[time_at(m["createdAt"]) for m in streams["messages"] if m.get("direction")=="inbound" and not m.get("logged")
             and attributed(profile,lid,m,m.get("fromE164")) and active_seller(m.get("body") or "")]

    for note in streams["notes"]:
        body=(note.get("body") or "").strip()
        if (note.get("leadId")==lid and note.get("kind")=="text" and isinstance(note.get("author"),dict)
                and (note["author"].get("id") or note["author"].get("userId")) and body and not re.search(r"^\s*(?:\[Previous CRM fields\]|Acquisition summary|AI summary|Leo \(AI|\* )",body,re.I)):
            stamp=time_at(note.get("editedAt") or note["createdAt"])
            original_time=time_at(note["createdAt"])
            target=note_target(body,profile) if (not note.get("editedAt") or 0<=(stamp-original_time).total_seconds()<=120) else None
            if (norm(body)=="cold, not ready" and any(0<=(stamp-t).total_seconds()<=3*86400 for t in engaged)
                    and amount(profile["lead"].get("offer_amount")) is None):
                target="Opportunity"
            if target=="Offer Made - Cold":
                offer_at=profile["lead"].get("offer_amount_at")
                if not offer_at or (time_at(offer_at)-stamp).total_seconds()>120:
                    target=None
            if (len(body)<=500 and re.search(r"\b(?:tim,? (?:can|could|will) you decide|(?:i|we) need tim to decide|awaiting tim.?s decision)\b",body,re.I)
                    and re.search(r"\b(?:whether to (?:pursue|pass|qualify|stop pursuing)|which (?:ppc )?grade|grade as|keep (?:this|the lead) as)\b",body,re.I)
                    and not re.search(r"\b(?:decided|resolved|already handled|no longer|if (?:so|needed))\b",body,re.I)):
                owner_requests.add(note["id"]);target=None
            facts.append((stamp,target,"note",note["id"]))
    for msg in streams["messages"]:
        if msg.get("isReaction") or msg.get("logged"):
            continue
        if msg.get("direction")=="outbound":
            if (msg.get("sentBy") and msg.get("sentVia") not in {"bot","workflow","drip"} and
                attributed(profile,lid,msg,msg.get("toE164")) and
                re.search(r"\b(?:offer|under contract|purchase agreement|listed|selling|sold|mortgage|payoff)\b", msg.get("body") or "",re.I)):
                facts.append((time_at(msg["createdAt"]),None,"outbound_human_text",msg["id"]))
            continue
        if msg.get("direction")!="inbound" or not attributed(profile,lid,msg,msg.get("fromE164")):
            continue
        body=(msg.get("body") or "").strip()
        had_contact=True
        dest=seller_target(body) or ("Opportunity" if active_seller(body) or msg["id"] in future_listing else None)
        if dest is None and can_qualify and postponed_intent([("seller",body)],subject,implicit_subject):
            dest="Opportunity"
        facts.append((time_at(msg["createdAt"]),dest,"seller_text",msg["id"]))
    for call in streams["calls"]:
        other=call.get("fromE164") if call.get("direction")=="inbound" else call.get("toE164")
        if not attributed(profile,lid,call,other):
            continue
        at=time_at(call["startedAt"]); transcript=call.get("transcript")
        if (call.get("direction")=="outbound" and (call.get("voicemail") is True or
            norm(call.get("status")) in {"no-answer","busy","no_answer","no answer"})):
            unanswered.append(call["id"])
            continue
        if call.get("answeredAt") or call.get("direction")=="inbound" or transcript:
            had_contact=True
            spoken=turns(transcript)
            seller=[line for role,line in spoken if role=="seller"]
            target=seller_target(seller[-1]) if seller else None
            if any(seller_target(line)!=target and not re.fullmatch(r"(?:hello|hi|yes|no|okay|ok|thank you)[.! ]*",line,re.I) for line in seller[:-1]):
                target=None
            if target is None and can_qualify and postponed_intent(spoken,subject,implicit_subject):
                target="Opportunity"
            if outside_sale(spoken,subject,implicit_subject):
                target="Bust"
            facts.append((at,target,"call",call["id"]))
    recent=sorted([f for f in facts if since is None or f[0]>since or f[3] in revised],
                  key=lambda f:(f[0],f[2],f[3]))
    if recent and since and recent[-1][0]<=since and any(f[0]>recent[-1][0] for f in facts):
        return None,"changed historical evidence precedes a later documented outcome",[(recent[-1][2],recent[-1][3])]
    if recent:
        end=recent[-1][0]; last=[r for r in recent if r[0]==end]
        dests={r[1] for r in last}
        if len(dests)==1 and None not in dests:
            return next(iter(dests)),"dated human or seller disposition",[(r[2],r[3]) for r in last]
        refs=[(r[2],r[3]) for r in last]
        if any(r[3] in owner_requests for r in last):
            return None,"A rep requested Tim's decision on pursuing or grading this lead",refs
        if len(dests)>1 and None not in dests:
            return None,"Same-time primary sources disagree on the PPC grade: "+" / ".join(sorted(dests)),refs
        return None,"latest human or seller evidence needs interpretation",refs
    if since is None and not had_contact and len(set(unanswered))>=2 and stage=="New PPC Leads" and norm(profile["stage"]["name"]) in {"no contact","no contact made","attempted contacted"}:
        return "No Contact","multiple unanswered calls without documented seller contact",[("call",c) for c in sorted(set(unanswered))]
    if not since or known_unresolved:
        return None,"insufficient evidence for a grading decision",[]
    return stage,"existing reviewed grade retained",[]
