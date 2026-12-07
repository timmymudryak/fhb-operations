"""Conservative, repeatable PPC grading from identified first-party evidence."""
from datetime import datetime,timezone
import re
from ppc_highlevel import Closed
from field_evidence import attributed

def norm(s):
    return " ".join(str(s or "").lower().split())

def phone(s):
    if isinstance(s,dict):
        s=s.get("e164") or s.get("number") or s.get("phone")
    value=re.sub(r"\D","",s or "")
    if len(value)==11 and value[0]=="1":
        value=value[1:]
    return value if len(value)==10 else ""


def street(value):
    aliases={"road":"rd","street":"st","avenue":"ave","drive":"dr","lane":"ln","court":"ct","boulevard":"blvd","unit":"#","apt":"#"}
    return " ".join(aliases.get(w,w) for w in re.findall(r"[a-z0-9]+|#",norm(value)))


def time_at(value):
    d=datetime.fromisoformat(str(value).replace("Z","+00:00"))
    if d.tzinfo is None:
        raise Closed("source date has no timezone")
    return d.astimezone(timezone.utc)


def identity(contact,profile):
    gh_phone=phone(contact.get("phone"))
    phones={phone(p.get("e164")) for p in profile.get("phones",[]) if not p.get("bad_at")}
    lid=profile.get("lead_id"); lead=profile["lead"]
    if (not lid or lead["id"]!=lid or not profile["contact"]["id"] or
        lead["contact_id"]!=profile["contact"]["id"] or not gh_phone or gh_phone not in phones):
        return False
    email=(norm(contact.get("email")),norm(profile.get("email")))
    unit=street(lead.get("property_unit"))
    address=street(profile.get("property_street") or lead.get("property_line1"))
    if unit and not re.search(r"(?:#|unit|apt|suite)\s*"+re.escape(unit)+r"$",address):
        address+=" # "+unit
    address=(street(contact.get("address1")),address)
    if any(a and b and a!=b for a,b in (email,address)):
        return False
    for label in ("city","state"):
        a,b=norm(contact.get(label)),norm(profile.get("property_"+label))
        if a and b and a!=b:
            return False
    zip_a,zip_b=str(contact.get("postalCode") or "")[:5],str(profile.get("property_postal_code") or "")[:5]
    if zip_a and zip_b and zip_a!=zip_b:
        return False
    return any(a and b and a==b for a,b in (email,address))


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
    if label in direct:
        return direct[label]
    if label in {"dead, fhb passed","dead, underwriting"}:
        if re.search(r"\b(owe[sd]? too much|negative equity|underwater)\b",reason):
            return "Owes Too Much"
        if re.search(r"\b(mixed use|commercial|poor condition|uninhabitable)\b",reason):
            return "Bust"
    amount=profile["lead"].get("offer_amount")
    if label=="cold, offer is too low" and type(amount) in (int,float) and amount>0:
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


def classify(profile,streams,since,stage,known_unresolved=False,revised=()):
    """Only an exact dated disposition or unqualified first-person outcome qualifies."""
    lid=profile["lead_id"]; facts=[]; unanswered=[]; had_contact=False
    for note in streams["notes"]:
        body=(note.get("body") or "").strip()
        if (note.get("leadId")==lid and note.get("kind")=="text" and isinstance(note.get("author"),dict)
                and note["author"].get("id") and body and not re.search(r"^\s*(?:\[Previous CRM fields\]|Acquisition summary|AI summary|\* )",body,re.I)):
            stamp=time_at(note.get("editedAt") or note["createdAt"])
            target=note_target(body,profile) if not note.get("editedAt") or note.get("editedAt")==note.get("createdAt") else None
            if target=="Offer Made - Cold":
                offer_at=profile["lead"].get("offer_amount_at")
                if not offer_at or time_at(offer_at)>stamp:
                    target=None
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
        dest=seller_target(body)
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
            lines=(transcript or "").strip().splitlines() if isinstance(transcript,str) else []
            seller=[l[7:].strip() for l in lines if l.startswith("Seller:")]
            target=seller_target(seller[-1]) if seller else None
            if any(seller_target(line)!=target and not re.fullmatch(r"(?:hello|hi|yes|no|okay|ok|thank you)[.! ]*",line,re.I) for line in seller[:-1]):
                target=None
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
        return None,"latest human or seller evidence needs interpretation",[(r[2],r[3]) for r in last]
    if since is None and not had_contact and len(set(unanswered))>=2 and stage=="New PPC Leads" and norm(profile["stage"]["name"]) in {"no contact","no contact made","attempted contacted"}:
        return "No Contact","multiple unanswered calls without documented seller contact",[("call",c) for c in sorted(set(unanswered))]
    if not since or known_unresolved:
        return None,"insufficient evidence for a grading decision",[]
    return stage,"existing reviewed grade retained",[]
