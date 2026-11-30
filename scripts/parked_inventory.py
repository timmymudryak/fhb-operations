"""Read the parked Leo files and verify the source references of their dated reviews."""
import argparse
import hashlib
import json
import os
from pathlib import Path

from portfolio_census import paced_reader, reader, stamp
from paths import atomic


def pages(fetch, name, key, params, lead_id=None):
    rows, cursors, ids = [], set(), set()
    query = dict(params)
    while True:
        page = fetch(name, query)
        for row in page[key]:
            row_id = row["id"]
            if row_id in ids or (lead_id and (row.get("lead_id") or row.get("leadId")) != lead_id):
                raise ValueError("Overlapping records or incorrect deal in " + name)
            ids.add(row_id)
            rows.append(row)
        cursor = page.get("next_cursor")
        if not cursor:
            return rows
        if cursor in cursors:
            raise ValueError("Repeated page in " + name)
        cursors.add(cursor)
        query["cursor"] = cursor


def run(fetch, review, output):
    start = stamp()
    dated = json.loads(review.read_text())
    reference = {c["lead_id"]: c for c in dated["cases"] if c["stage"] in ("Stuck", "Memorandum")}
    native = fetch("leo_reports_active_deals", {})["deals"]
    parked = {x["lead_id"]: x for x in native if x["stuck"]}
    opened = pages(fetch, "leo_tasks_list", "tasks", {"status": "open", "limit": 200})
    rows = []
    for key, current in parked.items():
        old = reference.get(key) or {}
        notes = pages(fetch, "leo_notes_list", "notes", {"lead_id": key, "limit": 200}, key)
        messages = pages(fetch, "leo_messages_list", "messages", {"lead_id": key, "since": dated["rechecked_at"],
                         "include_logged":"true","limit":200}, key)
        calls = pages(fetch, "leo_calls_list", "calls", {"lead_id":key, "since":dated["rechecked_at"],"limit":50}, key)
        files = fetch("leo_lead_files_list", {"id":key})["files"]
        if len(files) >= 500:
            raise ValueError("Leo file limit reached on a parked file")
        receipts = []
        for n in notes:
            body = n.get("body") or ""
            receipts.append({"id":n["id"], "created":n.get("createdAt"), "edited":n.get("editedAt"),
                             "kind":n.get("kind"), "sha256":hashlib.sha256(body.encode()).hexdigest()})
        referenced = {r["id"] for r in old.get("evidence", []) if r["type"] == "note"}
        rows.append({"id":key, "address":current["address"], "stage":current["stage"],
                     "dispositions":(current.get("dispo_rep") or {}).get("name"), "tc":(current.get("tc") or {}).get("name"),
                     "openTasks":[t["id"] for t in opened if t.get("lead_id")==key],
                     "notes":receipts,"priorReferencedNotes":sorted(referenced),
                     "unreturnedPriorNotes":sorted(referenced-{n["id"] for n in receipts}),
                     "messagesSince":[{"id":x["id"],"created":x.get("createdAt"),"direction":x.get("direction")} for x in messages],
                     "callsSince":[{"id":x["id"],"started":x.get("startedAt"),"direction":x.get("direction")} for x in calls],
                     "files":[{"id":f["id"],"name":f["name"],"created":f.get("created_at")} for f in files]})
    end_parked = {x["lead_id"]:x["stage"] for x in fetch("leo_reports_active_deals", {})["deals"] if x["stuck"]}
    if end_parked != {r["id"]:r["stage"] for r in rows}:
        raise ValueError("The parked board changed during the review. Re-read it.")
    final = {"schema":1, "started":start, "ended":stamp(), "reviewedThrough":dated["rechecked_at"],
             "originalReview":review.name, "originalSha256":hashlib.sha256(review.read_bytes()).hexdigest(),
             "leftSinceReview":sorted(reference.keys()-parked.keys()), "rows":sorted(rows,key=lambda r:r["id"])}
    if output.exists():
        raise FileExistsError(output)
    atomic(output,json.dumps(final,ensure_ascii=False,separators=(",",":"))+"\n")
    print(f"Read {len(rows)} parked deals, {sum(len(r['notes']) for r in rows)} note records and every linked file listing.")


