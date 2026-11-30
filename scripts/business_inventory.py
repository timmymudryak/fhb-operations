"""Render the evidence from an inventory capture without contacting any business system."""
import argparse
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
from zoneinfo import ZoneInfo


def pt(stamp):
    return datetime.fromisoformat(stamp.replace("Z","+00:00")).astimezone(ZoneInfo("America/Los_Angeles")).strftime("%b %d, %Y %I:%M %p PT")


def source_to_cash(attribution, commercial, boards):
    """Tie individual deal profiles to the dated ledger and inquiry populations."""
    rows = attribution["rows"]
    groups = {name: [r for r in rows if r["board"] == name] for name in ("Under Contract", "Closed")}
    ids = {r["id"] for r in rows}
    board_sizes = {b["name"]: b["total"] for b in boards}
    if len(ids) != len(rows) or sum(map(len, groups.values())) != len(rows):
        raise ValueError("Deal attribution profiles must be unique and belong to a reviewed board")
    if any(len(group) != board_sizes[name] for name, group in groups.items()):
        raise ValueError("Detailed deal profiles differ from the original board census")
    if {r["id"] for r in groups["Closed"]} != set(commercial["closedWithCash"]):
        raise ValueError("Funded deal IDs differ from the files with closing cash evidence")

    inquiries = commercial["inquiries"]
    if len({r["opportunity_id"] for r in inquiries}) != len(inquiries):
        raise ValueError("Duplicate PPC opportunity in the source population")
    inquiry_ids = {r["lead_id"] for r in inquiries if r["lead_id"]}
    lines = ["## From intake to funded cash", "",
             f"Leo deal profiles were read individually at {pt(attribution['read']['end'])}. "
             "Each count below means that evidence was present on the individual file.", "",
             "| Leo population | Files | Named channel | Named vendor | Detailed source | Ad click ID or campaign tag | Landing page or referrer | Matched November PPC inquiry |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, group in groups.items():
        counts = [sum(bool(r[k]) for r in group) for k in ("channel", "vendor", "source", "tracking", "landing")]
        matched = sum(r["id"] in inquiry_ids for r in group)
        cells = [name, len(group), *counts, matched]
        lines.append("| " + " | ".join(map(str, cells)) + " |")

    pairs = sorted({(r["channel"], r["vendor"]) for r in rows if r["channel"] and r["vendor"]})
    named_sources = sorted({r["source"] for r in rows if r["source"]})
    lines += ["", "Named channel and vendor combinations observed: " + ", ".join(f"{a} / {b}" for a,b in pairs) +
              ". Detailed source labels observed: " + (", ".join(named_sources) or "none") + ".",
              "", f"All {len(groups['Closed'])} closed deal IDs also occur in the saved cash controls. "
              "A broad Google Ads label cannot apportion historical funded fees between Search and YouTube.",
              "", f"The November 1–27 PPC review contains {len(inquiries)} eligible external opportunity IDs. "
              f"{len(inquiry_ids)} distinct Leo IDs appear in that review. The last column compares those exact IDs. "
              "Its date range and eligibility rules limit what this comparison establishes about earlier intake.",
              "", "| Leo population | Acquisitions contact | Dispositions contact | Transaction coordinator | Underwriter | Contract date entered | Closing date entered |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, group in groups.items():
        role_counts = [sum(bool(r[k]) for r in group) for k in ("acq", "dispo", "tc", "underwriter", "contractDate", "closingDate")]
        lines.append("| " + " | ".join(map(str, [name, *role_counts])) + " |")
    return lines + ["", "These are fields on the deal. A populated closing date may be a target. "
                    "Current ownership of an individual decision comes from its dated handoff. [[Signed deal handoff report]]", ""]


def vendor_coverage(commercial):
    categories = commercial["categories"]
    overall = commercial["overall"]
    if sum(row["entries"] for row in categories) != overall["entries"]:
        raise ValueError("Booked expense categories differ from the counterparty index")
    lines = ["## Vendors, compensation and service periods", "",
             f"The dated ledger links {overall['entries']} expense components to {overall['counterparties']} distinct counterparties across the categories below. "
             "One counterparty can appear in more than one category. Dates refer to booked activity.", "",
             "| Category | Components | Distinct counterparties | First booked | Last booked | Months with entries |",
             "| --- | ---: | ---: | --- | --- | ---: |"]
    for r in categories:
        lines.append(f"| {r['category']} | {r['entries']} | {r['counterparties']} | {r['first']} | {r['last']} | {r['months']} |")
    lines += ["", "| Billing record | Document date | Documented service period |", "| --- | --- | --- |"]
    for r in commercial["billing"]:
        window = f"{r['service_start']} through {r['service_end']}" if r['service_start'] and r['service_end'] else "Service period unspecified"
        lines.append(f"| {r['issuer']} · {r['record_type']} | {r['source_date']} | {window} |")
    terms = ", ".join(f"{r['name']} ({r['source_date']})" for r in commercial["terms"])
    return lines + ["", "The saved compensation records cover " + terms + ".",
                    "", "Payments and historic invoices establish a dated charge or service window. "
                    "Active subscriptions, current seat holders, renewal dates and cancellation rights need separate evidence.", ""]


def render(base, edition=1):
    if edition not in range(1,14):
        raise ValueError("Unknown business inventory edition")
    root=base.parent
    def read(part):
        return json.loads((root/(base.stem+part+".json")).read_text())
    live,cross,foundation=read(""),read("-crosschecks"),read("-foundation")
    leo=live["leo"]; census=leo["rowCensus"];boards=leo["boards"]; cash=cross["closedToCash"]
    audited=foundation["nucleusAudit"]
    canceled=sum(s["count"] for b in boards if b["name"]=="Canceled & Stuck" for s in b["stages"] if s["name"].lower() in ("cancelled","canceled"))
    checks=cross["activeLeadsMissingAcquisitions"]
    finance=live["finance"];book=foundation["bookkeeping"];sources=foundation["foundationCounts"]
    active=census["total"]-census["archived"];tasks=leo["tasks"];contacts=leo["contacts"];signed=leo["signed"];desk=foundation["signedDesk"]
    if any(sum(s["count"] for s in b["stages"])!=b["total"] or census["byBoard"].get(b["name"])!=b["total"] for b in boards) or sum(b["total"] for b in boards)!=active:
        raise ValueError("The live list and board report do not reconcile.")
    if sum(contacts["kinds"].values())!=contacts["count"] or sum(tasks["byOrigin"].values())!=tasks["open"]:
        raise ValueError("Contact or task populations differ.")
    if Decimal(finance["net"])-Decimal(book["workingChangeAmount"])!=Decimal(book["workingNet"]):
        raise ValueError("The recorded accounting bridge does not reconcile.")
    lines=["# Business inventory","",f"Leo boards read {pt(leo['boardRead'])}. The list scans ended {pt(leo['pages']['contacts']['checked'])} for contacts and {pt(leo['pages']['leads']['checked'])} for leads. Other sources have their own dates below.","",
           "Tim’s direction is inventory first. This is a read-only account of existing records, assignments and handoffs. A blank field, generic reminder or historical gap is recorded here for interpretation.","",
           "[[Business inventory map]] traces the whole business from inquiry through cash and the accounting close. [[FHB data dictionary]] defines the fields, source, timing and responsible role.","",
           "## What reconciles end to end","",
           f"- **Lead and property census.** {census['total']:,} unique Leo records include {census['archived']} archived record. The other {active:,} agree with all {len(boards)} boards by name and count. The full scans followed {leo['pages']['leads']['pages']} lead pages and {leo['pages']['contacts']['pages']} contact pages. A second read caught changes made during pagination.",
           f"- **Contract through closing.** The under-contract board has {signed['active']} files. The transaction desk includes those and {signed['parked']} stuck or memorandum files, giving {signed['desk']} total. The canceled/stuck board also holds {canceled} canceled files outside that desk. The signed-deal review verified {desk['reviewed']} of {desk['files']} monitored files at {pt(desk['readAt'])}.",
           f"- **Closed file through cash.** All {cash['matchedIds']} current Closed & Funded Leo IDs matched the saved closing controls. All {cash['matchedWithCashLink']} have a cash link, with {cash['linkedCashEdges']} links in total. This verifies the join. Evidence supporting recognition varies by file and can include owner confirmation. [[Finance and closing controls]]",
           f"- **Books through the verified cutoff.** A fresh QuickBooks report for Fast Home Buyer, January 1 through November 23, returned net income of ${Decimal(finance['net']):,.2f}. The working books carry a separate ${Decimal(book['workingChangeAmount']):,.2f} compensation adjustment on November 27 and net income of ${Decimal(book['workingNet']):,.2f}. Full bank and card reconciliation runs through November 23. The later adjustment is limited to the documented payments.","",
           "## Lead sources, boards and people","",
           "| Board | Side | Files | Configured stages |","| --- | --- | ---: | ---: |"]
    for b in boards:lines.append(f"| {b['name']} | {b['side'].capitalize()} | {b['total']:,} | {len(b['stages'])} |")
    methods=", ".join(f"{n:,} {k.replace('_',' ')}" for k,n in sorted(census["methodOfEntry"].items(),key=lambda p:-p[1]))
    m=leo["marketing"]
    lines+=["",f"**Lead creation method.** The full list records {methods}. Manual creation can include imports. Marketing attribution is a separate field family.",
            "",f"**Acquisition reporting.** Leo reported {sum(r['leads'] for r in m['bySource'])} November 1–29 leads under its real-time attribution setting. "+" · ".join(f"{r['source']} {r['leads']}" for r in m["bySource"])+". A report labeled “No source” may still carry a vendor. Earlier PPC inquiry matching covered its own November 1–27 eligible population. [[Marketing source and spend]]","",
            "**Assigned roles.** Leo returned "+str(len(leo["roster"]))+" active, assignable people. These are system permissions and assignments. The operating role on a specific file comes from its record.","",
            "| Leo display name | Configured roles |","| --- | --- |"]
    for u in leo["roster"]:lines.append("| "+u["name"]+" | "+(", ".join(role.replace("_"," ") for role in u["roles"]) or "No role label returned")+" |")
    lines+=["","Cris is the operating owner for underwriting and welcome calls per Tim. Tim also has the underwriter role in Leo. Roman Yarmolyuk is named in the earlier acquisitions material and does not appear on this active roster. Membership alone cannot establish a staffing change. Ben Strok and outside agent Ben Dings are different people.","",
            f"**Property and assignment evidence.** {sum(census['addressMissing'].values())} on-board records lack a street address in the summary. "+" · ".join(f"{k} {n}" for k,n in census["addressMissing"].items())+f". {checks['count']} Active Leads have a blank acquisitions assignment. The individual records show other operating roles on {checks['withOtherOperationalRoles']} and no named operating role on {checks['withoutAnyOtherNamedOpsRole']}.","",
            "## Communications, transaction support and contact inventory","",
            f"**Existing tasks.** {tasks['open']} open, {tasks['overdue']} overdue at the read, {tasks['ownerMissing']} without an owner and {tasks['undated']} undated. "+" · ".join(f"{k} {v}" for k,v in tasks["byOrigin"].items())+f". The generic wording occurs on {tasks['exactGeneric']} tasks across the open queue. The {desk['files']} monitored signed files answer a narrower question. [[Signed deal handoff report]]",
            "",f"**Dispositions directory.** {contacts['count']:,} distinct contacts. "+", ".join(f"{k} {n:,}" for k,n in sorted(contacts["kinds"].items(),key=lambda pair:-pair[1]))+". Seller records live on the deal side. The list omits telephone numbers present on individual profiles. Three of four profiles sampled from rows with blank summary contact methods had a stored phone. Contactability across the whole directory is unverified.",
            "",f"**Exit and checklist coverage.** The current under-contract group contains "+", ".join(f"{n} {k}" for k,n in signed["activeTypes"].items())+". Configured checklist line counts by deal type are "+", ".join(f"{r['name']} {r['items']}" for r in signed["checklists"])+". These are template counts. Completed items on an individual file have their own evidence.",
            "","**Internal communication.** Tim’s active internal Slack memberships visible in the connected workspace were "+", ".join("#"+n for n in live["slack"]["names"])+". This covers Tim’s memberships. Messages, other members’ private channels and external conversations are separate sources.","",
            "## Training, procedures and systems",""]
    n=foundation["nucleusEntities"];states=foundation["sopStates"]
    lines += [f"The retained Nucleus data has {n['Document']} procedures ({states['Live']} live, {states['Draft']} draft, {states['Archived']} archived), {n['ScriptSection']} script sections and {n['Snippet']} snippets. Thirty-five historical snippets have missing parents. The latest verified Drive backup matched {audited['driveMatched']} of {audited['driveFiles']} procedure files. The comparison covered {audited['tables']} production tables and {audited['source_rows']:,} records. [[Nucleus source reconciliation]]","",
              f"The training data contains {n['RepOnboarding']} rep onboarding record, {n['OnboardingAssignment']} assignments, {n['OnboardingProgress']} progress records, {n['QuizAttempt']} quiz attempts and {n['RecordedCall']} recording references. {audited['joined_accounts']} Nucleus users have joined. {audited['source_invitations']} original invitation entries lack a join date. The {len(leo['roster'])}-person Leo roster is a separate access population. [[Training handoffs]]","",
              f"Obsidian and n8n preserve {desk['reviews']} dated signed-file reviews and {desk['checkpoints']} recorded checkpoint changes for {desk['history']} properties. Original SOPs, working edits, report inputs and approved recordings have distinct recovery paths. Private GitHub recovery has been exercised on a separate machine. Base44 still serves production. The independent Ads inbox had {sum(foundation['adsInbox'].values())} production submissions at this inventory. [[Signed deal handoff report#Decision history by property|Signed decision history]]","",
              "## Coverage by source","",
              f"The dated foundation has {sources['definitions']} definitions, {sources['field_inventory']} observed fields and {sources['sources']} source entries. It includes {sources['details']} detailed property files, {sources['comps']} comparable-sale records and {sources['events']:,} events. The finance foundation contains {sources['bank_files']} bank source files, {sources['bank_rows']:,} rows and {sources['ledger_components']:,} accounting components. [[Source coverage and freshness]]","",
              "| Saved source | Records | Read time (Pacific) |","| --- | ---: | --- |"]
    for row in foundation["foundationCollections"]:lines.append(f"| {row['name']} | {row['records']:,} | {pt(row['to'])} |")
    lines+=["","## Where coverage ends","",
            "- The current board counts are complete for the recorded read. Earlier assignments, stage changes, contact permissions and the identity of the original actor can be missing from imported histories.",
            "- Full signing-envelope coverage has not been established. An uploaded copy, a buyer signature, a seller signature and a complete executed package are different events. Title and lender evidence are file-specific.",
            "- The dated event index has 84 calls, 71 messages and two tasks without a deal link. Some events can belong to a contact or the wider operation. Their count alone does not establish a broken record.",
            "- Marketing delivery, a website inquiry, a Leo lead and a closed-and-funded fee use different IDs, dates and rules. The entire acquisition-to-cash attribution chain has not been reconciled for every incoming source.",
            "- Actual vendor charges, compensation terms and four billing documents are represented in the foundation. A complete current list of vendor contracts, renewal terms and access grants is still unverified.",
            "- The last fully reconciled finance date and the latest signed-deal read are different. Property inspections, title files, current bank balances and unsigned changes cannot be inferred from this inventory.",
            "- Hosted recovery verified the replacement against saved data. The public production host, live external writers, team enrollment and each remaining production connection still have distinct acceptance evidence.","",
            "[[Business inventory map]] · [[Operations desk]] · [[Nucleus source reconciliation]]"]
    header = f"<!-- fhb-inventory {base.stem} -->\n"
    if edition >= 2:
        commercial = read("-commercial")
        at = lines.index("## Communications, transaction support and contact inventory")
        lines[at:at] = source_to_cash(read("-attribution"), commercial, boards)
        at = lines.index("## Coverage by source")
        lines[at:at] = vendor_coverage(commercial)
        header += f"<!-- inventory-edition {edition} -->\n"
    if edition >= 3:
        from inventory_contracts import sections
        links = read("-file-links") if edition >= 4 else None
        funded_links = None
        if edition >= 4:
            from inventory_funded import review
            from inventory_workflows import sections as workflow_sections
            source_lines, funded_links = review(read, base.parent, pt)
            intake, reminders = workflow_sections(read("-setup"), pt)
            at = lines.index("## From intake to funded cash")
            lines[at:at] = intake
            at = lines.index("## Training, procedures and systems")
            lines[at:at] = reminders
        coverage, index = sections(read("-documents"), read("-document-layout"), read("-drive"),
                                   read("-document-controls"), boards, pt, links, funded_links)
        if edition >= 4:
            coverage += source_lines
        at = lines.index("## Training, procedures and systems")
        lines[at:at] = coverage
        lines[-1:-1] = index
    if edition >= 5:
        from agreement_receipts import sections as agreement_sections
        from parked_inventory import sections as parked_sections
        at=lines.index("## Training, procedures and systems")
        lines[at:at]=agreement_sections(read,base.parent,pt)+parked_sections(read,base,pt)
        old=next(i for i,line in enumerate(lines) if line.startswith("- Full signing-envelope coverage"))
        lines[old]="- The active agreement certificates and visible native Signed register have been matched to their properties. Older, outside and resale envelopes, later amendments, signer authority and county recording still have file-specific coverage."
    if edition >= 6:
        from canceled_inventory import sections as canceled_sections
        from funded_cash import sections as bank_sections
        at = lines.index("## Training, procedures and systems")
        lines[at:at] = canceled_sections(read, base.parent, pt) + bank_sections(read, pt)
    if edition >= 7:
        from intake_review import sections as intake_sections
        from inventory_delivery import routing, training
        at = lines.index("## From intake to funded cash")
        lines[at:at] = intake_sections(read, base.parent, pt)
        at = lines.index("## Training, procedures and systems")
        lines[at:at] = routing(read, pt) + training(read, pt)
    if edition >= 8:
        from operating_costs import sections as cost_sections
        from portfolio_summary import sections as portfolio_sections
        at = lines.index("## What reconciles end to end")
        lines[at:at] = portfolio_sections(read, pt, read("-reopened-history") if edition >= 9 else None)
        at = lines.index("## Vendors, compensation and service periods")
        lines[at:at] = cost_sections(read, base.parent, pt)
        pos = next(i for i, text in enumerate(lines) if text.startswith("**Dispositions directory.**"))
        lines[pos] = "**Dispositions directory.** The profile census and full breakdown by contact kind are in [[Leo portfolio inventory]]."
        pos = next(i for i, text in enumerate(lines) if text.startswith("The rows below identify bank receipts"))
        lines[pos] = "The rows below identify the original deposits and the fee classification for each property. The encrypted checkpoint retains the original bank and card row fields and verifies their fingerprints at recovery."
    if edition >= 9:
        from closing_bridge import sections as closing_history
        from migration_sources import sections as original_intake
        from transaction_inventory import task_sections, deal_sections
        at = lines.index("## What the complete Leo profiles show")
        lines[at:at] = task_sections(read,pt) + closing_history(read,pt) + deal_sections(read,pt) + original_intake(read,base.parent,pt)
    if edition >= 10:
        from owner_inventory import owner_summary, service_terms, shared_summary
        from property_identity import sections as property_identities
        at = next(i for i,line in enumerate(lines) if line.startswith("## "))
        source = "-owner-midday" if edition >= 12 else "-owner-view"
        lines[at:at] = owner_summary(read,base.parent,pt,source) + service_terms(read) + shared_summary(read,pt)
        at = lines.index("## Why historical losses still appear on active files")
        lines[at:at] = property_identities(read,base.parent)
    if edition >= 11:
        from property_identity import overlap
        at = lines.index("## Why historical losses still appear on active files")
        lines[at:at] = overlap(read,base.parent)
    if edition >= 13:
        from funded_sources import build, total
        from intake_review import display_money
        _, _, funded_rows = build(read, base.parent)
        supported = [r for r in funded_rows if r["group"] != "Unverified source"]
        at = next(i for i, line in enumerate(lines) if line.startswith("## "))
        lines[at:at] = [f"[[Funded deal sources]] traces {len(funded_rows)} funded properties from intake to bank receipt. "
                        f"Source evidence supports {len(supported)} properties with {display_money(total(supported, 'revenues'))} in gross fees.", ""]
        at = lines.index("## Which inquiries can be traced to these properties") + 2
        lines[at:at] = ["This first comparison used only the original matched GHL contacts and a single dated campaign. "
                        "[[Funded deal sources]] includes the subsequent investigation of the remaining funded properties and the all-time Google Ads campaign report.", ""]
    return header + "\n".join(lines) + "\n"


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture",type=Path)
    parser.add_argument("--edition", type=int, choices=range(1,14), default=1)
    args=parser.parse_args()
    print(render(args.capture, edition=args.edition),end="")
