"""Render a dated owner view from the existing task and signed-file evidence."""
from collections import Counter,defaultdict
import re

from intake_exports import by_id
from intake_review import report_row,display_money
from inventory_funded import verify_packet
from transaction_inventory import instant


def term(clauses,pattern):
    for text in clauses:
        match=re.search(pattern,text,re.I)
        if match:return match[1]
    raise ValueError("A provider billing term is absent from the original notice")


def service_terms(read):
    packet=read("-vendor-lifecycle")
    rows=by_id(packet["rows"],"provider")
    billing=read("-operating-costs")["vendorEntries"]
    out=["## Subscription evidence after the move to Leo","",
         "Tim confirmed that Leo handles the former Monday, PandaDoc and Quo work. On November 16 he told Cris that he intended to cancel Monday and Quo. Later provider notices establish the following dated billing facts.","",
         "| Provider | Last charge in the reconciled bank and card records | What the provider confirmed |",
         "| --- | --- | --- |"]
    for provider in ("Monday.com","PandaDoc","Quo"):
        expenses=[r for r in billing if r["vendor"]==provider and r["expense"]>0]
        last=max(expenses,key=lambda r:(r["bookDate"],r["line"]))
        if provider in rows:
            r=rows[provider];clauses=r["clauses"]
            if len(r["plainSha256"])!=64 or not r["url"].startswith("https://mail.google.com/"):
                raise ValueError("Provider message source missing")
            if provider=="Monday.com":
                evidence=(f"Renewal notice dated {r['at'][:10]}. {term(clauses,r'^Name: *(.+)')} {term(clauses,r'^Tier: *(.+)')}, "
                          f"{term(clauses,r'^seats: *([0-9]+)')} seats, {term(clauses,r'charged the amount of: *([$][0-9,.]+)')} before tax. "
                          f"The notice lists {term(clauses,r'Next renewal date: *(.+)')} as the next renewal.")
            else:
                evidence=(f"Cancellation confirmed {r['at'][:10]}. {term(clauses,r'^Quantity: *([0-9]+)')} Business Monthly seats, "
                          f"{term(clauses,r'^([$][0-9,.]+) per month')} per month on the notice, with service through {term(clauses,r'^Expires at: *(.+)')}.")
            evidence+=f" [Provider email]({r['url']})"
        else:
            evidence="The reviewed correspondence establishes cancellation intent and number porting. A provider cancellation confirmation or final invoice has not been located."
        out.append(report_row(provider,last["bookDate"]+" · "+display_money(last["expense"]),evidence))
    return out+["","The book posting date and the provider’s payment date can differ. A renewal date in an email records the schedule as issued. A later account change needs its own receipt.",""]


