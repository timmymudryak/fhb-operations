"""Compare the accepted historical board, native closing report and original bank-linked property accounting."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3

from funded_cash import cents, reconcile
from intake_exports import by_id, digest
from intake_review import display_money, report_row


def amount(value):
    return cents(str(value))


def column_definitions(value, key):
    if isinstance(value, dict):
        if value.get("id") == key and "title" in value:
            yield {k: value[k] for k in ("id", "title", "type")}
        for item in value.values():
            yield from column_definitions(item, key)
    if isinstance(value, list):
        for item in value:
            yield from column_definitions(item, key)


def capture(prior, metadata, database):
    accepted = json.loads(prior.read_bytes())
    source = Path(accepted["source_readback"])
    raw = source.read_bytes()
    if digest(raw) != accepted["source_readback_SHA256"] or not accepted["all_checks_pass"]:
        raise ValueError("Historical signoff or original readback fingerprint does not match")
    source_data = json.loads(raw)
    board, = source_data["monday_2026"]["boards"]
    group, = board["groups"]
    if group["items_page"]["cursor"] or source_data["leo_closed_drill_2026"]["truncated"]:
        raise ValueError("Historical closing registers were partial")
    key = "numeric_mkwz25yq"
    field, = column_definitions(json.loads(metadata.read_bytes())["structuredContent"], key)
    if (field["title"],field["type"]) != ("Assignment Fee","numbers"):
        raise ValueError("Historical fee column meaning differs")
    items = by_id(group["items_page"]["items"], "id")
    drill = by_id(source_data["leo_closed_drill_2026"]["rows"], "lead_id")
    rows = []
    for row in accepted["per_deal_current28"]:
        item = items.pop(row["Monday_item_id"])
        native = drill.pop(row["leo_id"])
        field_value, = [v for v in item["column_values"] if v["id"] == key]
        cross = row["original_crosswalk"]
        if not cross["property_verified"] or (cross["leo_id"], cross["monday_item_id"]) != (native["lead_id"], item["id"]):
            raise ValueError("Property identity differs from the accepted crosswalk")
        totals = (field_value["text"], json.loads(field_value["value"]), row["Monday_assignment_fee"], row["Leo_profit"], native["profit"])
        if len({amount(v) for v in totals}) != 1 or amount(native["amount"]) != amount(row["Leo_revenue"]):
            raise ValueError("Historical board and Leo amounts differ")
        rows.append(dict(id=native["lead_id"], item=item["id"], display=field_value["text"], raw=field_value["value"],
                         leoFee=amount(native["amount"]), leoProfit=amount(native["profit"])))
    if items or drill or len(rows) != accepted["current2026_totals"]["Monday_rows"]:
        raise ValueError("Historical source rows are missing")
    with sqlite3.connect(database.resolve().as_uri()+"?mode=ro",uri=True) as db:
        db.row_factory=sqlite3.Row
        notes=[dict(r) for r in db.execute("select lead_id, historical_crm_net_cents, variance_note, contribution_cents from controls order by lead_id")]
    return {"schema":1, "read":datetime.now(timezone.utc).isoformat(timespec="seconds"), "historicalRead":source_data["captured_at"],
            "acceptedSha256":digest(prior.read_bytes()), "rawSha256":digest(raw), "columnMetadataSha256":digest(metadata.read_bytes()),
            "board":board["id"], "boardName":board["name"], "group":group["title"], "field":field, "rows":rows, "financeNotes":notes}


def sections(read, pt):
    prior = read("-closing-history")
    live = read("-transaction-ledger")
    bank = read("-funded-cash")
    reconcile(bank)
    dates = live["range"]
    drill = live["closed"]
    rollup = live["dispositions"]
    if drill["truncated"] or not live["terminal"]["expenses"] or rollup["sale_legs"] or rollup["attribution"] != "realtime":
        raise ValueError("Live closing report scope has changed")
    rows = by_id(drill["rows"], "lead_id")
    money = by_id(bank["cases"], "deal")
    notes = by_id(prior["financeNotes"], "lead_id")
    historic = by_id(prior["rows"], "id")
    if rows.keys()!=money.keys() or rows.keys()!=notes.keys() or not historic.keys() <= rows.keys():
        raise ValueError("Bank, historical or native closing population mismatch")
    expenses=Counter()
    for entry in by_id(live["expenses"],"id").values():
        expenses[entry["lead_id"]]+=amount(entry["amount"])
    by_property = []
    for key, native in rows.items():
        gross,profit=amount(native["amount"]),amount(native["profit"])
        if gross-expenses[key]!=profit or money[key]["contribution"]!=notes[key]["contribution_cents"]:
            raise ValueError("Native expenses or ledger contribution differ at property level")
        if key in historic and (amount(historic[key]["display"])!=historic[key]["leoProfit"] or
                               amount(json.loads(historic[key]["raw"]))!=historic[key]["leoProfit"]):
            raise ValueError("The historical fee differs from its original saved field")
        by_property.append((key,gross,profit,money[key]["contribution"],profit-money[key]["contribution"]))
    total=rollup["total"]
    gross,profit,contrib,difference=[sum(r[k] for r in by_property) for k in range(1,5)]
    if (len(rows),gross,profit)!=(drill["total"],amount(drill["summary"]["revenue"]),amount(drill["summary"]["profit"])) or (
            len(rows),gross,profit)!=(total["closed"],amount(total["closed_fees"]),amount(total["closed_profit"])):
        raise ValueError("Live closing rollup differs from the individual property drill")
    same=sum(amount(rows[k]["profit"])==v["leoProfit"] for k,v in historic.items())
    old_total=sum(r["leoProfit"] for r in historic.values())
    subjects=read("-document-controls")["subjects"]
    def address(key):
        s=subjects[key]
        return ", ".join(x for x in (s["street"],s["city"],s["state"]) if x)
    new=sorted(rows.keys()-historic.keys(), key=address)
    out=["## Historical closing board, Leo and the bank", "",
         f"On {pt(prior['historicalRead'])}, the historical {prior['boardName']} group “{prior['group']}” had {len(historic)} property rows. Its numeric {prior['field']['title']} column matched the Leo profit on each property. The combined amount was {display_money(old_total)}. Every row was checked against its original saved field value and the accepted property crosswalk.", "",
         f"The live Leo dispositions report covered {dates['from']} through {dates['to']} in {dates['zone']}, using real-time attribution. At {pt(live['read'])}, {same} of the original {len(historic)} profits still matched. Additional funded properties: "+(", ".join(f"{address(k)} ({display_money(amount(rows[k]['profit']))})" for k in new) or "none")+".", "",
         "| Measure | Amount | Scope |","| --- | ---: | --- |",
         report_row("Leo reported gross closing fees",display_money(gross),f"{len(rows)} funded properties"),
         report_row("Native Leo expenses included",display_money(gross-profit),f"{sum(bool(expenses[k]) for k in rows)} funded properties"),
         report_row("Leo reported profit",display_money(profit),"Gross closing fees less recorded native expenses"),
         report_row("Bank-linked deal contribution",display_money(contrib),"Working ledger gross fee less direct property costs, before overhead"),
         report_row("Leo profit less bank-linked contribution",display_money(difference),"Sum of the per-property differences below"), "",
         "| Property | Historical board fee | Current Leo fee | Current Leo profit | Contribution in working ledger | Leo profit less contribution |",
         "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for key,gross_i,profit_i,contrib_i,delta in sorted(by_property,key=lambda r:(-abs(r[4]),address(r[0]))):
        out.append(report_row(address(key),display_money(historic[key]["leoProfit"]) if key in historic else "Outside earlier group",
                              display_money(gross_i),display_money(profit_i),display_money(contrib_i),display_money(delta)))
    out+=["","**Explanations for differences.** These are dated working-ledger explanations. The separate funded-cash section traces the original bank rows. Company profit also includes operating expenses.",""]
    for key,_,_,_,delta in sorted(by_property,key=lambda r:-abs(r[4])):
        if delta:
            out.append(f"- **{address(key)}.** {notes[key]['variance_note'] or 'No explanation in the working control.'}")
    return out+[""]


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for arg in ("accepted","columns","database","output"):
        ap.add_argument(arg,type=Path)
    a=ap.parse_args()
    os.umask(0o077)
    data=capture(a.accepted,a.columns,a.database)
    with a.output.open("x") as f:
        json.dump(data,f,ensure_ascii=False)
    print(len(data["rows"]),"historical board rows and",len(data["financeNotes"]),"working property controls checked.")
