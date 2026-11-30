"""Recover the evidence behind the funded-file inventory without contacting live systems."""
from collections import Counter, defaultdict
import hashlib
import json
import re
from zipfile import ZipFile


def verify_packet(path, receipt):
    if path.name != receipt["name"] or hashlib.sha256(path.read_bytes()).hexdigest() != receipt["sha256"]:
        raise ValueError("Private supporting document package differs from its receipt")
    with ZipFile(path) as z:
        entries = json.loads(z.read("manifest.json"))["entries"]
        if len(entries) != receipt["files"] or len(z.namelist()) != len(entries) + 1 or set(z.namelist()) != set(entries) | {"manifest.json"}:
            raise ValueError("Private supporting document package has an incomplete manifest")
        for name, entry in entries.items():
            if not re.fullmatch(r"(?:pdf/[a-f0-9]{64}\.pdf|signing/[A-Za-z0-9_-]+\.json)", name):
                raise ValueError("Unexpected supporting document name")
            if hashlib.sha256(z.read(name)).hexdigest() != entry["sha256"]:
                raise ValueError("Supporting document differs from its original checksum")
    return entries


def review(read, directory, pt):
    controls = read("-document-controls")
    funded = set(controls["cashStatus"])
    content = read("-document-layout")["results"]
    native = {(r["deal"], r["id"]): r["sha256"] for r in content}
    drive = read("-drive-bytes")
    left = Counter((r["deal"], r["sha256"]) for r in content)
    right = Counter((r["deal"], r["sha256"]) for r in drive["rows"])
    if left != right:
        raise ValueError("One or more Leo and company Drive PDF contents differ")
    observed = read("-native-addresses")["rows"]
    if {(r["deal"], r["id"]): r["sha256"] for r in observed} != native:
        raise ValueError("Native address evidence belongs to different PDF contents")
    native_matched = {r["deal"] for r in observed if r["streetCityPages"]}
    for visual in read("-visual-checks")["documents"]:
        deal = visual["deal"]
        if native.get((deal, visual["id"])) != visual["sha256"] or controls["subjects"][deal]["street"] != visual["street"]:
            raise ValueError("Visual page evidence belongs to another property or document")
        native_matched.add(deal)

    mail = read("-mail")
    missing_native = funded - {k for k, _ in native}
    if {row["id"] for row in mail["initial"]} != missing_native:
        raise ValueError("The mail review used a different closed-file population")
    hits = defaultdict(list)
    for doc in mail["items"]:
        for match in doc.get("matches", []):
            if match["streetSeen"] and match["citySeen"]:
                hits[match["id"]].append(doc)
    picks = read("-mail-examples")
    if set(hits) != set(picks):
        raise ValueError("Email attachment examples differ from the address-matched properties")
    for k, choice in picks.items():
        if not any(doc["message"] == choice["message"] and doc["filename"] == choice["filename"] for doc in hits[k]):
            raise ValueError("The linked email differs from its checked attachment")

    archive = read("-archive-docs")
    archived = defaultdict(list)
    archive_pages = {}
    for doc in archive["documents"]:
        for k, pages in doc["matches"].items():
            if pages:
                archived[k].append(doc["sha256"])
                archive_pages[k, doc["sha256"]] = min(pages)
    slack = {r["deal"]: r for r in read("-supplemental-sources")["slack"] if any(p["city"] and p["street"] for p in r["pages"])}
    legacy = defaultdict(list)
    for doc in read("-legacy-signing")["matches"]:
        legacy[doc["deal"]].append(doc)
    receipt = read("-property-evidence")
    entries = verify_packet(directory / receipt["name"], receipt)
    for k, hashes in archived.items():
        if not all(k in entries.get(f"pdf/{h}.pdf", {}).get("deals", []) for h in hashes):
            raise ValueError("A reviewed saved PDF has no matching recovery entry")
    for k, doc in slack.items():
        if k not in entries.get(f"pdf/{doc['sha256']}.pdf", {}).get("deals", []):
            raise ValueError("The workspace PDF is missing from recovery")
    for k, docs in legacy.items():
        if any(k not in entries.get("signing/" + d["documentId"] + ".json", {}).get("deals", []) for d in docs):
            raise ValueError("A signing-source receipt is missing from recovery")

    methods = Counter()
    property_links = {}
    for deal in funded:
        if deal in native_matched:
            label, link = "Leo and company Drive", "Property confirmed in the folder PDF"
        elif deal in picks:
            label, link = "Email attachment", f"[Address-bearing PDF in email]({picks[deal]['url']})"
        elif deal in archived:
            fingerprint = archived[deal][0]
            label = "Saved original PDF"
            link = f"Private packet PDF starting `{fingerprint[:12]}`, page {archive_pages[deal, fingerprint]}"
        elif deal in slack:
            label, link = "Slack attachment", f"[Open purchase agreement]({slack[deal]['url']})"
        elif deal in legacy:
            document_id = legacy[deal][0]["documentId"]
            label, link = "Retained signing record", f"Private packet signing receipt `{document_id}`"
        else:
            label, link = "Untraced", "Further source evidence needed"
        property_links[deal] = link
        methods[label] += 1

    researched = len(mail["initial"])
    search_hits = sum(bool(row["messages"]) for row in mail["initial"])
    errors = sum(bool(doc.get("error")) for doc in mail["items"])
    page_rechecks = len(read("-visual-checks")["documents"])
    full = sum(methods.values()) - methods["Untraced"]
    lines = ["## Where the funded-file evidence actually lives", "",
             f"All {len(funded)} Leo funded files match the cash controls. A property-specific document was traced for {full} of them. "
             "The table lists the first verified source for each property. One file can also appear in other sources.", "",
             "| First verified document source | Funded properties |", "| --- | ---: |"]
    for label in ("Leo and company Drive", "Email attachment", "Saved original PDF", "Slack attachment", "Retained signing record", "Untraced"):
        if methods[label]:
            lines.append(f"| {label} | {methods[label]} |")
    lines += ["", f"Across the full transaction and funded inventory, all {len(content)} Leo PDF entries matched the original Drive file bytes on the same property, "
              f"including duplicate copies. The Drive content read finished {pt(drive['ended'])}. "
              f"{page_rechecks} funded statements required visual inspection of the address printed on the scanned first page.", "",
              f"The mailbox search covered {researched} funded files without a native Leo PDF. It returned messages for {search_hits} files. "
              f"The review examined {len(mail['items'])} property-linked attachment examples after excluding generic wiring and identity material and grouping repeated filenames and sizes within each property. "
              f"{len(hits)} properties had their street and city in the attachment text. {errors} examples remained unreadable after retries. "
              "Many attachment previews were partial. A matching address establishes that a source discusses the property. Its signing status and final terms require their own evidence.", "",
              f"The private recovery packet includes {receipt['pdfs']} original PDFs used from the saved archives and Slack, and {receipt['signingReceipts']} limited receipts for historic signing records. "
              f"The encrypted report recovery copy contains `{receipt['name']}`. After extraction, the `pdf` folder uses file fingerprints and the `signing` folder uses the original provider document IDs. "
              "The property index includes the matching filename prefix or document ID for properties that rely on these records.", ""]
    return lines, property_links
