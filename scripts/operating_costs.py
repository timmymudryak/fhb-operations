"""Check commercial operating costs against original financial exports and dated vendor documents."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import date, datetime, timezone
import hashlib
import json
import os
import re
from pathlib import Path
import sqlite3
from zipfile import ZIP_DEFLATED, ZipFile

from funded_cash import cents
from inventory_funded import verify_packet

CATEGORIES = ("Software & subscriptions", "Software & AI subscriptions/usage",
              "Phone & communications", "Real-estate data & lead tools")


def sha(content):
    return hashlib.sha256(content).hexdigest()


def row_digest(row):
    return sha(json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode())


def original_flow(row):
    if "Post Date" in row and "Transaction Date" in row:
        return datetime.strptime(row["Post Date"], "%m/%d/%Y").date().isoformat(), cents(row["Amount"])
    if "Card Member" in row:
        return datetime.strptime(row["Date"], "%m/%d/%Y").date().isoformat(), -cents(row["Amount"])
    if "Transaction" in row:
        return date.fromisoformat(row["Date"]).isoformat(), cents(row["Amount"])
    raise ValueError("An original banking export needs its own date and amount convention")


def record(row, cache):
    digest = row["source_sha"]
    if digest not in cache:
        f = Path(row["path"])
        if sha(f.read_bytes()) != digest:
            raise ValueError("The original financial file differs from its import")
        with f.open(encoding="utf-8-sig", newline="") as source:
            cache[digest] = list(csv.DictReader(source))
    line = int(row["source_row"])
    if line < 2 or line > len(cache[digest]) + 1:
        raise ValueError("The imported bank reference has no original row")
    original = cache[digest][line - 2]
    day, flow = original_flow(original)
    if (day, flow) != (row["record_date"], row["flow_cents"]):
        raise ValueError("The original financial export and imported transaction disagree")
    return original, {"statement": digest, "line": line, "rowDigest": row_digest(original), "date": day, "flow": flow}


def capture(database, funded, source_docs):
    cache, vendors, original_rows = {}, [], []
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        db.execute("begin")
        qry = """select l.component_id,l.accounting_date,l.expense_cents,l.category,c.counterparty,
                        b.source_sha,b.source_row,b.record_date,b.flow_cents,f.path
                 from ledger_components l join component_counterparties c using(component_id)
                 join bank_rows b using(row_uid) join bank_files f on b.filename=f.name and b.source_sha=f.sha256
                 where l.category in (?,?,?,?) and l.expense_cents<>0 order by l.component_id"""
        expected = db.execute("select count(*) from ledger_components where category in (?,?,?,?) and expense_cents<>0", CATEGORIES).fetchone()[0]
        for row in db.execute(qry, CATEGORIES):
            _, ref = record(row, cache)
            vendors.append({**ref, "component": row["component_id"], "bookDate": row["accounting_date"],
                            "expense": row["expense_cents"], "category": row["category"], "vendor": row["counterparty"]})
        if len(vendors) != expected or len({r["component"] for r in vendors}) != expected:
            raise ValueError("A booked commercial component is missing a single original statement reference")
        bank = db.execute("""select b.source_sha,b.source_row,b.record_date,b.flow_cents,f.path
                             from control_cash c join bank_rows b using(row_uid)
                             join bank_files f on b.filename=f.name and b.source_sha=f.sha256
                             order by b.source_sha,cast(b.source_row as integer)""")
        for row in bank:
            orig, ref = record(row, cache)
            original_rows.append({**ref, "original": orig})
        bills = [dict(r) for r in db.execute("select * from billing_evidence order by source_date")]
    docs = json.loads((source_docs / "index.json").read_text())
    for doc in docs:
        path = source_docs / doc["filename"]
        if path.parent != source_docs or sha(path.read_bytes()) != doc["sha256"] or path.stat().st_size != doc["bytes"]:
            raise ValueError("A vendor PDF differs from the downloaded attachment")
    result = {"schema": 1, "read": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "vendorEntries": vendors, "bills": bills, "cashRows": original_rows, "documents": docs}
    check_cash(result, funded)
    return result


def check_cash(packet, funded):
    expected = {(r["statementSha256"], r["line"]): r for c in funded["cases"] for r in c["rows"]}
    originals = {(r["statement"], r["line"]): r for r in packet["cashRows"]}
    if originals.keys() != expected.keys() or len(originals) != len(packet["cashRows"]):
        raise ValueError("The portable original bank rows and the funded closing controls differ")
    for k, r in originals.items():
        previous = expected[k]
        original = r["original"]
        if row_digest(original) != previous["rowSha256"] or r["rowDigest"] != previous["rowSha256"]:
            raise ValueError("An original funded bank row has changed")
        if original_flow(original) != (previous["date"], previous["flow"]) or (r["date"], r["flow"]) != original_flow(original):
            raise ValueError("The original banking date or amount differs from its funded control")


def package(folder, base, docs):
    from tempfile import NamedTemporaryFile
    target = base.with_name(base.stem + "-billing-evidence.zip")
    if target.exists():
        raise ValueError("Use a fresh source capture")
    manifest = {}
    with NamedTemporaryFile(dir=target.parent, delete=False) as temp:
        temp_path = Path(temp.name)
    try:
        with ZipFile(temp_path, "w", ZIP_DEFLATED) as zipped:
            for doc in docs:
                key = "pdf/" + doc["sha256"] + ".pdf"
                if key in manifest:
                    continue
                zipped.write(folder / doc["filename"], key)
                manifest[key] = {"sha256": doc["sha256"], "message": doc["message"]}
            zipped.writestr("manifest.json", json.dumps({"entries": manifest}, separators=(",", ":")))
        os.link(temp_path, target)
    finally:
        temp_path.unlink()
    receipt = {"schema": 1, "name": target.name, "sha256": sha(target.read_bytes()), "files": len(manifest)}
    verify_packet(target, receipt)
    with target.with_suffix(".json").open("x") as f:
        json.dump(receipt, f, indent=2)


def sections(read, directory, pt):
    packet = read("-operating-costs")
    funded = read("-funded-cash")
    check_cash(packet, funded)
    documents = packet["documents"]
    receipt = read("-billing-evidence")
    archive = verify_packet(directory / receipt["name"], receipt)
    messages = {r["id"]: r for r in read("-billing-messages")["rows"]}
    if set(archive) != {"pdf/" + r["sha256"] + ".pdf" for r in documents}:
        raise ValueError("The recovery copy lacks a reviewed billing document")
    for d in documents:
        if d["filename"] not in messages[d["message"]]["pdfNames"]:
            raise ValueError("The original vendor message does not contain the indicated attachment")
    rows = packet["vendorEntries"]
    by_vendor = defaultdict(list)
    for r in rows:
        by_vendor[r["vendor"]].append(r)
    if len({r["component"] for r in rows}) != len(rows):
        raise ValueError("Duplicate commercial expense component")
    scope = {r["category"]: r["entries"] for r in read("-commercial")["categories"] if r["category"] in CATEGORIES}
    if Counter(r["category"] for r in rows) != scope:
        raise ValueError("The commercial counterparty census differs from the original ledger")
    money = lambda c: f"${c/100:,.2f}"
    def vendor_table(name, group):
        last = max(r["bookDate"] for r in group)
        latest = sum(r["expense"] for r in group if r["bookDate"] == last)
        return f"| {name} | {len(group)} | {min(r['bookDate'] for r in group)} | {last} | {money(latest)} | {money(sum(r['expense'] for r in group))} |"
    old = ("PandaDoc", "Quo", "Monday.com")
    out = ["## Which tools carried a real cost", "",
           f"Checked {len(rows)} posted ledger components in software, AI, real-estate data and phone service against their original card or checking rows. They cover {len(by_vendor)} counterparties and {len({r['statement'] for r in rows})} source files. The dates and expense amounts below follow the reconciled ledger. A statement credit reduces that total.", "",
           "Tim confirms that Leo replaced the operating functions of Monday, Quo and PandaDoc. Their most recent entries in the reconciled books are shown separately. A paid period can overlap a migration. The merchant charges alone cannot establish whether the account is still renewing.", "",
           "| Former operating tool | Entries | First booked | Last booked | Net on last booked date | Net in the period |",
           "| --- | ---: | --- | --- | ---: | ---: |"]
    out += [vendor_table(name, by_vendor[name]) for name in old if name in by_vendor]
    out += ["", "| Other booked provider | Entries | First booked | Last booked | Net on last booked date | Net in the period |",
            "| --- | ---: | --- | --- | ---: | ---: |"]
    for name, g in sorted(by_vendor.items(), key=lambda p: -sum(r["expense"] for r in p[1])):
        if name not in old:
            out.append(vendor_table(name, g))
    out += ["", "The ledger covers classified FHB expenses through the reconciliation cutoff. A free, prepaid, owner-paid or bundled service can be absent from this table.", "",
            "### Dated billing evidence", "",
            "| Provider | Payment date | Amount | What the actual document covers |", "| --- | --- | ---: | --- |"]
    for bill in packet["bills"]:
        key = bill["url"].split("/")[-1]
        m = messages[key]
        if money(bill["amount_cents"]) not in m["retainedPaymentText"]:
            raise ValueError("The vendor document does not show the recorded payment amount")
        detail = (f"CRM Scale from {bill['service_start']} through {bill['service_end']}." if bill["service_start"]
                  else "Payment applied to the Ads account. Campaign service dates are recorded in the Ads reports.")
        if bill.get("credit_cents"):
            detail += " The invoice applied an existing balance."
        out.append(f"| [{bill['issuer']}]({m['url']}) | {bill['source_date']} | {money(bill['amount_cents'])} | {detail} |")
    panda = next(r for r in messages.values() if any(f.startswith("invoice_") for f in r["pdfNames"]))
    verified = [r for r in by_vendor.get("PandaDoc", []) if r["bookDate"] == panda["at"][:10]
                and money(r["expense"]) in panda["retainedPaymentText"]]
    plan = re.search(r"Business Monthly x (\d+)\s+([A-Z][a-z]{2} \d+ [–-] [A-Z][a-z]{2} \d+, \d{4})", panda["retainedPaymentText"])
    guests = re.search(r"Guest x (\d+)", panda["retainedPaymentText"])
    invoice = re.search(r"Invoice (\d+)", panda["retainedPaymentText"])
    if len(verified) != 1 or not (plan and guests and invoice):
        raise ValueError("The archived plan invoice differs from the dated PandaDoc posting")
    out += [f"| [PandaDoc]({panda['url']}) | {panda['at'][:10]} | {money(verified[0]['expense'])} | {plan[2]}. Invoice {invoice[1]} lists {plan[1]} Business Monthly seats and {guests[1]} guests. |",
            "", "The February invoice establishes that period’s seat quantities. Later bank activity establishes later payments. Current seat holders, cancellation effective dates and future renewals remain unverified here.", "",
            f"The encrypted recovery copy also includes the original fields of all {len(packet['cashRows'])} statement rows used for the funded-property receipts and direct costs. Recovery verifies each row fingerprint, date, amount and closing reference.", ""]
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("base", type=Path)
    ap.add_argument("database", type=Path)
    ap.add_argument("documents", type=Path)
    a = ap.parse_args()
    os.umask(0o077)
    out = a.base.with_name(a.base.stem + "-operating-costs.json")
    funded = json.loads(a.base.with_name(a.base.stem + "-funded-cash.json").read_text())
    packet = capture(a.database, funded, a.documents)
    package(a.documents, a.base, packet["documents"])
    with out.open("x") as f:
        json.dump(packet, f, ensure_ascii=False, separators=(",", ":"))
    print(len(packet["vendorEntries"]), "commercial components and", len(packet["cashRows"]), "original closing rows verified.")
