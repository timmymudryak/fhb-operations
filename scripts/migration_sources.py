"""Trace archived Carrot property IDs and historical campaign labels to the present Leo portfolio."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from zipfile import ZipFile, ZIP_DEFLATED

from intake_exports import by_id, csv_rows, digest, phone, read_originals
from intake_review import report_row

MEMBERS = ("source.json", "latest-source.json")
FIELDS = {"pipeline":"Sub-Pipeline", "touches":"Touches", "lostDate":"Lost Date", "entry":"Created Type",
          "sellerId":"Seller Id", "assignee":"Action Assignee"}


def read_sources(directory, receipt):
    name=receipt["name"]
    if Path(name).name!=name or not name.endswith("-migration-evidence.zip"):
        raise ValueError("Unexpected legacy intake package name")
    path=directory/name
    if digest(path.read_bytes())!=receipt["sha256"]:
        raise ValueError("Legacy intake package differs from its receipt")
    with ZipFile(path) as z:
        if sorted(z.namelist())!=sorted(MEMBERS):
            raise ValueError("Legacy intake source set differs")
        data={k:z.read(k) for k in MEMBERS}
    if {k:digest(v) for k,v in data.items()}!=receipt["digests"]:
        raise ValueError("Legacy intake source fingerprint differs")
    return [by_id(json.loads(data[k]), "Id") for k in MEMBERS]


def package(directory, base):
    data={k:(directory/k).read_bytes() for k in MEMBERS}
    path=base.with_name(base.stem+"-migration-evidence.zip")
    with ZipFile(path, "x", ZIP_DEFLATED) as z:
        for k,v in data.items():
            z.writestr(k,v)
    receipt={"schema":1,"name":path.name,"read":datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "sha256":digest(path.read_bytes()),"digests":{k:digest(v) for k,v in data.items()}}
    snapshots=read_sources(path.parent,receipt)
    with path.with_suffix(".json").open("x") as f:
        json.dump(receipt,f,indent=2)
    print(*(len(s) for s in snapshots),"original property records recovered from the two source snapshots.")


def plain(value):
    return str(value).strip() if value is not None else ""


def location(*values):
    # Conservative equality preserves unit, directional and street suffix differences.
    pieces=tuple(" ".join(re.findall(r"[a-z0-9]+",plain(s).casefold())) for s in values)
    return pieces if all(pieces) else None


def trace(read, directory):
    earlier,source=read_sources(directory,read("-migration-evidence"))
    export=read_originals(directory,read("-intake-evidence"))
    leo=by_id(csv_rows(export["leo"]), "Lead ID")
    profiles=by_id(read("-portfolio-leads")["profiles"],"id")
    if set(leo)!={k for k,r in profiles.items() if not r["archived"]}:
        raise ValueError("Current on-board population differs across Leo sources")
    notes=read("-migration-notes")
    entries=by_id(notes["rows"],"id")
    direct=defaultdict(set)
    native_fields=Counter()
    for n in entries.values():
        if not n["hasMarker"]:
            continue
        prior=n["legacy"]
        old=source[prior["originalId"]]
        if n["deal"] not in profiles:
            raise ValueError("A migration note refers to a missing Leo profile")
        for field,column in FIELDS.items():
            if plain(old[column])!=plain(prior.get(field)):
                native_fields[field]+=1
        direct[old["Id"]].add(n["deal"])
    assigned={k for ids in direct.values() for k in ids}
    phones,emails=defaultdict(set),defaultdict(set)
    for key,r in leo.items():
        if phone(r["Phone"]):phones[phone(r["Phone"])].add(key)
        email=plain(r["Email"]).casefold()
        if email: emails[email].add(key)
    decisions={}
    for key,r in source.items():
        if key in direct:
            ids=direct[key]
            decisions[key]=("Original ID in Leo note",next(iter(ids))) if len(ids)==1 else ("Original ID on multiple Leo properties",None)
            continue
        ph=phones.get(phone(plain(r["Seller Phone"])),set())
        em=emails.get(plain(r["Seller Email"]).casefold(),set())
        if ph and em and not ph&em:
            decisions[key]=("Conflicting phone and email",None)
            continue
        candidates=ph&em if ph and em else ph|em
        loc=location(r["Street Address"],r["City"],r["State"])
        matches={k for k in candidates if loc and loc==location(leo[k]["Street"],leo[k]["City"],leo[k]["State"])}
        if len(matches)==1:
            match=next(iter(matches))
            decisions[key]=("Shares Leo property with an original-ID match",None) if match in assigned else ("Contact and full property match",match)
        elif not candidates:
            decisions[key]=("No matching primary phone or email",None)
        elif not matches:
            decisions[key]=("Contact candidate without a full property match",None)
        else:
            decisions[key]=("Multiple matching properties",None)
    repeated=Counter(k for method,k in decisions.values() if k and method=="Contact and full property match")
    for key,(method,k) in list(decisions.items()):
        if method=="Contact and full property match" and repeated[k]>1:
            decisions[key]=("Multiple original rows share the same fallback property",None)
    return earlier,source,profiles,notes,direct,decisions,native_fields


def sections(read,directory,pt):
    earlier,source,profiles,notes,direct,decisions,conflicts=trace(read,directory)
    if not earlier.keys()<=source.keys():
        raise ValueError("The historical source lineage has removals that require explicit review")
    changed=sum(earlier[k]!=source[k] for k in earlier)
    counts=Counter(method for method,_ in decisions.values())
    incoming=Counter(k for _,k in decisions.values() if k)
    campaigns=Counter(r["Campaign"] or "Blank" for r in source.values())
    entries=Counter(r["Created Type"] or "Blank" for r in source.values())
    shared=sum(v>1 for v in incoming.values())
    out=["## Original intake and the Leo migration","",
         f"The first Carrot/InvestorFuse opportunities export contains {len(earlier):,} records. The later 67-column values extraction retains those IDs, adds {len(source)-len(earlier)} and changes {changed} earlier rows. The encrypted snapshot preserves both sets of original field values. The original second workbook file was unavailable.","",
         f"The Leo note register had {len(notes['rows']):,} notes in each of two full reads, ending {pt(notes['ended'])}. {notes['changedBetweenFullReads']} changed between passes. {sum(r['hasMarker'] for r in notes['rows']):,} notes retain the prior CRM field block. For each matched ID we checked prior seller ID, sub-pipeline, creation method, touch count, assigned person and lost date. Disagreements across those fields: {sum(conflicts.values())}.","",
         "| Original property row to current Leo file | Rows |","| --- | ---: |"]
    out.extend(report_row(method,count) for method,count in counts.most_common())
    out+=["",f"The {sum(incoming.values()):,} linked original rows refer to {len(incoming):,} distinct Leo profiles. Profiles linked to multiple original rows: {shared}. For rows without an original ID in a Leo note, the secondary match requires an exact normalized street, city and state plus a primary phone or email match. Conflicting identities and repeated properties remain separate.","",
          "| Original campaign label | Original rows | Linked to Leo | Linked with Google Ads as current native channel |",
          "| --- | ---: | ---: | ---: |"]
    for name,count in campaigns.most_common():
        rows=[k for k,r in source.items() if (r["Campaign"] or "Blank")==name]
        links=[decisions[k][1] for k in rows if decisions[k][1]]
        out.append(report_row(name,count,len(links),sum(profiles[k]["marketing"]["channel"]=="Google Ads" for k in links)))
    out+=["","Original creation methods: "+", ".join(f"{n:,} {k}" for k,n in entries.most_common())+". Historical campaign names describe the original intake label. One original row, a current marketing channel and a paid-ad conversion have different meanings.","",
          "| Current Leo board | Linked historical rows | Original lost date | Original campaign present |",
          "| --- | ---: | ---: | ---: |"]
    for board in sorted({r["board"] for r in profiles.values()}):
        keys=[original for original,(_,k) in decisions.items() if k and not profiles[k]["archived"] and profiles[k]["board"]==board]
        out.append(report_row(board,len(keys),sum(bool(source[k]["Lost Date"]) for k in keys),sum(bool(source[k]["Campaign"]) for k in keys)))
    out+=["","A prior lost date can survive a later contact, offer or reopening. Current activity must establish how each active file reached its present stage. The retained source and the present Leo record keep their own dates.",""]
    history=read("-reopened-history")
    former=by_id(history["closed"],"id")
    if not all(x["fresh_full_api_read_successful"] and x["current_inventory_reconciled"] for x in former.values()):
        raise ValueError("The dated dead-board review was incomplete")
    current={k for k in former if k in profiles and not profiles[k]["archived"]}
    changed=[k for k in current if (profiles[k]["board"]+" / "+profiles[k]["stage"]).casefold()!=former[k]["current_verified_target"].casefold()]
    out+=["## Why historical losses still appear on active files","",
          f"The reconciled {pt(history['historicalRead'])} Dead-board review covered {len(former):,} distinct Leo files. Of these, {len(current):,} appear on current boards and {len(current)-len(changed):,} retain the exact board and stage recorded at the end of that review, ignoring capitalization. Subsequent stage changes in this population: {len(changed)}.",""]
    for key in sorted(changed,key=lambda k:former[k]["property"] or ""):
        r=profiles[key]
        out.append(f"- {former[key]['property'] or 'Address unavailable'} moved from {former[key]['current_verified_target']} to {r['board']} / {r['stage']}.")
    lost={k for old,(_,k) in decisions.items() if k and not profiles[k]["archived"] and profiles[k]["board"]=="Active Leads" and source[old]["Lost Date"]}
    observed=by_id(history["rows"],"id")
    if lost!=set(observed):
        raise ValueError("Historical loss follow-through omits active property records")
    out+=["",f"Every one of the {len(lost)} Active Leads with a linked original lost date had a later documented reason for its position. The individual calls, texts including logged entries, notes and task lists were searched again on {pt(history['read'])}.","",
          "| Property | Current stage | Why the property moved | Current Leo calls / texts / tasks |",
          "| --- | --- | --- | --- |"]
    for k,r in sorted(observed.items(),key=lambda item:item[1]["street"]):
        if r["stage"]!=profiles[k]["stage"]:raise ValueError("A reopened property stage changed between reads")
        out.append(report_row(r["street"],r["stage"],r["explanation"],f"{len(r['calls'])} / {len(r['messages'])} / {len(r['tasks'])}"))
    return out+[""]


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("directory",type=Path)
    ap.add_argument("base",type=Path)
    a=ap.parse_args()
    os.umask(0o077)
    package(a.directory,a.base)
