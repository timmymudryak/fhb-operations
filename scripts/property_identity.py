"""Recheck unresolved historical intake identities against exact, complete property addresses and a dated Leo export."""
from collections import Counter,defaultdict
import re

from intake_exports import read_originals,csv_rows,by_id,phone
from intake_review import report_row
from migration_sources import trace,plain

# Match spelling and punctuation without dropping unit numbers, street numbers, names or directions.
SPELLINGS={"avenue":"ave","boulevard":"blvd","court":"ct","drive":"dr","lane":"ln","road":"rd","street":"st",
           "terrace":"ter","trail":"trl","circle":"cir","parkway":"pkwy","highway":"hwy","place":"pl","route":"rte",
           "north":"n","south":"s","west":"w","east":"e","northwest":"nw","northeast":"ne","southwest":"sw","southeast":"se"}


def tokens(value):
    return tuple(SPELLINGS.get(t,t) for t in re.findall(r"[a-z0-9]+",plain(value).casefold()))


def clean_tail(parts):
    parts=list(parts)
    if parts[-1:]==["usa"]:
        parts.pop()
    if parts[-2:]==["united","states"]:
        del parts[-2:]
    z=None
    if len(parts)>=2 and re.fullmatch(r"[0-9]{5}",parts[-2]) and re.fullmatch(r"[0-9]{4}",parts[-1]):
        parts.pop()
    if parts and re.fullmatch(r"[0-9]{5}",parts[-1]):
        z=parts.pop()
    return tuple(parts),z


def exact_subject(old,now):
    st,city,state=tokens(now["Street"]),tokens(now["City"]),clean_tail(tokens(now["State"]))[0]
    if not st or not st[0][0].isdigit() or not city or len(state)!=1 or len(state[0])!=2:
        return False
    full=st+city+state
    oldstreet,street_zip=clean_tail(tokens(old["Street Address"]))
    oldcity,oldstate=tokens(old["City"]),clean_tail(tokens(old["State"]))[0]
    if oldcity and oldcity!=city or oldstate and oldstate!=state:
        return False
    def postal(value):
        m=re.fullmatch(r"(\d{5})(?:-\d{4})?",plain(value))
        return m[1] if m else None
    zips={z for z in (postal(old["Zip Code"]),street_zip,postal(now["Zip"])) if z}
    if len(zips)>1:
        return False
    return oldstreet==full or (oldcity==city and oldstate==state and oldstreet==st)


def channels(pop):
    numbers,emails=defaultdict(set),defaultdict(set)
    for k,r in pop.items():
        if phone(r["Phone"]):numbers[phone(r["Phone"])].add(k)
        mail=plain(r["Email"]).casefold()
        if mail:emails[mail].add(k)
    return numbers,emails


def candidates(source, indices):
    numbers,emails=indices
    ph=numbers.get(phone(plain(source["Seller Phone"])),set())
    em=emails.get(plain(source["Seller Email"]).casefold(),set())
    return (ph&em if ph and em else ph|em),bool(ph and em and not ph&em)


def review(read,directory):
    _,source,profiles,_,_,base,_=trace(read,directory)
    current=by_id(csv_rows(read_originals(directory,read("-intake-evidence"))["leo"]),"Lead ID")
    ledger=read("-prior-identities")
    historic=by_id(ledger["contacts"],"Lead ID")
    old_map=by_id(ledger["paired"],"source_id")
    now_index,old_index=channels(current),channels(historic)
    claimed={k for _,k in base.values() if k}
    proposed={}
    for original,(method,assigned) in base.items():
        if assigned:
            continue
        raw=source[original]
        now,conflict=candidates(raw,now_index)
        if conflict:
            proposed[original]=("Conflicting present-day contact identifiers",None)
            continue
        hits={k for k in now if exact_subject(raw,current[k])}
        reason="Current contact and full normalized property"
        if not hits and original in old_map:
            old,old_conflict=candidates(raw,old_index)
            k=old_map[original]["leo_id"]
            if (not old_conflict and k in old and k in current and (not now or k in now)
                    and exact_subject(raw,historic[k]) and exact_subject(raw,current[k])):
                hits={k};reason="Prior contact and same complete property in both Leo exports"
        if len(hits)==1:
            k=next(iter(hits))
            proposed[original]=("Already linked to another original property row",None) if k in claimed else (reason,k)
        else:
            proposed[original]=(("More than one candidate has the full property" if hits else method),None)
    duplicate=Counter(k for _,k in proposed.values() if k)
    final={original:(("Multiple original rows share one candidate",None) if k and duplicate[k]>1 else (label,k))
           for original,(label,k) in proposed.items()}
    if set(final)!={k for k,(_,v) in base.items() if not v}:
        raise ValueError("The secondary review did not cover every previously unresolved original property")
    return source,profiles,base,final,old_map


