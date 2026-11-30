"""Match campaign identifiers in GHL history to the original production exports and the Ads report."""
import argparse
from collections import defaultdict
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
from zipfile import ZipFile


def event_ids(event):
    match = re.search(r"Campaign: (\d+)\b", event["label"])
    params = event["referrerFields"]
    return {x for x in (match and match[1], params.get("utm_campaign"), params.get("gad_campaignid")) if x}


def capture(contacts, archive, system, foundation, spend_report):
    wanted = set().union(*(event_ids(e) for r in contacts["rows"] for e in r["events"]))
    archive_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    receipt_name = archive.stem.replace("production-", "production-check-", 1) + ".json"
    receipt = json.loads((system.parent / "audits" / receipt_name).read_text())
    if archive.name != "production-" + receipt["snapshot"] + ".zip" or archive_sha != receipt["archive_sha256"]:
        raise ValueError("The source archive differs from its production receipt")
    groups = {}
    fingerprints = {}
    with ZipFile(archive) as zipped, sqlite3.connect(system.resolve().as_uri() + "?mode=ro", uri=True) as db:
        for table, name, date in (("GeoEntry", "campaign", "importedAt"), ("LocationMetric", "campaignName", "date")):
            filename = table + "_export.csv"
            with zipped.open(filename) as member:
                sha = hashlib.sha256()
                for chunk in iter(lambda: member.read(1 << 20), b""):
                    sha.update(chunk)
                fingerprints[table] = sha.hexdigest()
                if fingerprints[table] != receipt["tables"][table]["source_hash"]:
                    raise ValueError("The archived campaign source table differs from its audit")
            counts = defaultdict(int)
            with zipped.open(filename) as member, io.TextIOWrapper(member, encoding="utf-8-sig", newline="") as file:
                for row in csv.DictReader(file):
                    key = row["campaignId"]
                    if key not in wanted:
                        continue
                    label = row[name]
                    counts[key, label] += 1
                    pair = (key, label, table)
                    when = row[date]
                    if pair not in groups:
                        groups[pair] = {"id": key, "name": label, "table": table, "count": 0,
                                        "first": when, "last": when, "sourceRecord": row["id"]}
                    group = groups[pair]
                    group["count"] += 1
                    group["first"] = min(group["first"], when)
                    group["last"] = max(group["last"], when)
            query = """select json_extract(body,'$.campaignId'), json_extract(body,?), count(*)
                       from records where entity=? group by 1,2"""
            saved = {(k, n): v for k, n, v in db.execute(query, ("$." + name, table)) if k in wanted}
            if counts != saved:
                raise ValueError("Campaign identifiers or names differ between restored and production data")
    names = {g["name"] for g in groups.values()}
    with spend_report.open(encoding="utf-8-sig", newline="") as file:
        spend_rows = [r for r in csv.DictReader(file, delimiter="\t") if r["period"] == "YTD" and r["name"] in names]
    with sqlite3.connect(foundation.resolve().as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        account = dict(db.execute("select start_date,end_date,timezone,currency,url from ad_reports where period='YTD'").fetchone())
        spend = {r["campaign"]: dict(r) for r in db.execute("select campaign,kind,cost_cents from campaign_spend where period='YTD'")
                 if r["campaign"] in names}
    from decimal import Decimal
    original = {r["name"]: (r["type"], int(Decimal(r["cost"]) * 100)) for r in spend_rows}
    if original != {k: (r["kind"], r["cost_cents"]) for k, r in spend.items()}:
        raise ValueError("The Ads campaign types or spend differ from the retained account report")
    return {"schema": 1, "read": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "production": archive_sha, "sourceTables": fingerprints,
            "spendReportSha": hashlib.sha256(spend_report.read_bytes()).hexdigest(), "account": account,
            "requestedIds": sorted(wanted), "campaigns": [groups[k] for k in sorted(groups)], "spend": spend}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("contacts", "archive", "system", "foundation", "spend", "output"):
        parser.add_argument(name, type=Path)
    a = parser.parse_args()
    os.umask(0o077)
    packet = capture(json.loads(a.contacts.read_text()), a.archive, a.system, a.foundation, a.spend)
    with a.output.open("x") as out:
        json.dump(packet, out, ensure_ascii=False, indent=2)
    print(len(packet["requestedIds"]), "campaign IDs checked in two production tables and the Ads report.")
