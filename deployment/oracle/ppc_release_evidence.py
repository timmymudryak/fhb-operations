"""Independently rebind a calibrated suggestion to fresh native evidence before considering a write."""
import hashlib
import re

from field_evidence import attributed
from ppc_decisions import note_target,seller_target,time_at
from ppc_outcomes import CAVEAT,active_seller,documented_rejection,mentioned_subjects,outside_sale,postponed_intent,turns
from ppc_semantic_review import evaluate,prepare


def verified_refs(profile,stream):
    lid=profile["lead_id"];verified=set()
    for kind in ("calls","messages"):
        for row in stream[kind]:
            field="fromE164" if row.get("direction")=="inbound" else "toE164"
            if kind=="calls" and row.get("transcript") and not turns(row["transcript"]):continue
            if row.get("direction") in {"inbound","outbound"} and attributed(profile,lid,row,row.get(field)):
                verified.add((kind,row["id"]))
    for note in stream["notes"]:
        if (note.get("leadId")==lid and note.get("kind")=="text" and isinstance(note.get("author"),dict)
                and note["author"].get("userId") and not re.search(r"^\s*(?:\[Previous CRM fields\]|Acquisition summary|AI summary|Leo \(AI|\* )",note.get("body") or "",re.I)):
            verified.add(("notes",note["id"]))
    return verified


def rehydrate(proposal,profile,stream,start):
    """Recompute each quote against the complete current source and speaker, including latest-event coverage."""
    from ppc_openai_review import MAX_REQUEST
    records,originals,times=prepare(profile["lead_id"],stream,start,verified_refs(profile,stream),max_bytes=MAX_REQUEST)
    index={(t["kind"],t["id"],t["turn"]):t for t in records}
    citations=[];cited=[]
    for c in proposal["citations"]:
        row=index[(c["kind"],c["id"],c["turn"])]
        pos,length=c["start"],c["length"]
        if type(pos)!=int or type(length)!=int or pos<0 or length<1:return []
        quote=row["text"][pos:pos+length]
        if len(quote)!=length or hashlib.sha256(quote.encode()).hexdigest()!=c["quote_sha256"]:return []
        citations.append({k:c[k] for k in ("kind","id","at","turn","speaker")}|{"quote":quote})
        if row["kind"]=="calls" and row["speaker"]=="seller":
            later=[t for t in records if t["kind"]=="calls" and t["id"]==row["id"] and t["speaker"]=="seller" and t["turn"]>row["turn"]]
            substantive=any(not re.fullmatch(r"(?:okay|ok|yep|yes|no|thanks|thank you|goodbye|bye|you too)[.! ,]*",t["text"],re.I) for t in later)
            row={**row,"subsequent_seller_detail":substantive}
        cited.append(row)
    rebuilt=evaluate({k:proposal[k] for k in ("status","reason","suggested_stage")}|{"citations":citations},records,originals,times)
    if rebuilt["citations"]!=proposal["citations"]:return []
    return cited


MULTI=r"\b(?:another|other|different|previous|second) (?:house|home|property|place|one)|\b(?:my|our) (?:friend|neighbor|mother|brother|sister)(?:'s|’s) (?:house|home|property)"
CONDITIONAL=r"\b(?:unless|until|for now|right now|at this time|not yet|later|next (?:month|year|week)|this spring|hypothetical(?:ly)?|if|would consider|might|maybe|just an example)\b"


