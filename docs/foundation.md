# Business data foundation

The desktop foundation joins source attribution, tasks and signed deals to operating controls, finance, and marketing. Its private report inputs are available through the encrypted checkpoint.

## Business map

The business runs from source and intake through underwriting, an executed agreement, dispositions, title, cash received and the accounting close. Each handoff needs a source record, time, accountable person and next action. See [the evidence map](../sources/playbook-evidence.md).

The [business inventory map](../vault/FHB%20Operations/Reference/Business%20inventory%20map.md) traces each handoff from intake to accounting and identifies the evidence behind marketing, training, access, vendors and recovery. The private Obsidian **Business inventory** holds dated counts and cross-checks. Tim requested a complete inventory before additional tasks or assignments. The property evidence index links each reviewed file to Leo and its address-matched company Drive folder. It distinguishes file presence, matching filenames and sizes, PDF text, completion certificates, and closing cash controls. Each edition of the private inventory can be rebuilt from its dated evidence. The funded-file index also covers private email, Slack and recovered historical records. The encrypted checkpoint verifies the supporting PDF and signing receipt package before reproducing the report. The active-property section checks the street and city in the purchase agreement itself, the signing reference, the named-envelope completion event and the original PDF. The parked-property section rechecks existing assignments, the complete Leo note list and the original sources behind material changes in authority or filing status.

The **Leo portfolio inventory** checks all deal and dispositions-contact profiles, repeats both lists, and checks for intervening edits. The private business inventory compares the original GHL opportunity and property records, verifies the sending numbers in actual Leo deliveries, checks existing training links as their assigned users, and ties the recorded costs of software and phone services to statement rows. The original closing transaction rows and the reviewed billing PDFs are retained in encrypted recovery.

## Fields

The dictionary defines 56 concepts, including the authoritative source, owner, timing and evidence needed to verify a change. [Data dictionary](../vault/FHB%20Operations/Reference/FHB%20data%20dictionary.md)

## Sources

The source register distinguishes owner decisions, written agreements, CRM activity, marketing reports, paid receipts and dated research. [Operating evidence](../sources/operating-evidence.md)

## Tasks

The task report distinguishes overdue, ownerless, undated and generic reminders. It reconciles to the captured Leo census. [Task procedure](../vault/FHB%20Operations/Playbooks/Tasks%20and%20handoffs.md)

## Overdue review

The task report matches each overdue task to its reviewed file, task ID, wording, assigned people and due time. A new or changed task returns to case review. Each decision includes the date it was checked. The November 28 capture matched all 33 overdue tasks. Check later events and contact restrictions before acting. [Dated verification](../sources/operating-evidence.md)

## Signed review

The signed-deal review covers assignments, next tasks and case-level recommendations. The recovery copy preserves the dated private detail. [Signed-file procedure](../vault/FHB%20Operations/Playbooks/Signed%20deal%20to%20closing.md)

## Run receipts

Individual run receipts show capture time, source mode and hashes. The GitHub Actions checks show which source revision passed recovery. [Actions history](https://github.com/timmymudryak/fhb-operations/actions)

## Recovered report edits

The local report publisher preserves a copy of manual edits to generated reports before rebuilding them. Those copies stay with the local runtime. Use a separate handoff note for a decision that needs an owner. [Handoff procedure](../vault/FHB%20Operations/Playbooks/Internal%20handoff%20intake.md)

## Rechecking purchase agreement evidence

The private agreement packet contains only the selected property agreements. Each original is identified by its Leo file ID and SHA-256 digest. The checkout and the matching encrypted report inputs are sufficient to reopen them. With Python and pypdfium2 available, run the following against the restored dated inventory. It rereads the actual property clauses and completion certificates, verifies the signer event counts and matches Leo’s completed document IDs and timestamps where available.

```sh
python3 -B scripts/agreement_receipts.py "$FHB_INVENTORY_CAPTURE"
```

## Rechecking cancellations and funded cash

The canceled-file inventory matches each native stage record to its current operating roles, open-task list, note ID, note fingerprint, linked company folder and any external evidence actually reviewed. Its private source references distinguish an internal direction, a written notice, a bilateral settlement and a recorded release. The full company-folder count also accounts for the library, backup and other property folders.

The funded review follows every linked receipt and direct-cost entry back to the original checking or card export. It verifies source file, line number, date and amount in cents and checks for reused rows. The private report reconciles deposits, returned advances, costs withheld at settlement, recognized revenue and separately paid direct costs. The accounting cutoff appears beside the report.

The private restoration drill rebuilds both sections and verifies the digest of each supporting original. To print a saved edition from a restored checkpoint, point the following command to the dated inventory JSON.

```sh
python3 -B scripts/business_inventory.py "$FHB_INVENTORY_CAPTURE" --edition 6
```

## Reading the complete transaction inventory

Edition 13 adds **Funded deal sources** in the private Obsidian reports. It compares each funded property to its original inquiry, dated deal history and bank receipts. Its source and campaign tables count each property once and show which fees still have only a historical label. The encrypted restoration check rebuilds the report from the original exports and the dated source review.

Edition 12 traces the original Carrot opportunity exports into current Leo profiles and checks later decisions on reopened files. It compares the existing task register to the separate open and completed lists. It also compares individual transaction checklists and showings to the dispositions desk, executed agreements and actual deposits. The closing comparison carries each historical board fee into the current Leo closing report and the bank-linked ledger.

Open **Business inventory** in the independent Operations screen. Use the section menu to reach a property table, an original-source comparison or the limits of coverage. The field dictionary and operating playbooks are available to administrators in the same screen. The encrypted report inputs support the same results on a replacement machine.

```sh
python3 -B scripts/business_inventory.py "$FHB_INVENTORY_CAPTURE" --edition 13
```

The first section brings together existing overdue reminders and the signed-file review. It lists the accountable person, the underlying decision, the original evidence and the condition that would close the issue. The private inventory also tracks the last verified billing event for retired vendors.

The private correspondence register is restored at `foundation/evidence/signed-source-links.json`. Each entry records both property IDs, the shared contact and conversation IDs, the two original message IDs, the confirmed message digest and the search start dates. The signed desk verifies both ends and rereads the source conversation before marking the evidence current. The reviewer links to the property where Leo filed the message. A human checks which property each reply concerns before using it in a decision.

The competing campaign records table compares each additional historical opportunity to the original already linked to the same Leo property. Both creation dates and original campaign labels are visible for checking attribution.
