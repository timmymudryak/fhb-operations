"""Read attributable dialogue and narrow human decisions using original speaker chronology."""
from decimal import Decimal,InvalidOperation
import re

MONEY=r"\$\s*([\d,]+(?:\.\d+)?)\s*([kK])?"
CAVEAT=re.compile(r"\b(?:hypothetical|illustrative|estimate|possibly|maybe|thinking|could (?:perhaps )?offer|might offer|proposed|not approved|not confirmed)\b",re.I)

def amount(value):
    try:
        x=Decimal(str(value).replace(",",""))
        return x if x.is_finite() and x>0 else None
    except (ValueError,InvalidOperation):
        return None

def usd(m):
    n=amount(m[1])
    return n*(1000 if m[2] else 1) if n is not None else None

def documented_rejection(body,profile):
    lead=profile["lead"]; note=body.strip().lower().replace("’","'")
    if CAVEAT.search(note) or str(lead.get("temperature") or "").lower()!="cold" or not lead.get("offer_amount_at"):
        return False
    result=re.fullmatch(r"offer (?:is |was )?(?:way )?(?:off from what (?:she|he|they)(?:'d)? want|too low)\s*[-–,;.]\s*(cash|novation)\s*"+MONEY+r"\s*[-–,;.]\s*(?:she|he|they) wants?\s*"+MONEY+r"[. ]*",note)
    if not result or str(lead.get("offer_type") or "").lower()!=result[1]:
        return False
    proposed=amount(result[2]); asks=amount(result[4])
    if None in (proposed,asks):
        return False
    proposed*=1000 if result[3] else 1
    asks*=1000 if result[5] else 1
    return proposed==amount(lead.get("offer_amount")) and asks>proposed

def active_seller(text):
    text=" ".join(text.lower().replace("’","'").split())
    return bool(re.search(r"\b(?:i (?:need|want) to know|what would|what would your)\b.{0,65}(?:as[ -]is|[\"']as is[\"']).{0,15}offers?\b",text)
                and re.search(r"\b(?:moving|move|time to (?:move|arrange)|sale structure|sale timeline)\b",text)
                and not re.search(r"\b(?:not (?:interested|selling)|don't want to sell|already sold|do not contact)\b",text))

def dialogue(transcript):
    if isinstance(transcript,list):
        parts=[]
        for segment in transcript:
            if not isinstance(segment,dict):
                return []
            speaker=segment.get("speaker") or segment.get("speakerLabel")
            words=segment.get("text") or segment.get("utterance")
            if not isinstance(speaker,str) or not isinstance(words,str):
                return []
            parts.append(speaker+": "+words)
        transcript="\n".join(parts)
    if not isinstance(transcript,str):return []
    parts=[]
    pattern=r"^(?:\[?\d{1,2}:\d{2}(?::\d{2})?\]?\s*)?(Seller|Rep|Agent|Speaker\s+(?:[12AB]))\s*:\s*(.*)"
    for line in transcript.splitlines():
        match=re.match(pattern,line.strip(),re.I)
        if match:parts.append((match[1].lower().strip(),match[2].strip()))
        elif line.strip() and parts:
            if re.match(r"^[\w -]{1,30}:\s",line):return []
            parts[-1]=(parts[-1][0],parts[-1][1]+" "+line.strip())
    return parts

def turns(transcript):
    rows=dialogue(transcript)
    distinct={role for role,_ in rows}
    if distinct in ({"seller","rep"},{"seller","agent"}):
        seller=" ".join(txt for role,txt in rows if role=="seller")
        if re.search(r"\b(?:after (?:the )?(?:tone|beep)|mailbox (?:is |has )?(?:full|not been set up)|leave (?:your |a )?message|automated voice messaging system)\b",seller,re.I):
            return []
        if re.search(r"\b(?:this is|i am|i'm|it's) (?:ben(?:jamin)?|roman|maris[as]a?|cris(?:tian)?|tim(?:my|othy)?)\b.{0,55}\b(?:fast home buyer|verified home buyer|best home bar)\b",seller,re.I):
            return []
        return [("seller" if role=="seller" else "rep",txt) for role,txt in rows]
    if distinct not in ({"speaker 1","speaker 2"},{"speaker a","speaker b"}):
        return []
    introducers=set()
    for label in distinct:
        # Require both the original staff self-introduction and FHB identity together.
        intro=" ".join(t for role,t in rows[:7] if role==label)
        if re.search(r"\b(?:this is|i am|i'm|it's) (?:ben(?:jamin)?|roman|maris[as]a?|cris(?:tian)?|tim(?:my|othy)?)\b.{0,55}\b(?:fast home buyer|verified home buyer|best home bar)\b",intro,re.I):
            introducers.add(label)
    if len(introducers)!=1:return []
    return [("rep" if role in introducers else "seller",txt) for role,txt in rows]

def mentioned_subjects(all_words,property_street):
    aliases={"street":"st","road":"rd","drive":"dr","lane":"ln","avenue":"ave","court":"ct","boulevard":"blvd","circle":"cir","place":"pl","terrace":"ter","apartment":"unit","apt":"unit","north":"n","south":"s","east":"e","west":"w"}
    def canonical(text):
        return " ".join(aliases.get(token,token) for token in re.findall(r"[a-z0-9]+",text.lower().replace("#"," unit ")))
    ending=r"(?:street|st|road|rd|drive|dr|lane|ln|avenue|ave|court|ct|boulevard|blvd|circle|cir|place|pl|terrace|ter|way)"
    address_pattern=r"\b\d{1,6} (?:[a-z0-9]+ ){1,5}?"+ending+r"\b(?:\.? (?:north|south|east|west|n|s|e|w)\b)?(?:[ ,]+(?:unit|apt|apartment|#)\s*[a-z0-9-]+)?"
    mentioned=re.findall(address_pattern,all_words)
    subject=canonical(property_street or "")
    if not mentioned:return None
    return bool(subject and all(canonical(addr)==subject for addr in mentioned))