def sections(read,directory):
    source,profiles,base,extra,historical=review(read,directory)
    before=sum(bool(k) for _,k in base.values())
    added={old:k for old,(_,k) in extra.items() if k}
    combined={old:k for old,(_,k) in base.items() if k}
    combined.update(added)
    collisions=[old for old,k in combined.items() if old in historical and historical[old]["leo_id"]!=k]
    out=["## Historical property identities after address verification","",
         f"The initial comparison linked {before:,} original rows. The remaining {len(extra)} were checked against the full current seller export and a separate historical Leo contact export. Original addresses sometimes place the street, city, state and ZIP in a single cell. This pass accepts an exact full property after standard street and direction abbreviations; conflicting postal codes or contact identifiers block a match.","",
         "| Result for the remaining original rows | Count |","| --- | ---: |"]
    out.extend(report_row(m,n) for m,n in Counter(m for m,_ in extra.values()).most_common())
    out+=["",f"**Combined coverage.** {len(combined):,} of {len(source):,} original opportunity rows now link to {len(set(combined.values())):,} present Leo profiles. {len(source)-len(combined)} original rows remain unresolved. {len(added)} additional rows are supported by a contact and full-property comparison. The older tag-copy crosswalk accepted some street prefixes; it disagrees on the Leo ID for {len(collisions)} of the now-linked property rows. Those historical tag records supply context only.","",
          "| Original campaign label | Linked original rows after both checks | Distinct Leo profiles |",
          "| --- | ---: | ---: |"]
    for camp,n in Counter((source[k]["Campaign"] or "Blank") for k in combined).most_common():
        out.append(report_row(camp,n,len({lid for k,lid in combined.items() if (source[k]["Campaign"] or "Blank")==camp})))
    return out+[""]

def overlap(read,directory):
    """Compare separate original opportunity IDs competing for the same present property."""
    source,profiles,base,extra,_=review(read,directory)
    current=by_id(csv_rows(read_originals(directory,read("-intake-evidence"))["leo"]),"Lead ID")
    index=channels(current)
    claimed=defaultdict(list)
    for old,(_,lead) in base.items():
        if lead:
            claimed[lead].append(old)
    rows=[]
    totals=Counter()
    for key,(method,_) in extra.items():
        if method!="Already linked to another original property row":
            continue
        original=source[key]
        nearby,conflict=candidates(original,index)
        ids=[lead for lead in nearby if exact_subject(original,current[lead]) and lead in claimed]
        if conflict or len(ids)!=1:
            raise ValueError("Could not reproduce a shared historical property candidate")
        lead=ids[0]
        others=[source[k] for k in claimed[lead]]
        def shared(field,normalize=plain):
            value=normalize(original[field])
            return bool(value) and any(value==normalize(row[field]) for row in others)
        property_both=any(exact_subject(row,current[lead]) for row in others)
        same_phone=shared("Seller Phone",lambda value:phone(plain(value)))
        same_seller=shared("Seller Id")
        same_campaign=any(plain(row["Campaign"])==plain(original["Campaign"]) for row in others)
        totals.update({"property":int(property_both),"phone":int(same_phone),"seller":int(same_seller),"campaign_differs":int(not same_campaign)})
        def detail(row):
            return f"{row['Id']} · {plain(row['Campaign']) or 'blank'} · {plain(row['Date Created']) or 'undated'}"
        address=", ".join(plain(current[lead][field]) for field in ("Street","City","State") if plain(current[lead][field]))
        rows.append((str(address),report_row(f"[{address}](https://leo.sm3marketing.com/leads/{lead})",detail(original),
            "<br>".join(detail(row) for row in others), "Matches both" if property_both else "One original differs",
            "Same seller ID" if same_seller else "Different or absent ID")))
    out=["## Competing historical campaign records","",
         f"{len(rows)} original opportunity rows point to a Leo property already linked to a different original ID. Their original seller phones match in {totals['phone']} cases and their historical seller IDs match in {totals['seller']}. Both original rows match the current full property in {totals['property']} cases. The campaign labels differ in {totals['campaign_differs']} cases. These rows stay outside single-campaign counts until the inquiry-level attribution is established.","",
         "| Current property | Additional original ID, campaign and creation date | Already linked original ID, campaign and creation date | Address comparison | Historical seller |","| --- | --- | --- | --- | --- |"]
    return out+[row for _,row in sorted(rows)]+[""]
