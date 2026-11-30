"""Inventory existing work, native transaction milestones and their supporting source records."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from closing_bridge import amount
from intake_exports import by_id
from intake_review import counts, display_money, report_row


def instant(value):
    return datetime.fromisoformat(value.replace("Z","+00:00"))


def task_sections(read,pt):
    saved=read("-task-history")
    rows=by_id(saved["rows"],"id")
    open_rows=[r for r in rows.values() if not r["completed_at"]]
    done=[r for r in rows.values() if r["completed_at"]]
    if (len(open_rows),len(done))!=(saved["openCount"],saved["doneCount"]):
        raise ValueError("Existing task totals differ from the independent native queues")
    cutoff=instant(saved["ended"])
    eastern=ZoneInfo("America/New_York")
    def overdue(r):
        return bool(r["due_at"]) and instant(r["due_at"])<cutoff
    late=[r for r in open_rows if overdue(r)]
    earlier=[r for r in late if instant(r["due_at"]).astimezone(eastern).date()<cutoff.astimezone(eastern).date()]
    owner_rows=defaultdict(list)
    for r in open_rows:
        ids=by_id(r["owners"],"user_id") if r["owners"] else {}
        for v in ids.values():owner_rows[v["name"]].append(r)
        if not ids:owner_rows["Unassigned"].append(r)
    queue=Counter(r["lead_id"] for r in open_rows if r.get("lead_id"))
    summary=Counter(r["source"] for r in late)
    oldest=min((instant(r["due_at"]) for r in late),default=None)
    out=["## Existing work and overdue reminders","",
         f"At {pt(saved['ended'])}, the complete register matched separate open and completed reads: {len(rows)} existing tasks, {len(open_rows)} open and {len(done)} completed. {len(late)} open tasks were past their exact due time; {len(earlier)} were due on an earlier Eastern calendar date. {sum(not r['due_at'] for r in open_rows)} open tasks had no due time. The oldest past-due date was {oldest.astimezone(eastern).date() if oldest else 'unavailable'}.","",
         f"Open tasks with a deal link span {len(queue)} properties, including {sum(n>1 for n in queue.values())} properties with multiple open tasks. {sum(not r.get('lead_id') for r in open_rows)} open records lack a deal link. {sum(len(r['owners'])==1 for r in open_rows)} open tasks have exactly one named owner.","",
         "| Existing task owner | Open | Overdue | User-created | Drip-created | Undated |",
         "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for who,rs in sorted(owner_rows.items(),key=lambda item:-len(item[1])):
        out.append(report_row(who,len(rs),sum(overdue(r) for r in rs),sum(r["source"]=="user" for r in rs),
                              sum(r["source"]=="drip" for r in rs),sum(not r["due_at"] for r in rs)))
    generic=[r for r in open_rows if r["title"].strip().casefold()=="follow up with seller/agent"]
    generic_ids={r["lead_id"] for r in generic if r.get("lead_id")}
    portfolio=by_id(read("-portfolio-leads")["profiles"],"id")
    signed={r["id"] for r in read("-transaction-profiles")["rows"] if r["group"]=="Under Contract"}
    signed_generic_only=[k for k in signed if k in generic_ids and all(r["title"].strip().casefold()=="follow up with seller/agent" for r in open_rows if r.get("lead_id")==k)]
    out+=["",f"Past-due task origins: {counts(summary)}. Completed task origins: {counts(Counter(r['source'] for r in done))}. Completion records a workflow event. The call result or seller reply establishes whether contact occurred.","",
          f"There were {len(generic)} exact “follow up with seller/agent” reminders across {len(generic_ids)} distinct properties. Their boards were {counts(Counter(portfolio[k]['board'] for k in generic_ids))}. Among the {len(signed)} under-contract files, {len(signed_generic_only)} had only that wording on their open tasks. The evidence-backed action, operating owner and escalation for each file are in [[Signed deal handoff report]].",""]
    return out


def deal_sections(read,pt):
    packet=read("-transaction-profiles")
    rows=by_id(packet["rows"],"id")
    ledger=read("-transaction-ledger")
    types=by_id(ledger["desk"]["types"],"slug")
    definitions={k:by_id(v["checklist"],"slug") for k,v in types.items()}
    desk=by_id(ledger["desk"]["files"],"lead_id")
    if set(desk)!={k for k,r in rows.items() if r["group"] in ("Under Contract","Parked")}:
        raise ValueError("Dispositions desk and individual transaction groups differ")
    for k,r in desk.items():
        check_a={s:(v.get("done_at"),v.get("done_by_user_id")) for s,v in (r["checklist"] or {}).items()}
        check_b={s:(v.get("at"),v.get("by")) for s,v in rows[k]["fields"]["tc_checklist"].items()}
        if check_a!=check_b or r["deal_type"]!=rows[k]["fields"]["offer_type"]:
            raise ValueError("Desk checklist or deal type differs from the individual native profile")
    originals=by_id(read("-agreement-review")["agreements"],"deal")
    funded=by_id(read("-funded-cash")["cases"],"deal")
    if set(originals)!={k for k,r in rows.items() if r["group"]=="Under Contract"} or set(funded)!={k for k,r in rows.items() if r["group"]=="Closed"}:
        raise ValueError("The independent agreement or bank populations differ from the native transaction register")
    groups=("Under Contract","Parked","Closed","Canceled")
    coverage={g:[r for r in rows.values() if r["group"]==g] for g in groups}
    shows=by_id([s for r in rows.values() for s in r["showings"]],"id")
    for r in rows.values():
        if any(s["lead_id"]!=r["id"] for s in r["showings"]):
            raise ValueError("Showing on the wrong property")
    if not all(ledger["terminal"].get(k) for k in ("appointments","expenses","retrades")):
        raise ValueError("A supporting transaction register was incomplete")
    def marks(r):
        return {slug:v for slug,v in r["fields"]["tc_checklist"].items() if v.get("at") and v.get("by")}
    out=["## Contract milestones and transaction evidence","",
         f"Read {len(rows)} property profiles and their showing histories through {pt(packet['ended'])}. Independently compared all {len(desk)} active and parked dispositions-desk rows to those individual profiles. The deal type, marked item, person and time matched on every property.","",
         "| Population | Properties | Deal type present | Dated checklist marks | Properties with a mark | Buyer deposit amount present | Buyer funding type present | Showings |",
         "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for label,rs in coverage.items():
        out.append(report_row(label,len(rs),sum(bool(r["fields"]["offer_type"]) for r in rs),sum(len(marks(r)) for r in rs),
                              sum(bool(marks(r)) for r in rs),sum(r["fields"]["buyer_emd_amount"] is not None for r in rs),
                              sum(bool(r["fields"]["buyer_funding_type"]) for r in rs),sum(len(r["showings"]) for r in rs)))
    funds_marks=sum("received_funds" in marks(rows[k]) for k in funded)
    out+=["",f"**Funds received.** The {len(funded)} funded files had {funds_marks} dated ‘Received Funds’ checkmarks. Original bank rows support deposits on {len(funded)} of them. All {len(originals)} active files have executed agreement evidence. A missing checklist mark alone cannot establish a missing deposit, signature or unfinished closing.","",
          "| Current template | Configured active items | Files in reviewed populations | Dated marks inside template | Other stored marks |",
          "| --- | ---: | ---: | ---: | ---: |"]
    for slug,t in types.items():
        rs=[r for r in rows.values() if r["fields"]["offer_type"]==slug]
        ids={k for k,v in definitions[slug].items() if v["active"]}
        out.append(report_row(t["label"],len(ids),len(rs),sum(len(marks(r).keys() & ids) for r in rs),sum(len(marks(r).keys()-ids) for r in rs)))
    labels=defaultdict(dict)
    unmapped=Counter()
    for slug,t in definitions.items():
        for item,info in t.items():labels[item][slug]=info["label"]
    for r in rows.values():
        slug=r["fields"]["offer_type"]
        for item in marks(r).keys()-definitions.get(slug,{}).keys():
            unmapped[(slug or "No type",item)]+=1
    out+=["","**Checklist labels depend on the deal type.** Shared storage keys with different current labels:",""]
    for item,slugs in sorted(labels.items()):
        if len(set(slugs.values()))>1:
            out.append(f"- {item}: "+", ".join(types[k]["label"]+" = "+v for k,v in slugs.items())+".")
    if unmapped:
        out+=["","Other saved marks that have no label in that property's current template: "+", ".join(f"{slug} / {i} ({n})" for (slug,i),n in sorted(unmapped.items()))+"."]
    appointments=by_id(ledger["appointments"],"id")
    expenses=by_id(ledger["expenses"],"id")
    trades=by_id(ledger["retrades"],"id")
    out+=["","**Appointments and showings.** "+f"The full native appointment register returned {len(appointments)} rows: {counts(Counter(r['status'] for r in appointments.values()))}. Appointment types: {counts(Counter(r['kind'] for r in appointments.values()))}. Across the {len(rows)} transaction files, {len(shows)} showing requests had these statuses: {counts(Counter(r['status'] for r in shows.values()))}. An approved showing or a scheduled appointment establishes the recorded booking status. Attendance requires separate evidence.","",
          f"**Native expenses.** {len(expenses)} expense rows across {len({r['lead_id'] for r in expenses.values()})} properties total {display_money(sum(amount(r['amount']) for r in expenses.values()))}. Categories: {counts(Counter(r['category'].replace('_',' ') for r in expenses.values()))}. The closing comparison identifies which expenses entered the funded-property report.","",
          "**Recorded price changes.** The full retrade register returned "+str(len(trades))+" rows.","",
          "| Property | Recorded outcome | Original price | Proposed price |","| --- | --- | ---: | ---: |"]
    subjects=read("-document-controls")["subjects"]
    for r in sorted(trades.values(),key=lambda row:row["attemptedOn"]):
        s=subjects[r["leadId"]]
        out.append(report_row(s["street"],r["outcome"],display_money(amount(r["originalPrice"])),display_money(amount(r["proposedPrice"]))))
    return out+["","The retrade register establishes what Leo recorded. A signed amendment establishes the parties, terms and effective date.",""]