def postponed_intent(rows,subject,allow_implicit=False):
    """An identified seller wants to sell this property and asks to resume the conversation later."""
    if not rows:return False
    joined=" ".join(text.lower().replace("’","'") for _,text in rows)
    named=mentioned_subjects(joined,subject)
    if named is False or (named is None and not allow_implicit):return False
    if re.search(r"\b(?:hypothetical(?:ly)?|suppose|already sold|not selling|not interested|(?:don't|do not|never) (?:want to sell|call|contact)|under contract|accepted (?:the|an) offer|no longer selling|changed my mind|for example|another (?:house|property)|(?:other|second|different|neighbor's|friend's) (?:property|house|home))\b",joined):
        return False
    if re.search(r"\b(?:if|whether|might|maybe|not sure|unlikely|wasn't|weren't)\b.{0,50}\b(?:sell|selling|interested|wants?|agrees?)\b|\b(?:want to sell|interested in selling)\b.{0,20}\b(?:only if|if|unless|another)\b",joined):
        return False
    present=False
    for i,(role,text) in enumerate(rows):
        if role!="seller":continue
        text=text.lower().replace("’","'")
        direct=re.search(r"\b(?:i|we) (?:(?:do|still|definitely|absolutely|really) )?(?:want|need) to sell (?:this|my|our|the) (?:property|house|home)\b|\b(?:i(?:'m| am)|we(?:'re| are)) (?:still )?interested in selling (?:this|my|our|the) (?:property|house|home)\b",text)
        question=rows[i-1][1].lower().replace("’","'") if i and rows[i-1][0]=="rep" else ""
        sale_question=(re.search(r"\b(?:are you|do you) (?:guys )?(?:still )?(?:interested in selling|want to sell|looking to sell)\b",question)
                       or (named is True and "?" in question and re.search(r"\byou(?:'re| are) (?:still )?looking to sell (?:a|the|this|your) (?:property|house|home)\b",question)))
        reply=(sale_question
               and re.match(r"^(?:(?:yes|yeah|yep|absolutely)\b|(?:i am|we are|i do|we do)(?:[.!?,]|$))",text))
        present=present or bool(direct or reply)
    seller=" ".join(t.lower().replace("’","'") for role,t in rows if role=="seller")
    later=re.search(r"\b(?:call|talk|speak|reach|follow up|try|contact)(?: [a-z']+){0,9} (?:next (?:week|monday|tuesday|wednesday|thursday|friday)|tomorrow|after (?:my |this )?shift)\b",seller)
    seller_callback=re.search(r"\b(?:i|we) can (?:give you a call|call you|talk to you) back when (?:i|we) (?:got|have)(?:[, ]+(?:uh|um|more|some|a little))*[, ]+time\b",seller)
    return bool(present and (later or seller_callback))


def outside_sale(rows,property_street=None,allow_implicit_subject=False):
    """Bind external sale testimony to the current property and a confirmed speaker."""
    all_words=" ".join(t for _,t in rows).lower().replace("’","'")
    exclusions=r"\b(?:another|other|different|second|previous|former|first|rental|next) (?:one|place|property|properties|house|home|address)|\b(?:calling|asking) about (?:the one|the place)|\b(?:my|our|the) (?:friend|relative|mother|father|son|daughter|neighbor|client|brother|sister|cousin|parents?)['’]s? (?:property|house|home)|\b(?:referral|hypothetically|hypothetical|suppos(?:e|ing)|for example|last year|years? ago|used to (?:own|live))\b"
    if re.search(exclusions,all_words) or re.search(r"\b(?:if|might|would|could|didn't|did not|haven't|have not|never|not yet)\b.{0,28}\b(?:sold|sell|moved out)\b",all_words):
        return False
    explicit=mentioned_subjects(all_words,property_street)
    if explicit is False:return False
    for i,(role,direct) in enumerate(rows):
        if role!="seller":continue
        text=direct.replace("’","'").lower()
        if not re.search(r"\b(?:we|i) (?:already |just |have already )?sold (?:the |my |our )?(?:house|home|property|it)\b",text):
            continue
        previous=" ".join(t.lower() for r,t in rows[max(0,i-3):i] if r=="rep")
        followup=re.search(r"\b(?:you(?: guys)? (?:were|are|had been)|(?:were|are) you(?: guys)?) (?:already )?under contract with (?:an? )?(?:another|different|other) (?:company|buyer|investor)\b",previous)
        if not explicit and not (allow_implicit_subject and followup):
            continue
        if not (re.search(r"\b(?:to|with) (?:an? )?(?:other|different|another) (?:company|buyer|investor)\b",text)
                or (followup and re.search(r"\b(?:already )?moved out\b",text))):
            continue
        rest=" ".join(t for _,t in rows[i:])
        if not re.search(r"\b(?:fell through|back on (?:the )?market|cancelled|canceled|did not sell|didn't sell|hasn't sold|not sure|maybe|might sell)\b",rest,re.I):
            return True
    return False
