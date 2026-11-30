"""Render coverage and links from private, dated transaction evidence."""
from collections import Counter, defaultdict
from urllib.parse import quote
from uuid import UUID


def sections(native, pages, drive, controls, boards, pt):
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
    g = Counter((d["deal"], d["title"], d["bytes"]) for d in drive["documents"])
    overlap = sum((n & g).values())
    completed = [r for r in readable if set(r["markers"].get("completion_certificate", [])) & set(r["markers"].get("completed_status", []))]
    missing = sum(not (pdfs[k] or drive_docs.get(k)) for k in populations["Closed"])
    total_pages = sum(r["pages"] for r in readable)
    searchable = sum(r["textPages"] for r in readable)
    coverage += ["", f"Leo listed {len(now)} attachments, including {len(pairs)} PDFs. The saved deal-detail inventory from "
                 f"{pt(controls['historicalDetailRead'])} has {len(prior)} attachment IDs on the same properties. "
                 f"{len(prior & now)} were present at both reads, {len(now - prior)} appeared only in the newer read, and {len(prior - now)} appeared only in the older one.", "",
                 f"Drive contained {len(drive['documents'])} documents under the matched property folders, including their subfolders. "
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
    index = ["## Property evidence index", "",
             "Open the property in Leo or its matched company folder. Counts are the saved PDF entries per source. A zero means the stated search returned none. "
             "The cash column indicates inclusion in the matched closing controls.", "",
             "| Cohort | Property in Leo | Leo PDFs | Company Drive | Drive PDFs | Cash control |",
             "| --- | --- | ---: | --- | ---: | --- |"]
    for group, keys in populations.items():
        for k in sorted(keys, key=lambda d: (subjects[d]["state"], subjects[d]["city"], subjects[d]["street"])):
            subject = subjects[k]
            address = ", ".join(subject[field] for field in ("street", "city", "state") if subject[field])
            label = address.replace("|", " ").replace("[", "(").replace("]", ")")
            leo = f"[{label}](https://leo.sm3marketing.com/leads/{UUID(k)})"
            drive_link = "No folder matched"
            if primary[k]:
                target = controls["folderUrls"][primary[k][0]]
                if target.split("?")[0] != "https://drive.google.com/drive/folders/" + quote(primary[k][0], safe=""):
                    raise ValueError("Unexpected company Drive folder URL")
                drive_link = f"[Open folder]({target})"
            index.append(f"| {group} | {leo} | {len(pdfs[k])} | {drive_link} | {len(drive_docs.get(k, []))} | {'Matched' if k in cash else 'Outside funded cohort'} |")
    return coverage, index + [""]