def sections(read, base, pt):
    from collections import Counter
    from inventory_funded import verify_packet
    current=read("-parked")
    older=base.parent.parent/"signed-deal-reviews"/current["originalReview"]
    if older.parent != base.parent.parent/"signed-deal-reviews" or hashlib.sha256(older.read_bytes()).hexdigest()!=current["originalSha256"]:
        raise ValueError("The historic case review differs from the source of the parked inventory")
    history={c["lead_id"]:c for c in json.loads(older.read_text())["cases"]}
    updates=read("-parked-sources")
    evidence=read("-parked-evidence")
    entries=verify_packet(base.with_name(evidence["name"]),evidence)
    sources={r["deal"]:r for r in updates["records"]}
    files={r["id"]:r for r in read("-documents")["rows"]}
    parked=current["rows"]
    if len(sources)!=len(updates["records"]) or len({r["id"] for r in parked})!=len(parked):
        raise ValueError("Duplicate parked property or record")
    if not sources.keys()<={r["id"] for r in parked}:
        raise ValueError("Evidence belongs to another parked cohort")
    for r in sources.values():
        if r.get("attachmentSha256"):
            original=entries["pdf/"+r["attachmentSha256"]+".pdf"]
            if original["message"]!=r["reference"] or original["deal"]!=r["deal"]:
                raise ValueError("Parked property attachment and source message differ")
    def changed(row):
        from datetime import datetime
        def parse(x):return datetime.fromisoformat(x.replace("Z","+00:00"))
        cutoff=parse(current["reviewedThrough"])
        return any(parse(note["edited"] or note["created"])>=cutoff for note in row["notes"])
    counts=Counter(r["stage"] for r in parked)
    roles=Counter((r["tc"],r["dispositions"]) for r in parked)
    combined=" ".join(f"{n} list {tc or 'an unfilled role'} as transaction coordinator and {dispo or 'an unfilled role'} for dispositions." for (tc,dispo),n in roles.items())
    out=["## Parked transactions and recording evidence","",
         f"Rechecked {len(parked)} individual Leo files at {pt(current['ended'])}, including {counts['Stuck']} in Stuck and {counts['Memorandum']} in Memorandum. {combined} The open queue included {sum(len(r['openTasks']) for r in parked)} tasks on these properties.","",
         f"Leo returned {sum(len(r['notes']) for r in parked)} notes and {sum(len(r['files']) for r in parked)} attachments. The dated review cited {sum(len(r['priorReferencedNotes']) for r in parked)} note IDs. {sum(len(r['unreturnedPriorNotes']) for r in parked)} of those IDs were missing from the re-read. Since {pt(current['reviewedThrough'])}, {sum(changed(r) for r in parked)} files returned a newly created or edited note, {sum(len(r['messagesSince']) for r in parked)} linked messages and {sum(len(r['callsSince']) for r in parked)} linked calls. Activity outside Leo has separate coverage.","",
         "| Property | Leo stage | Most recent substantiated position in the reviewed sources |","| --- | --- | --- |"]
    for r in sorted(parked,key=lambda r:(r["stage"],r["address"].lower())):
        key=r["id"]
        known=history.get(key)
        if r["stage"]!=files[key]["stage"] or {f["id"] for f in r["files"]}!={f["id"] for f in files[key]["files"]}:
            raise ValueError("Property stage or files changed since the native document census")
        if r["unreturnedPriorNotes"] or changed(r) or r["messagesSince"] or r["callsSince"] or not known:
            note="New or unmatched source activity. The prior description needs a fresh reading."
        elif key in sources:
            src=sources[key]
            note=src["summary"]+" [Open source]("+src["link"]+")"
        else:
            note=known["finding"]
        out.append(f"| [{r['address']}](https://leo.sm3marketing.com/leads/{key}) | {r['stage']} | {note.replace('|',' ')} |")
    out.extend(["","The rows preserve the difference between a filing request, an internal report of submission, a recorded instrument and a later release. A signature on a purchase agreement or a folder named Memorandum does not establish county acceptance. The public registry access limits for the three checked counties were:",""])
    for r in updates["registries"]:
        addr=history[r["deal"]]["address"]
        out.append(f"- **{addr}.** {r['status']} [County records access]({r['url']})")
    return [*out,""]


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--private-work",type=Path,required=True)
    args=parser.parse_args()
    os.umask(0o077)
    args.private_work.mkdir(parents=True,exist_ok=True,mode=0o700)
    with reader(portfolio=True) as fetch:
        run(paced_reader(fetch,args.private_work),args.review,args.output)
