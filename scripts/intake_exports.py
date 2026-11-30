"""Compare the complete GHL acquisitions and Leo seller exports inside an encrypted checkpoint."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import date, datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
from zipfile import ZipFile, ZIP_DEFLATED
from zoneinfo import ZoneInfo

from ppc_inventory import resolve

FILENAMES = ("acquisition", "leo", "november", "weekend", "earlier", "graded")


def csv_rows(raw):
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline="")))


def phone(value):
    digits = re.sub(r"\D", "", value or "")
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits if len(digits) == 10 else ""


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def by_id(rows, field):
    indexed = {r[field]: r for r in rows}
    if len(indexed) != len(rows) or "" in indexed:
        raise ValueError(f"{field} must be present and unique in the export")
    return indexed


def match_exports(raw, receipt):
    tz = ZoneInfo(receipt["zone"])
    start, through, weekend = map(date.fromisoformat, (receipt["from"], receipt["through"], receipt["weekendStart"]))
    acquisition = by_id(csv_rows(raw["acquisition"]), "Opportunity ID")
    lead = by_id(csv_rows(raw["leo"]), "Lead ID")
    november = by_id(csv_rows(raw["november"]), "Opportunity ID")
    dates = {k: datetime.fromisoformat(r["Created on"].replace("Z", "+00:00")).astimezone(tz).date()
             for k, r in acquisition.items()}
    if {k for k, d in dates.items() if start <= d < weekend} != set(november):
        raise ValueError("The unfiltered and date-filtered GHL exports disagree")
    if {k for k, d in dates.items() if weekend <= d <= through} != set(by_id(csv_rows(raw["weekend"]), "Opportunity ID")):
        raise ValueError("The weekend view differs from the full pipeline")
    if len(lead) != receipt["uiLeo"] or len(acquisition) != receipt["uiGhl"]:
        raise ValueError("The exported population differs from the loaded UI count")
    by_phone, by_email = defaultdict(set), defaultdict(set)
    for key, row in lead.items():
        number = phone(row["Phone"])
        email = row["Email"].strip().casefold()
        if number:
            by_phone[number].add(key)
        if email:
            by_email[email].add(key)
    matches = []
    for k, r in acquisition.items():
        phone_ids = by_phone.get(phone(r["phone"]), set())
        mail_ids = by_email.get(r["email"].strip().casefold(), set())
        quality, target = resolve(phone_ids, mail_ids)
        matches.append({"opportunity": k, "contact": r["Contact ID"], "source": r["source"], "stage": r["stage"],
                        "status": r["status"], "day": dates[k].isoformat(), "match": quality,
                        "candidate": target, "phoneHits": len(phone_ids), "emailHits": len(mail_ids)})
    return acquisition, lead, matches


def read_originals(directory, receipt):
    target = directory / receipt["name"]
    if Path(receipt["name"]).name != receipt["name"] or digest(target.read_bytes()) != receipt["sha256"]:
        raise ValueError("The intake exports differ from their encrypted recovery receipt")
    with ZipFile(target) as zipped:
        if sorted(zipped.namelist()) != sorted(k + ".csv" for k in FILENAMES):
            raise ValueError("Unexpected intake export package")
        raw = {k: zipped.read(k + ".csv") for k in FILENAMES}
    if {k: digest(v) for k, v in raw.items()} != receipt["digests"]:
        raise ValueError("One or more original export checksums differ")
    return raw


def create(base, paths, window):
    raw = {k: p.read_bytes() for k, p in zip(FILENAMES, paths)}
    dst = base.with_name(base.stem + "-intake-evidence.zip")
    receipt = dict(schema=1, name=dst.name, read=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   digests={k: digest(v) for k, v in raw.items()}, **window)
    _, _, matches = match_exports(raw, receipt)
    with ZipFile(dst, "x", ZIP_DEFLATED) as zipped:
        for k, data in raw.items():
            zipped.writestr(k + ".csv", data)
    receipt["sha256"] = digest(dst.read_bytes())
    read_originals(base.parent, receipt)
    with dst.with_suffix(".json").open("x") as file:
        json.dump(receipt, file, indent=2)
    print(len(matches), "acquisition opportunities compared to the complete Leo deal export")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("base", type=Path)
    for source in FILENAMES:
        ap.add_argument("--" + source, type=Path, required=True)
    ap.add_argument("--window", type=Path, required=True, help="Observed dates, account timezone and source table totals")
    a = ap.parse_args()
    os.umask(0o077)
    create(a.base, [getattr(a, k) for k in FILENAMES], json.loads(a.window.read_text()))