def owner_summary(read,directory,pt,signed_source="-owner-view"):
    task=read("-task-recheck")
    cutoff=instant(task["ended"])
    overdue={r["id"]:r for r in task["rows"] if not r["completed_at"] and r["due_at"] and instant(r["due_at"])<cutoff}
    outcome=read("-overdue-outcomes")
    sources=read("-overdue-case-sources")
    cases=by_id(outcome["cases"],"lead_id")
    evidence={r["profile"]["id"]:r for r in sources["rows"]}
    saved={}
    for lead,case in cases.items():
        timeline=by_id(evidence[lead]["tasks"],"id")
        for old in case["tasks"]:
            current=overdue[old["id"]]
            if old["id"] in saved or current["lead_id"]!=lead or timeline[old["id"]]["completed_at"] or (
                    current["title"],current["due_at"],sorted(o["name"] for o in current["owners"]))!=(
                    old["title"],old["due_at"],sorted(old["owners"])):
                raise ValueError("A reviewed existing task differs from the full register")
            saved[old["id"]]=lead
    if set(saved)!=set(overdue) or set(cases)!=set(evidence):
        raise ValueError("The latest overdue portfolio was not completely reviewed")
    receipt=read("-overdue-evidence"); verify_packet(directory/receipt["name"],receipt)
    signed=read(signed_source)
    routes=defaultdict(set)
    for r in signed["files"]:
        if r["state"]!="Reviewed" or not r["actions"] or not r["references"]:
            raise ValueError("An owner decision is missing its review evidence")
        for a in r["actions"]:routes[a["route"]].add(r["id"])
    owners=routes["Cris intervention"]|routes["Tim decision"]
    overdue_cris={k for k,r in cases.items() if r["bucket"]=="Cris"}
    overdue_tim={k for k,r in cases.items() if r["bucket"]=="Tim"}
    out=["## Where Tim and Cris actually enter","",
         f"**Signed deals.** The {pt(signed['captured'])} Leo read covered {len(signed['files'])} signed files with only generic reminders. Their dated reviews identify {len(owners)} distinct properties with an owner decision or intervention. Cris appears on {len(routes['Cris intervention'])}, Tim on {len(routes['Tim decision'])}, and {len(routes['Cris intervention']&routes['Tim decision'])} appear in both queues. [[Signed deal handoff report]] carries the latest evidence between full inventory editions.","",
         "| Signed property | Operating owner | Decision or action supported by the evidence |","| --- | --- | --- |"]
    for r in sorted(signed["files"],key=lambda row:(not row["immediate"],row["address"])):
        for a in r["actions"]:
            if a["route"] in ("Tim decision","Cris intervention"):
                out.append(report_row(f"[{r['address']}](https://leo.sm3marketing.com/leads/{r['id']})",a["owner"],a["action"]))
    follow=read("-overdue-followthrough")
    extra=follow["case"]
    if set(follow["overdue"])!=set(saved)|{t["id"] for t in extra["tasks"]} or extra["lead_id"] in cases:
        raise ValueError("The next deadline does not reconcile to the complete overdue register")
    out+=["",f"**Existing overdue tasks.** At {pt(follow['captured'])}, Leo had {follow['open']} open tasks and {len(follow['overdue'])} overdue across {len(cases)+1} properties. All were reviewed. {len(overdue_cris)} overdue properties need Cris and {len(overdue_tim)} directly require Tim. {len(owners&(overdue_cris|overdue_tim))} of those overdue properties also appear in the signed owner group above. The previous read at {pt(task['ended'])} had {len(overdue)} overdue. [[Task ownership and deadlines]]","",
          "| Existing overdue property | Review outcome |","| --- | --- |"]
    for k in sorted(overdue_cris|overdue_tim,key=lambda k:cases[k]["street"]):
        r=cases[k]; basis=r["action"]
        if r.get("brokerSource"):basis+=f" [Broker listing evidence]({r['brokerSource']})"
        out.append(report_row(f"[{r['street']}](https://leo.sm3marketing.com/leads/{k})",basis))
    buckets=Counter(r["bucket"] for r in cases.values())
    out+=["",f"The other overdue properties comprise {buckets['Rep priority']} priority rep conversations, {buckets['Rep queue']} routine rep files, {buckets['Hold']} with a documented contact hold and one awaiting a third party. {extra['street']} came due after the earlier read. {extra['action']} [Attorney correspondence]({follow['source']['email'][0]['url']})","",
          "**Business systems.** The vendor notices identify a Monday CRM renewal and a PandaDoc cancellation. [[Business inventory#Subscription evidence after the move to Leo|Billing evidence]] shows the dates and seats. [[Business inventory#Historical closing board, Leo and the bank|Closing figures]] explains the difference between the CRM and bank-linked contribution.",""]
    return out


def shared_summary(read,pt):
    r=read("-shared-text-evidence")
    if r["unique"]!=r["count"] or len(set(r["leads"]))!=len(r["leads"]):raise ValueError("Shared-text census contains duplicate records")
    detail=by_id(read("-owner-view")["files"],"id")
    if set(r["leads"])!=set(detail):raise ValueError("Shared-text search and signed desk have different scopes")
    out=["## A conversation can cover two properties","",
         f"The complete Leo text register from {pt(r['since'])} through {pt(r['until'])} contained {r['count']} messages. Searching across {len(detail)} signed files returned {len(r['matches'])} texts outside the property where the address or distinctive street reference was found. The search used a civic number and distinctive street term, or a distinctive term inside a conversation already observed on the target property. Unnamed references may remain outside this search.","",
         "| Referenced property | Message date | Where Leo filed it | Message text |","| --- | --- | --- | --- |"]
    subjects=read("-document-controls")["subjects"]
    for m in r["matches"]:
        source=subjects.get(m["source"])
        body=" ".join(m["body"].splitlines())
        out.append(report_row(detail[m["target"]]["address"],pt(m["at"]),source["street"] if source else ("Other Leo file" if m["source"] else "No assigned Leo file"),body))
    out+=["","The signed desk verifies both sides of a confirmed shared conversation. Subsequent replies on that thread prompt a fresh review and retain their actual source property. The review determines the property the reply concerns. A time-stamped showing notice can be superseded by a later declined slot in the native calendar.",""]
    return out
