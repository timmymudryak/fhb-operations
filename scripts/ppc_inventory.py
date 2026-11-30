"""Read acquisition export identities against exact independent phone and email searches in Leo."""
import argparse
import csv
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path

from portfolio_census import paced_reader, reader, stamp
from paths import atomic


def read_export(path):
    output = {}
    with path.open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            key = row["Opportunity ID"]
            if not key or key in output:
                raise ValueError("Opportunity identities must be present and unique")
            output[key] = row
    return output


def resolve(phone_ids, email_ids):
    phone, email = set(phone_ids), set(email_ids)
    overlap = phone & email
    if len(overlap) == 1:
        return "Phone and email", next(iter(overlap))
    if len(overlap) > 1:
        return "Multiple properties share both identifiers", None
    if phone and email:
        return "Conflicting identifiers", None
    single = phone or email
    if len(single) == 1:
        return ("Phone only" if phone else "Email only"), next(iter(single))
    return ("Multiple one-identifier possibilities" if single else "No exact match"), None


def lookup(fetch, field, value):
    rows, seen = {}, set()
    args = {field: value, "archived": "any", "limit": 100}
    while True:
        batch = fetch("leo_leads_list", args)
        for r in batch["leads"]:
            rows[r["id"]] = {k: r.get(k) for k in ("id", "boardName", "stageName", "archivedAt", "updatedAt")}
        cursor = batch.get("next_cursor")
        if not cursor:
            return rows
        if cursor in seen:
            raise ValueError("Leo repeated an identity-search cursor")
        seen.add(cursor)
        args["cursor"] = cursor


def capture(fetch, current, previous, audit, empty, ledger):
    a, b = read_export(previous), read_export(current)
    if not b or read_export(empty):
        raise ValueError("The supplied closing-window export must be empty for this review")
    with audit.open(encoding="utf-8-sig", newline="") as handle:
        checked = {r["GHL opportunity ID"]: (r["Leo URL"] or "").rstrip("/").split("/")[-1]
                   for r in csv.DictReader(handle)}
    started = stamp()
    cache = {}
    if ledger.is_file():
        for row in ledger.read_text().splitlines():
            item = json.loads(row)
            cache[item["queryDigest"]] = item["matches"]
    rows = []
    with ledger.open("a") as progress:
        def find(field, value):
            if not value:
                return {}
            key = hashlib.sha256((field + "|" + value).encode()).hexdigest()
            if key not in cache:
                matches = lookup(fetch, field, value)
                progress.write(json.dumps(dict(queryDigest=key, matches=matches)) + "\n")
                progress.flush()
                cache[key] = matches
            return cache[key]
        for key, r in sorted(b.items()):
            phone, email = find("phone", r["phone"].strip()), find("email", r["email"].strip().lower())
            quality, matched = resolve(phone, email)
            linked = (phone | email).get(matched)
            rows.append({"opportunity": key, "created": r["Created on"], "source": r["source"],
                         "pipeline": r["pipeline"], "status": r["status"], "stage": r["stage"],
                         "hasPhone": bool(r["phone"]), "hasEmail": bool(r["email"]),
                         "phoneIds": sorted(phone), "emailIds": sorted(email), "match": quality,
                         "candidate": linked, "priorAudited": key in checked, "priorLeo": checked.get(key),
                         "newSinceComparison": key not in a, "priorStage": a.get(key, {}).get("stage")})
    return {"schema": 1, "started": started, "ended": stamp(), "previousCount": len(a),
            "removedSinceComparison": sorted(a.keys() - b.keys()), "distinctQueries": len(cache),
            "digests": {k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in
                        [("current", current), ("prior", previous), ("weekend", empty), ("earlierAudit", audit)]},
            "weekendRows": 0, "rows": rows}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("current", "prior", "audit", "weekend", "output"):
        ap.add_argument(name, type=Path)
    ap.add_argument("--private-work", type=Path, required=True)
    args = ap.parse_args()
    os.umask(0o077)
    if args.output.exists():
        ap.error("Use a new evidence path")
    args.private_work.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Resumable lookup results belong to these exact exports.
    fingerprint = hashlib.sha256(args.current.read_bytes() + args.prior.read_bytes()).hexdigest()[:20]
    ledger = args.private_work / (args.output.stem + "-" + fingerprint + ".ppc")
    with reader(portfolio=True) as fetch:
        result = capture(paced_reader(fetch, args.private_work), args.current, args.prior, args.audit,
                         args.weekend, ledger)
    atomic(args.output, json.dumps(result, separators=(",", ":"), ensure_ascii=False) + "\n")
    print(f"Reviewed {len(result['rows'])} intake identities using {result['distinctQueries']} read-only searches.")
