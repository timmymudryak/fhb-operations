"""Render coverage and links from private, dated transaction evidence."""
from collections import Counter, defaultdict
from urllib.parse import quote
from uuid import UUID


def sections(native, pages, drive, controls, boards, pt, links=None, funded_links=None):
    files = {row["id"]: row for row in native["rows"]}
    folders = {row["id"]: row for row in drive["deals"]}
    subjects = controls["subjects"]
    cash = controls["cashStatus"]
    if len(files) != len(native["rows"]) or len(folders) != len(drive["deals"]) or set(files) != set(subjects) or set(files) != set(folders):
        raise ValueError("File census and the company folder census have different deal IDs")
    populations = {"Under Contract": [], "Stuck": [], "Memorandum": [], "Closed": []}
    for key, row in files.items():
        group = row["stage"] if row["board"] == "Canceled & Stuck" else row["board"]
        populations[group].append(key)
        if row["board"] != folders[key]["board"] or row["stage"] != folders[key]["stage"]:
            raise ValueError("Stage differs across the saved document inventories")
    board_sizes = {b["name"]: b["total"] for b in boards}
    parked = next(b for b in boards if b["name"] == "Canceled & Stuck")
    board_sizes.update({stage["name"]: stage["count"] for stage in parked["stages"]})
    if any(len(keys) != board_sizes[k] for k, keys in populations.items()) or set(cash) != set(populations["Closed"]):
        raise ValueError("Document census differs from the transaction boards or closed controls")

    pdfs = {k: [f for f in row["files"] if f["mime"] == "application/pdf"] for k, row in files.items()}
    pairs = {(k, f["id"]) for k, fs in pdfs.items() for f in fs}
    if len(pages["results"]) != len(pairs) or {(r["deal"], r["id"]) for r in pages["results"]} != pairs:
        raise ValueError("PDF content check did not cover every native PDF file")
    readable = [r for r in pages["results"] if not r.get("error")]
    drive_docs = defaultdict(list)
    for document in drive["documents"]:
        if document["deal"] not in files:
            raise ValueError("Unexpected property in the Drive document census")
        drive_docs[document["deal"]].append(document)
    deal_root = next(r["id"] for r in drive["roots"] if r["name"] == "THE NUCLEUS")
    primary = {k: [f["id"] for f in row["folders"] if f["root"] == deal_root] for k, row in folders.items()}
    if any(len(v) > 1 for v in primary.values()):
        raise ValueError("An address matched multiple property folders in the company root")

    folder_urls = dict(controls["folderUrls"])
    evidence_by_property = {}
    address_only = sum(bool(v) for v in primary.values())
    if links:
        if set(r["id"] for r in links["fields"]["rows"]) != set(files):
            raise ValueError("The direct Leo links belong to a different deal population")
        proof = links["mail"]
        for row in links["extra"]:
            deal = row["deal"]
            if primary.get(deal) or row["root"] != deal_root or deal not in files:
                raise ValueError("Conflicting property folder identity")
            method = row["method"]
            if method == "deal_id_prefix":
                if row["title"].casefold() != "deal " + deal[:8].casefold():
                    raise ValueError("Folder name and Leo reference differ")
            elif method == "documented_contact_address":
                if deal != proof["notes"]["id"] or not all(proof[k] for k in ("confirmedContactAddressInEmail", "subjectLabelSeen", "subjectSeen")):
                    raise ValueError("Unconfirmed property versus contact address")
            else:
                raise ValueError("Unrecognized basis for the company Drive folder")
            primary[deal] = [row["id"]]
            folder_urls[row["id"]] = row["url"]
            evidence_by_property[deal] = method
        if any(links["descendantCounts"]):
            raise ValueError("Additional linked folder contents require reconciliation")
        for doc in links["documents"]:
            if doc["deal"] not in evidence_by_property:
                raise ValueError("Document came from a different property folder")
            drive_docs[doc["deal"]].append(doc)
        for row in links["fields"]["rows"]:
            if row["folderIds"] and not set(row["folderIds"]).intersection(primary[row["id"]]):
                raise ValueError("A current Leo folder reference is unresolved")
    complete_docs = [doc for entries in drive_docs.values() for doc in entries]

    coverage = ["## Transaction documents and signatures", "",
                f"The Leo-native Files read finished {pt(native['ended'])}. The company Drive folder read finished {pt(drive['ended'])}. "
                "The properties are the active under-contract, stuck, memorandum and funded cohorts. Canceled files outside those cohorts are excluded.", "",
                "| Cohort | Properties | With a Leo PDF | With company Drive folder | With a Drive document | With a PDF in either source |",
                "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for group, keys in populations.items():
        values = [len(keys), sum(bool(pdfs[k]) for k in keys), sum(bool(primary[k]) for k in keys),
                  sum(bool(drive_docs.get(k)) for k in keys), sum(bool(pdfs[k] or drive_docs.get(k)) for k in keys)]
        coverage.append("| " + " | ".join(map(str, [group, *values])) + " |")

    now = {(k, f["id"]) for k, row in files.items() for f in row["files"]}
    prior = {tuple(item) for item in controls["historicalRows"]}
    n = Counter((k, f["name"], f["bytes"]) for k, fs in pdfs.items() for f in fs)
    g = Counter((d["deal"], d["title"], d["bytes"]) for d in complete_docs)
    overlap = sum((n & g).values())
    completed = [r for r in readable if set(r["markers"].get("completion_certificate", [])) & set(r["markers"].get("completed_status", []))]
    missing = sum(not (pdfs[k] or drive_docs.get(k)) for k in populations["Closed"])
    total_pages = sum(r["pages"] for r in readable)
    searchable = sum(r["textPages"] for r in readable)
    coverage += ["", f"Leo listed {len(now)} attachments, including {len(pairs)} PDFs. The saved deal-detail inventory from "
                 f"{pt(controls['historicalDetailRead'])} has {len(prior)} attachment IDs on the same properties. "
                 f"{len(prior & now)} were present at both reads, {len(now - prior)} appeared only in the newer read, and {len(prior - now)} appeared only in the older one.", "",
                 f"Drive contained {len(complete_docs)} documents under the matched property folders, including their subfolders. "
                 f"{overlap} matched a Leo PDF on property, exact filename and byte length, accounting for repeated copies. This comparison checks metadata. "
                 f"The native Leo read yielded {len(set(r['sha256'] for r in readable))} distinct PDF contents by checksum.", "",
                 f"Opened {len(readable)} of {len(pairs)} native PDFs ({total_pages:,} pages). {searchable:,} pages contained at least 40 extractable characters. "
                 f"{sum(r['textPages'] == 0 for r in readable)} PDFs had no page above that threshold. A scan can still contain visible signatures.", "",
                 f"{len(completed)} PDFs across {len(set(r['deal'] for r in completed))} property files contained both “Certificate of Completion” and “Status: Completed” on the same page. "
                 "These are document-text observations. Counterparties, amendment versions, signature blocks and delivery require review of the individual envelope and pages.", "",
                 f"All {len(cash)} funded properties have cash controls. {missing} of those properties had no PDF returned by either the native Leo Files section "
                 "or the matched company Drive folders. A closing can still be documented in escrow, email, legacy storage or a different folder.", "",
                 "The Drive comparison uses the full normalized street address in the company’s THE NUCLEUS folder. "
                 "The separate FAST HOME BUYER PHOTO NUCLEUS and other accessible folders were excluded from document counts. "
                 "[[Business inventory#Property evidence index|Open the property index]]", ""]
    if links:
        field_rows = links["fields"]["rows"]
        direct = sum(bool(r["folderIds"]) for r in field_rows)
        other = sum(r["hasLinkField"] and not r["folderIds"] for r in field_rows)
        empty = sum(not r["hasLinkField"] for r in field_rows)
        aliases = Counter(evidence_by_property.values())
        coverage[-2] = (f"{address_only} property folders matched the street address in THE NUCLEUS. "
                        f"{aliases['deal_id_prefix']} more matched Leo’s direct link and the deal ID in the folder name. "
                        f"{aliases['documented_contact_address']} used a seller’s contact address confirmed in correspondence. "
                        f"Leo’s file-link field held a company Drive link on {direct} files, another kind of link on {other}, and was empty on {empty}. "
                        "The separately named photo library is outside these document counts. [[Business inventory#Property evidence index|Open the property index]]")
        alias = next((d for d, method in evidence_by_property.items() if method == "documented_contact_address"), None)
        if alias:
            subject = subjects[alias]
            proof = links["mail"]
            coverage += [f"**{subject['street']}, {subject['city']}.** The existing Leo note and the original email distinguish the seller’s mailing address "
                         "on the Drive folder from the subject property. The emailed purchase agreement identifies the subject in its property clause. "
                         f"The native Leo and company Drive document counts on this file are {len(pdfs[alias])} and {len(drive_docs.get(alias, []))}. "
                         f"[Original email and purchase agreement](https://mail.google.com/mail/u/0/#all/{proof['messageId']})", ""]
    index = ["## Property evidence index", "",
             "Open the property in Leo or its matched company folder. Counts are the saved PDF entries per source. A zero means the stated search returned none. "
             "The cash column indicates inclusion in the matched closing controls.", "",
             "| Cohort | Property in Leo | Leo PDFs | Company Drive | Drive PDFs | Cash control |",
             "| --- | --- | ---: | --- | ---: | --- |"]
    if funded_links is not None:
        if set(funded_links) != set(populations["Closed"]):
            raise ValueError("Missing funded property evidence in the index")
        index[-2] += " First verified funded source |"
        index[-1] += " --- |"
    for group, keys in populations.items():
        for k in sorted(keys, key=lambda d: (subjects[d]["state"], subjects[d]["city"], subjects[d]["street"])):
            subject = subjects[k]
            address = ", ".join(subject[field] for field in ("street", "city", "state") if subject[field])
            label = address.replace("|", " ").replace("[", "(").replace("]", ")")
            leo = f"[{label}](https://leo.sm3marketing.com/leads/{UUID(k)})"
            drive_link = "No folder matched"
            if primary[k]:
                target = folder_urls[primary[k][0]]
                if target.split("?")[0] != "https://drive.google.com/drive/folders/" + quote(primary[k][0], safe=""):
                    raise ValueError("Unexpected company Drive folder URL")
                evidence = evidence_by_property.get(k)
                title = {"deal_id_prefix": "Open deal ID folder", "documented_contact_address": "Open contact-address folder"}.get(evidence, "Open folder")
                drive_link = f"[{title}]({target})"
            index.append(f"| {group} | {leo} | {len(pdfs[k])} | {drive_link} | {len(drive_docs.get(k, []))} | {'Matched' if k in cash else 'Outside funded cohort'} |")
            if funded_links is not None:
                index[-1] += " " + funded_links.get(k, "Outside funded cohort") + " |"
    return coverage, index + [""]
