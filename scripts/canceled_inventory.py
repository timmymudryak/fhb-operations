"""Check Leo's canceled cohort against actual roles, source notes, cancellation fields and files."""
import argparse
import hashlib
import json
import os
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

from inventory_funded import verify_packet
from parked_inventory import pages
from portfolio_census import paced_reader,reader,stamp
from paths import atomic


def capture(fetch,index,work):
    started=stamp()
    stage=index["sourceStage"]
    known={r["id"]:r for r in index["cases"]}
    now=pages(fetch,"leo_leads_list","leads",{"stage_id":stage,"limit":100})
    if {r["id"] for r in now}!=set(known):
        raise ValueError("The original canceled cohort changed")
    open_rows=pages(fetch,"leo_tasks_list","tasks",{"status":"open","limit":200})
    rows=[]
    for key,subject in known.items():
        detail=fetch("leo_lead_get",{"id":key})
        if detail["lead_id"]!=key or (detail.get("stage") or {}).get("name")!=subject["stage"]:
            raise ValueError("The canceled case identity or stage changed")
        notes=pages(fetch,"leo_notes_list","notes",{"lead_id":key,"limit":100},key)
        files=fetch("leo_lead_files_list",{"id":key})
        if files["lead_id"]!=key or len(files["files"])>=500:
            raise ValueError("Incomplete canceled file listing")
        lead=detail["lead"]; owners=detail.get("owners") or {}; facts=[]; links=[]
        for f in detail.get("additional_details") or []:
            if f["key"] in ("link_to_files","google_drive_folder") and isinstance(f.get("value"),str):
                url=urlsplit(f["value"])
                if url.scheme=="https" and url.hostname=="drive.google.com" and "/folders/" in url.path:
                    links.append(url.path.split("/folders/")[-1].strip("/"))
        for n in notes:
            text=n.get("body") or ""
            facts.append({"id":n["id"],"created":n.get("createdAt"),"edited":n.get("editedAt"),
                          "sha256":hashlib.sha256(text.encode()).hexdigest()})
        atomic(work/(key+".json"),json.dumps([{"id":n["id"],"body":n.get("body") or ""} for n in notes]))
        rows.append({"id":key, "stageRead":(detail.get("stage") or {}).get("name"),
                     "stageEntered":lead.get("stage_entered_at"), "contractDate":lead.get("contract_date"),
                     "reasons":{k:v for k,v in lead.items() if k in ("cancel_reason_id","cancel_note","cancellation_reason","canceled_at","cancelled_at","cancel_reason") and v},
                     "roles":{k:(owners.get(k) or {}).get("name") for k in ("acquisitions","dispositions","transaction_coordinator","underwriter")},
                     "notes":facts,"driveFolders":links,
                     "openTasks":[t["id"] for t in open_rows if t.get("lead_id")==key],
                     "files":[{"id":f["id"],"name":f["name"],"mime":f["mime_type"],"bytes":f["size_bytes"],"created":f.get("created_at")} for f in files["files"]]})
    again=pages(fetch,"leo_leads_list","leads",{"stage_id":stage,"limit":100})
    if sorted((r["id"],r["updatedAt"]) for r in again)!=sorted((r["id"],r["updatedAt"]) for r in now):
        raise ValueError("Canceled cohort changed during the read")
    return {"schema":1,"started":started,"ended":stamp(),"stage":stage,"rows":rows}


def sections(read, directory, pt):
    index = read("-canceled-index")
    cases = {r["id"]: r for r in index["cases"]}
    capture = read("-canceled")
    details = {r["id"]: r for r in capture["rows"]}
    reasons = {r["deal"]: r for r in read("-canceled-reasons")["rows"]}
    reviews = read("-canceled-review")
    findings = {r["deal"]: r for r in reviews["rows"]}
    drive = read("-canceled-drive")
    folders = {r["deal"]: r["folder"] for r in drive["matched"]}
    if len(cases) != len(index["cases"]) or not all(set(v) == set(cases) for v in (details, reasons, findings, folders)):
        raise ValueError("The canceled population differs between its sources")
    for key, r in details.items():
        item = findings[key]
        if not any(n["id"] == item["note"] and n["sha256"] == item["noteSha256"] for n in r["notes"]):
            raise ValueError("Canceled property findings refer to a different source note")
        if folders[key] not in r["driveFolders"] or r["stageRead"] != cases[key]["stage"]:
            raise ValueError("The saved project folder or canceled stage differs from Leo")
    receipt = read("-canceled-evidence")
    originals = verify_packet(directory / receipt["name"], receipt)
    refs = defaultdict(list)
    for src in reviews["sources"]:
        if src["deal"] not in cases or src["mailbox"] not in ("tim", "transaction"):
            raise ValueError("Unexpected canceled evidence reference")
        if src.get("sha256"):
            original = originals["pdf/" + src["sha256"] + ".pdf"]
            if (original["deal"], original["message"]) != (src["deal"], src["source"]):
                raise ValueError("Canceled evidence and source property disagree")
        url = "https://mail.google.com/mail/u/?authuser=" + src["mailbox"] + "%40fasthomesell.com#all/" + src["source"]
        refs[src["deal"]].append(f"[{src['label']}]({url})")
    stage = next(s for b in read("")["leo"]["boards"] if b["name"] == "Canceled & Stuck"
                 for s in b["stages"] if s["name"].lower() in ("canceled", "cancelled"))
    if stage["count"] != len(cases):
        raise ValueError("Canceled case count differs from the stage inventory")
    count = len(cases)
    tc = Counter(row["roles"]["transaction_coordinator"] or "Unfilled" for row in details.values())
    dispo = Counter(row["roles"]["dispositions"] or "Unfilled" for row in details.values())
    def named(role):
        return ", ".join(f"{n} {k}" for k, n in role.items())
    open_count = sum(len(r["openTasks"]) for r in details.values())
    file_count = sum(len(r["files"]) for r in details.values())
    note_count = sum(len(r["notes"]) for r in details.values())
    reason_count = sum(bool(r["reasonId"]) for r in reasons.values())
    text_count = sum(bool(r["note"]) for r in reasons.values())
    drive_file_count = sum(r["mime"] != "application/vnd.google-apps.folder" for r in drive["entries"])
    out = ["## What the canceled records establish", "",
           f"At {pt(capture['ended'])}, the stage contained {count} properties and {open_count} open tasks. Leo returned {note_count} case notes and {file_count} attached files. Transaction coordination assignments were {named(tc)}. Dispositions assignments were {named(dispo)}.", "",
           f"{reason_count} properties have a structured reason ID and {text_count} have a written cancellation explanation in that field. Every row below links the case history. A stage change records the company’s disposition. Seller acknowledgment, signed releases, county filings and money each require their own evidence.", "",
           f"All {count} profiles identify a company Drive folder directly. The recursive listing returned {drive_file_count} files in those folders. The external source review recovered {len(originals)} original PDFs and {len(reviews['sources'])} mailbox references. Mail coverage includes targeted address and name searches in Tim’s mailbox and the saved transaction-mailbox source where identified.", "",
           "| Property | What the evidence establishes |", "| --- | --- |"]
    for key in sorted(cases, key=lambda k: (cases[k]["state"], cases[k]["street"])):
        c = cases[key]
        source = " · ".join(refs.get(key, []))
        out.append(f"| [{c['street']}, {c['state']}](https://leo.sm3marketing.com/leads/{key}) | {findings[key]['finding']} {source} |")
    out.extend(["", *folder_sections(read, index, folders)])
    return out