def independent_outcome(stage,cited,stream,profile,unique_phone):
    """The model's classification alone is insufficient to release a pipeline change."""
    if not cited:
        return False
    latest_time=max(time_at(t["at"]) for t in cited)
    current=[t for t in cited if time_at(t["at"])==latest_time]
    seller=[t["text"].lower().replace("’","'") for t in current if t["speaker"]=="seller" and not t.get("subsequent_seller_detail")]
    human=[t["text"] for t in current if t["speaker"]=="human_note"]
    grouped={(t["kind"],t["id"]) for t in current}
    call_rows=[c for c in stream["calls"] if ("calls",c["id"]) in grouped]
    combined=" ".join(t.get("transcript") or "" for t in call_rows if isinstance(t.get("transcript"),str)).lower()
    subject=profile.get("property_street") or profile["lead"].get("property_line1") or ""
    if profile["lead"].get("property_unit"):subject+=" unit "+str(profile["lead"]["property_unit"])
    context=combined+" "+" ".join(t["text"] for t in cited)
    if re.search(MULTI,context,re.I) or mentioned_subjects(context.lower(),subject) is False:return False
    if any(note_target(text,profile) not in (None,stage) for text in human):
        return False
    if any(note_target(text,profile)==stage for text in human):
        if stage=="Offer Made - Cold":
            offer_at=profile["lead"].get("offer_amount_at")
            return bool(offer_at and any(t["speaker"]=="human_note" and documented_rejection(t["text"],profile)
                and abs((time_at(t["at"])-time_at(offer_at)).total_seconds())<=120 for t in current))
        return True
    if stage=="Bust":
        return any(outside_sale(turns(c["transcript"]),subject,unique_phone) for c in call_rows)
    if stage=="Opportunity":
        if profile["lead"].get("offer_amount_at") or profile["lead"].get("contract_date"):
            return False
        if any(active_seller(text) for text in seller):
            return True
        for call in call_rows:
            dialogue=turns(call.get("transcript"))
            supporting=[t for t in current if t["kind"]=="calls" and t["id"]==call["id"]]
            quoted=[(t["speaker"],t["text"]) for t in sorted(supporting,key=lambda t:t["turn"])]
            if postponed_intent(dialogue,subject,unique_phone) and postponed_intent(quoted,subject,unique_phone):
                return True
        return False
    if stage=="Not Interested":
        for text in seller:
            if re.search(CONDITIONAL,text) or CAVEAT.search(text):continue
            if re.fullmatch(r"(?:thanks[, ]+|thank you[, ]+|no[, ]+|well[, ]+)?(?:i|we)(?: have|'ve)? (?:made (?:my|our) decision to keep|decided to keep) (?:this|the|our|my) (?:house|home|property)(?:[,. ]+(?:please )?(?:take (?:me|us) off (?:your|the) list|stop (?:calling|texting)(?: (?:me|us))?))?[.! ]*",text):
                return True
            if re.fullmatch(r"(?:please )?(?:remove|take) (?:me|us) (?:from|off) (?:your|the) (?:call|contact|text|marketing) list(?:[,. ]+(?:i|we)(?: am| are|'m|'re) (?:not selling|keeping (?:the|my|our) (?:home|house|property)))?[.! ]*",text):
                return True
    if stage=="Seller Asking Retail":
        for text in seller:
            if re.search(CONDITIONAL,text) or CAVEAT.search(text):continue
            if seller_target(text)==stage:return True
            if re.fullmatch(r"(?:no[, ]+)?(?:i|we) (?:will only (?:accept|sell for)|(?:am|are) only (?:asking|looking) for) (?:the )?full (?:market|retail) (?:value|price)(?: for (?:my|our|the) (?:home|house|property))?[.! ]*",text):
                return True
        return False
    if stage=="Spam":
        return any(re.fullmatch(r"(?:dead\s*[,/-]\s*)?(?:confirmed (?:spam|non[- ]seller)(?: caller)?|non[- ]seller[, ]+wrong business)[.! ]*",x,re.I) for x in human)
    if stage=="Listed":
        return any(re.fullmatch(r"(?:yes[, ]+)?(?:i|we)(?: have|'ve) (?:already )?listed (?:the|our|my) (?:house|home|property) (?:with (?:my|our|an?) (?:agent|realtor)|on the mls)[.! ]*",x) for x in seller)
    return False


def approval_for(proposal,profile,stream,start,unique,provider):
    """Each authorization binds the real response, calibrated stage and freshly re-read sources."""
    if not isinstance(proposal,dict) or proposal.get("status")!="proposal" or not proposal.get("provider_receipt"):
        return None
    # Each component fails closed independently when enrollment or a successful
    # calibration is absent. No network action is taken during receipt checks.
    from ppc_openai_review import verify_provider_receipt,matches_current_request
    context=provider.release_context() if provider else None
    if not context or not verify_provider_receipt(proposal,context):return None
    if not matches_current_request(proposal,profile,stream,start,verified_refs(profile,stream)):return None
    stage=proposal["suggested_stage"]
    from ppc_calibration import authorize_stage
    valid=authorize_stage(stage,context=context)
    if valid.get("permitted") is not True or not re.fullmatch(r"[0-9a-f]{64}",valid.get("receipt_sha256") or ""):
        return None
    try:
        cited=rehydrate(proposal,profile,stream,start)
        if not cited or not independent_outcome(stage,cited,stream,profile,unique):return None
    except (ValueError,TypeError,KeyError,IndexError):
        return None
    refs=[]
    for t in cited:
        kind={"calls":"call","notes":"note","messages":"seller_text" if t["speaker"]=="seller" else "outbound_human_text"}[t["kind"]]
        if (kind,t["id"]) not in refs:refs.append((kind,t["id"]))
    return {"stage":stage,"model":context,"calibration_sha256":valid["receipt_sha256"],"refs":refs}
