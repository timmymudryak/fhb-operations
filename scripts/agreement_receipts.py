"""Verify a property, purchase agreement and completion certificate inside the same original PDF."""
from collections import Counter
from datetime import datetime, timezone
import re
from uuid import UUID

STREETS = {"ave":"avenue", "st":"street", "ln":"lane", "dr":"drive", "rd":"road", "ct":"court",
           "s":"south", "w":"west", "e":"east", "n":"north", "rte":"route"}


def street_words(line):
    return " ".join(STREETS.get(x,x) for x in re.findall(r"[a-z0-9]+",line.casefold()))


def inspect_pages(pages, subject, alias=None):
    property_street = (alias or {}).get("street") or subject["street"]
    words = street_words(property_street)
    for n, page in enumerate(pages[:3], 1):
        if words in street_words(page) and subject["city"].casefold() in page.casefold():
            property_page = n
            break
    else:
        raise ValueError("The property street and city must occur in the agreement body")
    beginning = re.sub(r"[^a-z]", "", pages[0][:900].lower())
    headings = ("realestatesaleandpurchasecontract", "purchasecontractforrealestate")
    if not any(title in beginning for title in headings):
        raise ValueError("The selected first page is not a recognized purchase contract")
    return {"propertyPage":property_page, "propertyStreet":property_street, "city":subject["city"],
            "headingPage":1, "corroboratingFile":(alias or {}).get("corroboratingFile")}


def leo_certificates(pages):
    found = {}
    for n, page in enumerate(pages,1):
        if not re.match(r"\s*LEO E-SIGN\s+Signing certificate\b", page):
            continue
        uid = str(UUID(re.search(r"Document ID:\s*([\da-f-]+)",page)[1]))
        complete = re.search(r"(?m)^Completed:\s*(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d) UTC",page)
        if not complete or "Status: Completed: everyone signed" not in page:
            raise ValueError("The Leo certificate is missing a completed signing event")
        if uid in found:
            raise ValueError("Repeated certificate identity in one PDF")
        end_ref = re.compile(r"Document "+re.escape(uid)+r" Certificate page",re.I)
        signer_numbers = sum(len(re.findall(r"(?m)^Signed: \d{4}-\d\d-\d\d [\d:]+ UTC",p))
                             for p in pages[n:] if end_ref.search(p))
        found[uid] = {"provider":"Leo", "reference":uid, "completed":complete[1]+"T"+complete[2]+"Z",
                      "certificatePage":n, "signerEvents":signer_numbers}
    return found


def historical_certificate(pages):
    certs = [(i,p) for i,p in enumerate(pages,1) if "DOCUMENT COMPLETED BY ALL PARTIES ON" in p]
    if not certs:
        raise ValueError("Historical agreement has no completion certificate")
    references=set()
    finished=set()
    signer_times=[]
    for n,page in certs:
        ref=re.search(r"REF\. NUMBER\s+([A-Z0-9-]+)", page)
        date=re.search(r"DOCUMENT COMPLETED BY ALL PARTIES ON\s+(\d{1,2} [A-Z]{3} \d{4} [\d:]+)\s+UTC",page)
        if not ref or not date or "Signed with PandaDoc" not in page:
            raise ValueError("Incomplete historical certificate")
        references.add(ref[1])
        finished.add(datetime.strptime(date[1],"%d %b %Y %H:%M:%S").replace(tzinfo=timezone.utc))
        signer_times.extend(datetime.strptime(s,"%d %b %Y %H:%M:%S").replace(tzinfo=timezone.utc)
                            for s in re.findall(r"(?m)^SIGNED\s*\n(\d{1,2} [A-Z]{3} \d{4} [\d:]+)",page))
    if len(references)!=1 or len(finished)!=1 or not signer_times or max(signer_times)!=next(iter(finished)):
        raise ValueError("Historical signer events differ from certificate completion")
    ref=next(iter(references))
    if not re.search(r"Document Ref:\s*"+re.escape(ref), "\n".join(pages[:certs[0][0]-1]), re.I):
        raise ValueError("Historical certificate does not identify the underlying agreement")
    return {"provider":"PandaDoc", "reference":ref, "completed":next(iter(finished)).isoformat().replace("+00:00","Z"),
            "signerEvents":len(signer_times), "certificatePage":certs[0][0]}


def compare_native(receipt, extracted):
    if (extracted["reference"], extracted["completed"], extracted["signerEvents"]) != (
            receipt["document"], receipt["completed"], receipt["signers"]):
        raise ValueError("PDF certificate and the live Leo audit trail differ")