def folder_sections(read, index, canceled_folders):
    root = index["companyRoot"]
    all_folders = {r["id"]: r["name"] for r in index["folders"]}
    existing = {r["id"]: f["id"] for r in read("-drive")["deals"] for f in r["folders"] if f["root"] == root}
    existing.update({r["deal"]: r["id"] for r in read("-file-links")["extra"] if r["root"] == root})
    if existing.keys() & canceled_folders.keys():
        raise ValueError("A property appears in more than one recorded stage group")
    business = {**existing, **canceled_folders}
    if len(set(business.values())) != len(business) or not set(business.values()) <= set(all_folders):
        raise ValueError("Company property folders overlap or moved")
    rest = {name: key for key, name in all_folders.items() if key not in set(business.values())}
    other = read("-extra-folders")
    descendants = other["tree"]["tree"]
    property_names = {r["root"] for r in descendants}
    admin = sorted(rest.keys() - property_names)
    if property_names - rest.keys() or admin != ["01 Live SOPs", "02 Drafts", "03 Archive", "04 App Backup"]:
        raise ValueError("An additional company folder requires a source review")
    matches = read("-extra-folder-matches")
    checked = read("-extra-folder-review")
    if checked["archivedDeal"] != read("-signing-register")["excludedTestLead"] or not other["testArchived"]:
        raise ValueError("Archived test reference differs from the completed-envelope register")
    current = {r["folderTitle"]: r for r in matches["matches"]}
    profiles = {r["deal"]: r for r in other["known"]}
    if any(r["deal"] not in profiles for r in current.values()):
        raise ValueError("An extra folder match lacks a checked deal profile")
    out = ["## Company deal folders", "",
           f"The company root contains {len(all_folders)} folders. {len(business)} correspond to the combined active, parked, funded and canceled properties. {len(admin)} hold the SOP library, drafts, archive and app backup. The other {len(property_names)} property-named folders were compared with {matches['unique']:,} live and archived Leo list entries across {matches['pages']} pages. The folders contained {sum(r['mime'] != 'application/vnd.google-apps.folder' for r in descendants)} files in the recursive listing.", "",
           "| Other property folder | Match and scope |", "| --- | --- |"]
    for title in sorted(property_names):
        if title in current:
            deal = current[title]
            exact = profiles[deal["deal"]]["folder"] == rest[title]
            method = "The Leo profile directly links this folder." if exact else "The street matches. The profile’s folder field was blank."
            text = f"[{deal['board']} / {deal['stage']}](https://leo.sm3marketing.com/leads/{deal['deal']}). {method}"
        elif rest[title] == checked["testFolder"]:
            text = "This address appears as the subject on a test signing envelope linked to an archived Leo record at a different address."
        elif rest[title] == checked["unmatchedFolder"]:
            text = "The full Leo list returned no exact normalized street match. Its connection to a deal remains unverified."
        else:
            raise ValueError("A property-named folder needs an evidence description")
        out.append(f"| [{title}](https://drive.google.com/drive/folders/{rest[title]}) | {text} |")
    return [*out, ""]


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("index",type=Path);ap.add_argument("output",type=Path)
    ap.add_argument("--private-work",required=True,type=Path);ap.add_argument("--review-folder",required=True,type=Path)
    args=ap.parse_args()
    os.umask(0o077)
    if args.output.exists():ap.error("Use a fresh output path")
    args.review_folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    with reader(portfolio=True) as source:
        out=capture(paced_reader(source,args.private_work),json.loads(args.index.read_text()),args.review_folder)
    atomic(args.output,json.dumps(out,ensure_ascii=False,indent=2)+"\n")
    print(f"Read {len(out['rows'])} canceled profiles, their source notes, files, and task coverage.")
