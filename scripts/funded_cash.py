"""Reconcile each funded Leo control to the original bank or card export rows in integer cents."""
import argparse
from collections import defaultdict
import csv
from datetime import date,datetime,timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import sqlite3

LABELS={
    "BANK_AND_USER_DISTRIBUTION_SUPPORTED":"Bank receipt with owner-confirmed distribution",
    "DOCUMENT_COMPONENTS_AND_BANK_SUPPORTED_RECEIPT":"Bank receipt and documented fee components",
    "PRIMARY_FUNDING_CONTEXT_AND_CRM_MATCHED_ACTUAL_RECEIPT":"Bank receipt with independent funding context",
    "USER_CONFIRMED_EARNED_FEE":"Bank receipt with owner-confirmed fee treatment",
    "USER_CONFIRMED_FEE_AND_ADVANCE_RECOVERY":"Bank receipt split between fee and recovered advance",
    "WORKING_SOURCE_SUPPORTED_RECEIPT":"Bank receipt matched by the working closing review",
}


def cents(raw):
    value=Decimal(raw)*100
    if value!=value.to_integral_value():
        raise ValueError("Fractional cents in a statement export")
    return int(value)


def original_record(row, cache):
    sha=row["source_sha"]
    if sha not in cache:
        path=Path(row["path"])
        if hashlib.sha256(path.read_bytes()).hexdigest()!=sha:
            raise ValueError("The original bank or card export has changed")
        with path.open(encoding="utf-8-sig",newline="") as f:
            cache[sha]=list(csv.DictReader(f))
    source_line=int(row["source_row"])
    if source_line<2 or source_line>len(cache[sha])+1:
        raise ValueError("Requested transaction is outside the source CSV")
    original=cache[sha][source_line-2]
    if "Transaction" in original and "Amount" in original:
        source_type="Checking";day=date.fromisoformat(original["Date"]);flow=cents(original["Amount"])
    elif "Card Member" in original and "Amount" in original:
        source_type="Credit card";day=datetime.strptime(original["Date"],"%m/%d/%Y").date();flow=-cents(original["Amount"])
    else:
        raise ValueError("Unknown original statement format")
    if flow!=row["flow_cents"] or day.isoformat()!=row["record_date"]:
        raise ValueError("Statement row date or value differs from the imported transaction")
    digest=hashlib.sha256(json.dumps(original,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
    return {"statementSha256":sha,"line":source_line,"rowSha256":digest,"date":day.isoformat(),
            "amount":original["Amount"],"source":source_type,"flow":flow,"link":row["link_type"]}


def capture(database):
    cache,rows={},defaultdict(list)
    with sqlite3.connect(database.resolve().as_uri()+"?mode=ro",uri=True) as db:
        db.row_factory=sqlite3.Row
        db.execute("BEGIN")
        edges=db.execute("""select cc.*,b.source_sha,b.filename,b.source_row,b.flow_cents,b.record_date,f.path
            from control_cash cc join bank_rows b using(row_uid) join bank_files f on f.name=b.filename and f.sha256=b.source_sha
            order by cc.control_id,b.record_date,cc.row_uid""").fetchall()
        if len(edges)!=db.execute("select count(*) from control_cash").fetchone()[0]:
            raise ValueError("Some closing cash links lack an original file")
        for row in edges:
            ref=original_record(row,cache)
            parts=db.execute("""select component_id,category,treatment,revenue_cents,expense_cents
                from ledger_components where row_uid=? order by component_id""",(row["row_uid"],)).fetchall()
            if not parts:
                raise ValueError("Linked bank activity has no accounting components")
            ref["components"]=[dict(x) for x in parts]
            rows[row["control_id"]].append(ref)
        cases=[]
        for row in db.execute("select * from controls order by lead_id"):
            cases.append({"deal":row["lead_id"],"control":row["control_id"],"status":row["receipt_status"],
                          "cash":row["linked_cash_cents"],"recognized":row["recognized_receipt_cents"],
                          "held":row["held_cash_cents"],"revenues":row["revenue_after_grossup_cents"],
                          "directCosts":row["direct_cost_cents"],"contribution":row["contribution_cents"],
                          "rows":rows.pop(row["control_id"])})
        if rows:
            raise ValueError("Statement links exist outside closing controls")
        business=dict(db.execute("select sum(revenue_cents) revenue,sum(expense_cents) expenses from ledger_components").fetchone())
    result={"schema":1,"read":datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "originalSources":len(cache),"cases":cases,"business":business}
    reconcile(result)
    return result


def reconcile(packet):
    used,participants=set(),set()
    for c in packet["cases"]:
        if c["deal"] in participants or c["control"]!="leo:"+c["deal"]:
            raise ValueError("Duplicate or unlinked funded deal")
        participants.add(c["deal"])
        receipt_total=0; direct_paid=0; fee_components=0; cost_components=0; separate_cost_components=0
        for row in c["rows"]:
            key=(row["statementSha256"],row["line"])
            if key in used:
                raise ValueError("A bank or card row was allocated more than once")
            used.add(key)
            name=row["source"]
            if name not in ("Checking","Credit card") or cents(row["amount"])*(1 if name=="Checking" else -1)!=row["flow"]:
                raise ValueError("The statement convention and economic flow disagree")
            if row["link"]=="receipt" and row["flow"]>0:
                receipt_total+=row["flow"]
            elif row["link"]=="recognized cost" and row["flow"]<0:
                direct_paid-=row["flow"]
                separate_cost_components+=sum(p["expense_cents"] for p in row["components"])
            else:
                raise ValueError("Unrecognized receipt or allocated cost")
            fee_components+=sum(p["revenue_cents"] for p in row["components"])
            cost_components+=sum(p["expense_cents"] for p in row["components"])
        if not receipt_total or (receipt_total,fee_components,cost_components,fee_components-cost_components)!=(c["cash"],c["revenues"],c["directCosts"],c["contribution"]):
            raise ValueError("Original activity or ledger components differ from the property control")
        if direct_paid!=separate_cost_components or fee_components-c["recognized"]!=c["directCosts"]-direct_paid:
            raise ValueError("Costs netted by title differ from the revenue gross-up")
    if sum(c["revenues"] for c in packet["cases"])!=packet["business"]["revenue"]:
        raise ValueError("The funded population does not explain ledger revenue")


def sections(read,pt):
    packet=read("-funded-cash");reconcile(packet)
    subjects=read("-document-controls")["subjects"]
    closed={r["id"] for r in read("-documents")["rows"] if r["board"]=="Closed"}
    cases=packet["cases"]
    if {r["deal"] for r in cases}!=closed:
        raise ValueError("The bank-supported properties differ from the funded Leo population")
    def money(v):return f"${v/100:,.2f}"
    def sum_field(k):return sum(c[k] for c in cases)
    receipts=[r for c in cases for r in c["rows"] if r["link"]=="receipt"]
    debits=[r for c in cases for r in c["rows"] if r["link"]=="recognized cost"]
    recovered=sum_field("cash")-sum_field("recognized")
    grossup=sum_field("revenues")-sum_field("recognized")
    dates=sorted(r["date"] for r in receipts)
    out=["## From the actual deposits to deal revenue","",
         f"Re-read the source bank and card exports on {pt(packet['read'])}. Each of the {len(cases)} funded Leo properties is linked to an incoming bank statement entry. There are {len(receipts)} distinct deposit lines, dated {dates[0]} through {dates[-1]}, and {len(debits)} separately paid direct-cost lines. Every linked amount and date matched the original export. An owner-confirmed fee label can coexist with a verified bank deposit.","",
         "| Bridge | Amount |","| --- | ---: |",
         f"| Incoming bank deposits | {money(sum_field('cash'))} |",
         f"| Advance repayment included in deposits | {money(recovered)} |",
         f"| Fee portion of deposits | {money(sum_field('recognized'))} |",
         f"| Costs withheld at settlement and added back to show gross revenue | {money(grossup)} |",
         f"| Deal revenue in the working ledger | {money(sum_field('revenues'))} |",
         f"| Separate direct costs charged or paid | {money(-sum(r['flow'] for r in debits))} |",
         f"| Total direct costs including settlement withholdings | {money(sum_field('directCosts'))} |",
         f"| Deal contribution before other business expenses | {money(sum_field('contribution'))} |","",
         "The rows below identify bank receipts and how the closing review classified them. The encrypted inventory keeps the statement fingerprint, original row number, date, amount and accounting components for each link. Raw account and counterparty information stays in the original source exports.","",
         "| Funded property | Deposit dates | Bank receipts | Revenue | Direct cost | Evidence for fee treatment |",
         "| --- | --- | ---: | ---: | ---: | --- |"]
    for c in sorted(cases,key=lambda x:(subjects[x["deal"]]["state"],subjects[x["deal"]]["street"])):
        addr=subjects[c["deal"]]["street"]
        deposit_dates=", ".join(r["date"] for r in c["rows"] if r["link"]=="receipt")
        out.append(f"| [{addr}](https://leo.sm3marketing.com/leads/{c['deal']}) | {deposit_dates} | {money(c['cash'])} | {money(c['revenues'])} | {money(c['directCosts'])} | {LABELS[c['status']]} |")
    return [*out,"","The working books include the separately documented November 27 compensation after the full reconciliation cutoff. Owner distributions sit below profit. [[Finance and closing controls]]",""]


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("database",type=Path)
    ap.add_argument("output",type=Path)
    args=ap.parse_args()
    os.umask(0o077)
    data=capture(args.database)
    with args.output.open("x") as file:json.dump(data,file,indent=2)
    print(f"Reconciled original receipts and direct costs for {len(data['cases'])} funded properties.")