def sections(read, folder, pt):
    from inventory_funded import verify_packet
    originals=read("-agreement-evidence")
    entries=verify_packet(folder/originals["name"],originals)
    proof=read("-agreement-review")
    register=read("-signing-register")
    native={r["id"]:r for r in read("-documents")["rows"]}
    layout={r["id"]:r for r in read("-document-layout")["results"]}
    controls=read("-document-controls")["subjects"]
    primary=proof["agreements"]
    shown={r["document"]:r for r in register["receipts"]}
    if len(shown)!=len(register["receipts"]) or len(shown)+register["excludedTestEnvelopes"]!=register["visible"]:
        raise ValueError("The signed register population differs from the captured receipts")
    if {r["deal"] for r in primary}!={r["id"] for r in native.values() if r["board"]=="Under Contract"} or len(primary)!=len({r["deal"] for r in primary}):
        raise ValueError("Active agreement coverage is incomplete")
    covered=set()
    for case in [*primary,*proof["otherOriginals"]]:
        deal=case["deal"]
        pdf=case["file"]; digest=case["sha256"]
        if pdf not in layout or layout[pdf]["deal"]!=deal or layout[pdf]["sha256"]!=digest or case["pages"]!=layout[pdf]["pages"]:
            raise ValueError("Primary document differs from the original Leo file")
        if "pdf/"+digest+".pdf" not in entries:
            raise ValueError("Original agreement missing from encrypted evidence")
        covered.add("pdf/"+digest+".pdf")
        if not 0<case["propertyPage"]<case["certificatePage"]<=case["pages"] or not case["signerEvents"]:
            raise ValueError("Missing property page or certificate evidence")
        if case["corroboratingFile"]:
            if layout[case["corroboratingFile"]]["deal"]!=deal:
                raise ValueError("The additional address evidence belongs to another property")
        if case["provider"]=="Leo":
            compare_native(shown[case["reference"]],case)
    if covered!=set(entries):
        raise ValueError("The agreement packet contains unrelated originals")
    pdfs=proof["nativeAudit"]
    if len(pdfs)!=len(shown) or {r["reference"] for r in pdfs}!=set(shown):
        raise ValueError("The completed register and returned certificates disagree")
    for r in pdfs:
        compare_native(shown[r["reference"]],r)
        if layout[r["file"]]["sha256"]!=r["sha256"] or layout[r["file"]]["deal"]!=shown[r["reference"]]["deal"]:
            raise ValueError("Native certificate is attached to another deal or file version")
    counts=Counter(r["provider"] for r in primary)
    out=["## Purchase agreements and signing receipts","",
         f"All {len(primary)} active under-contract properties have a purchase agreement with a property match inside the contract and a completion certificate in the same PDF. {counts['Leo']} original agreements carry Leo certificates and {counts['PandaDoc']} carry historical PandaDoc certificates. The originals are retained in the encrypted recovery copy.","",
         f"Leo’s [Signed register]({register['source']}) showed {register['visible']} envelopes at {pt(register['read'])}. Two previously identified test envelopes were excluded. The other {len(shown)} across {len(set(r['deal'] for r in shown.values()))} properties each matched a PDF certificate by document ID, completed time, and number of participant signatures. A single property can have several envelopes. The register also includes inspection, closing, lending, assignment and escrow forms.","",
         "| Active property | Verified agreement | Completed (Pacific) | Signer events | Contract / certificate page |",
         "| --- | --- | --- | ---: | --- |"]
    for r in sorted(primary,key=lambda r:(controls[r["deal"]]["state"],controls[r["deal"]]["street"])):
        street=controls[r["deal"]]["street"].replace("|"," ")
        ref="Leo" if r["provider"]=="Leo" else "Historical PandaDoc"
        out.append(f"| [{street}](https://leo.sm3marketing.com/leads/{r['deal']}) | {ref} | {pt(r['completed'])} | {r['signerEvents']} | {r['propertyPage']} / {r['certificatePage']} |")
    for r in primary:
        if r["corroboratingFile"]:
            out.extend(["",f"Leo lists **{controls[r['deal']]['street']}**. The agreement and a second property-specific document read **{r['propertyStreet']}**, {r['city']}. The index keeps both spellings."])
    out.extend(["","The table verifies a purchase agreement in each file and completion by the participants assigned to that envelope. Later amendments, the current buyer’s counterpart, title clearance, and every owner’s authority are separate questions. The date shown is the provider’s completion time. The file’s first contract date and later resale dates can differ.",""])
    return out


def reread_originals(base):
    """Reread the archived PDFs and reproduce their property and signing fields."""
    import json
    from zipfile import ZipFile
    import pypdfium2 as pdfium
    from inventory_funded import verify_packet

    def read(suffix):
        return json.loads(base.with_name(base.stem+suffix+".json").read_text())
    receipt=read("-agreement-evidence")
    proof=read("-agreement-review")
    register={r["document"]:r for r in read("-signing-register")["receipts"]}
    subjects=read("-document-controls")["subjects"]
    path=base.with_name(receipt["name"])
    entries=verify_packet(path,receipt)
    checked=0
    with ZipFile(path) as z:
        for row in [*proof["agreements"],*proof["otherOriginals"]]:
            name="pdf/"+row["sha256"]+".pdf"
            if entries[name]["leoFile"]!=row["file"] or entries[name]["deal"]!=row["deal"]:
                raise ValueError("Recovered original is assigned to a different property or file")
            pages=[]
            with pdfium.PdfDocument(z.read(name)) as doc:
                for page in doc:
                    text=page.get_textpage()
                    try:pages.append(text.get_text_bounded())
                    finally:text.close();page.close()
            if len(pages)!=row["pages"]:
                raise ValueError("Recovered original page count changed")
            alternate=None
            if row["corroboratingFile"]:
                alternate={"street":row["propertyStreet"],"corroboratingFile":row["corroboratingFile"]}
            addr=inspect_pages(pages,subjects[row["deal"]],alternate)
            if row["provider"]=="Leo":
                evidence=leo_certificates(pages)[row["reference"]]
                compare_native(register[row["reference"]],evidence)
            else:
                evidence=historical_certificate(pages)
            if any(row[k]!=v for k,v in {**addr,**evidence}.items()):
                raise ValueError("Original PDF does not reproduce the saved property or signing evidence")
            checked+=1
    return checked


if __name__=="__main__":
    import argparse
    from pathlib import Path
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("capture",type=Path,help="Dated business inventory JSON alongside its private evidence")
    args=ap.parse_args()
    print(f"Reproduced the property page and signing certificate in {reread_originals(args.capture)} original agreements.")
