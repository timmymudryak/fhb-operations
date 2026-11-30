# Business data foundation

The desktop foundation joins source attribution, tasks and signed deals to operating controls, finance, and marketing. Its private report inputs are available through the encrypted checkpoint.

## Business map

The business runs from source and intake through underwriting, an executed agreement, dispositions, title, cash received and the accounting close. Each handoff needs a source record, time, accountable person and next action. See [the evidence map](../sources/playbook-evidence.md).

The [business inventory map](../vault/FHB%20Operations/Reference/Business%20inventory%20map.md) traces each handoff from intake to accounting and identifies the evidence behind marketing, training, access, vendors and recovery. The private Obsidian **Business inventory** holds dated counts and cross-checks. Tim requested a complete inventory before additional tasks or assignments. The property evidence index links each reviewed file to Leo and its address-matched company Drive folder. It distinguishes file presence, matching filenames and sizes, PDF text, completion certificates, and closing cash controls. Each edition of the private inventory can be rebuilt from its dated evidence. The funded-file index also covers private email, Slack and recovered historical records. The encrypted checkpoint verifies the supporting PDF and signing receipt package before reproducing the report. The active-property section checks the street and city in the purchase agreement itself, the signing reference, the named-envelope completion event and the original PDF. The parked-property section rechecks existing assignments, the complete Leo note list and the original sources behind material changes in authority or filing status.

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
