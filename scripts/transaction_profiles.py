"""Read actual contract, deposit, checklist and showing fields for every property in the transaction cohorts."""
import argparse
import json
import os
from pathlib import Path

from portfolio_census import inventory_reader, stamp
from paths import atomic


def capture(fetch, ids):
    started = stamp()
    rows = []
    for item in ids:
        key = item["id"]
        data = fetch("leo_lead_get", {"id": key})
        if data["lead_id"] != key:
            raise ValueError("The transaction detail returned another property")
        raw = data["lead"]
        show = fetch("leo_lead_showings_list", {"id": key})
        if show.get("next_cursor"):
            raise ValueError("A showing history was cut short")
        included = ("offer_type", "contract_price", "buyer_price", "assignment_fee", "projected_fee", "payoff_amount",
                    "listing_price", "list_price", "buyer_emd_amount", "buyer_emd_holder_role", "buyer_funding_type",
                    "contract_date", "closing_date", "inspection_period_end", "emd_due", "first_leg_id", "tc_checklist")
        rows.append({"id": key, "group": item["group"], "stage": data["stage"]["name"],
                     "board": data["board"]["name"], "read": stamp(),
                     "fields": {k: raw.get(k) for k in included if k in raw},
                     "lenderCompanyPresent": bool(raw.get("lender_company")), "lenderEmailPresent": bool(raw.get("lender_email")),
                     "depositHolderPresent": bool(raw.get("buyer_emd_holder")),
                     "showings": [{k: v for k, v in s.items() if k in
                                  ("id","leadId","lead_id","status","startAt","scheduledAt","scheduled_at",
                                   "createdAt","updatedAt","starts_at","showing_at","start_at","ends_at","endAt","type")} for s in show["showings"]]})
    return {"schema": 1, "started": started, "ended": stamp(), "rows": rows}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("base", type=Path)
    ap.add_argument("--private-work", type=Path, required=True)
    a = ap.parse_args()
    os.umask(0o077)
    def source(key):
        return json.loads(a.base.with_name(a.base.stem + key + ".json").read_text())
    ids = [{"id": r["id"], "group": r["board"]} for r in source("-documents")["rows"] if r["board"] in ("Under Contract","Closed")]
    ids.extend({"id": r["id"], "group": "Parked"} for r in source("-parked")["rows"])
    ids.extend({"id": r["id"], "group": "Canceled"} for r in source("-canceled")["rows"])
    if len({r["id"] for r in ids}) != len(ids):
        raise ValueError("Transaction populations overlap")
    destination = a.base.with_name(a.base.stem + "-transaction-profiles.json")
    if destination.exists():
        ap.error("Use a fresh capture")
    with inventory_reader(a.private_work) as fetch:
        result = capture(fetch, ids)
    atomic(destination, json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(len(ids), "transaction profiles and their full showing registers checked.")
