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

def outside_sale(rows,property_street=None):
    # A pinned CRM contact can discuss more than one property, or relay someone else's sale.
    all_words=" ".join(t for _,t in rows).lower().replace("’","'")
    exclusions=r"\b(?:another|other|different|second|previous|former|first|rental|next) (?:property|properties|house|home|address)|\b(?:my|our|the) (?:friend|relative|mother|father|son|daughter|neighbor|client|brother|sister|cousin|parents?)['’]s? (?:property|house|home)|\b(?:referral|hypothetically|hypothetical|suppos(?:e|ing)|for example|last year|years? ago|used to (?:own|live))\b"
    if re.search(exclusions,all_words) or re.search(r"\b(?:if|might|would|could|didn't|did not|haven't|have not|never|not yet)\b.{0,28}\b(?:sold|sell|moved out)\b",all_words):
        return False
    # Specific street numbers in the call must not contradict the matched subject.
    numbers=re.findall(r"\b(\d{1,6}) (?:[a-z]+ ){1,4}(?:street|st|road|rd|drive|dr|lane|ln|avenue|ave|court|ct|way)\b",all_words)
    number=re.match(r"^\s*(\d+)\b",property_street or "")
    if numbers and (not number or any(n!=number[1] for n in numbers)):
        return False
    for i,(role,direct) in enumerate(rows):
        if role!="seller":continue
        text=direct.replace("’","'").lower()
        if not re.search(r"\b(?:we|i) (?:already |just |have already )?sold (?:the |my |our )?(?:house|home|property|it)\b",text):
            continue
        previous=" ".join(t.lower() for r,t in rows[max(0,i-3):i] if r=="rep")
        followup=re.search(r"\b(?:under contract|signed) with (?:an? )?(?:another|different|other) (?:company|buyer|investor)\b",previous)
        if not (followup or (number and number[1] in numbers)):
            continue
        if not (re.search(r"\b(?:to|with) (?:an? )?(?:other|different|another) (?:company|buyer|investor)\b",text)
                or (re.search(r"\b(?:under contract|signed) with (?:an? )?(?:another|different|other) (?:company|buyer|investor)\b",previous)
                    and re.search(r"\b(?:already )?moved out\b",text))):
            continue
        rest=" ".join(t for _,t in rows[i:])
        if not re.search(r"\b(?:fell through|back on (?:the )?market|cancelled|canceled|did not sell|didn't sell|hasn't sold|not sure|maybe|might sell)\b",rest,re.I):
            return True
    return False
