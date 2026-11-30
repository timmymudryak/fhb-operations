"""Render the evidence from an inventory capture without contacting any business system."""
import argparse
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
from zoneinfo import ZoneInfo


def pt(stamp):
    return datetime.fromisoformat(stamp.replace("Z","+00:00")).astimezone(ZoneInfo("America/Los_Angeles")).strftime("%b %d, %Y %I:%M %p PT")


def render(base):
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
    return "<!-- fhb-inventory "+base.stem+" -->\n"+"\n".join(lines)+"\n"


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture",type=Path)
    args=parser.parse_args()
    print(render(args.capture),end="")
