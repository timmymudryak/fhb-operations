# Operations desk

[Open the company records in Google Drive](https://docs.google.com/document/d/1e-IdOAAjUnfalZujSHjspABvrNAgCJJsoWuUxQPg7sc/edit). Find a property, recording, operating decision, original instruction or recovery file from any device.

[Home](../FHB%20Home.md) · [Jobs by role](Reference/Job%20directory.md) · [Raw files](Reference/Raw%20files.md) · [Active rules](Reference/How%20rules%20change.md)

Read the capture date on each report. Private report links below open in the full vault. From GitHub, use the [hosted operations desk](https://github.com/timmymudryak/fhb-operations/blob/main/docs/desk.md), [cloud recovery history](https://github.com/timmymudryak/fhb-operations/actions/workflows/recovery.yml) or the company records above. A successful backup verifies recovery, not a CRM save.

## What needs attention?

| Question | Where to look |
| --- | --- |
| What do we know from first inquiry through cash, and where does the evidence stop? | [[Business inventory]] · [[Business inventory map]] |
| Which deal roles and contact methods are actually on the individual profiles? | [[Leo portfolio inventory]] |
| Which tasks lack owners or deadlines? | [[Task ownership and deadlines]] |
| Which signed files depend on Tim or Cris? | [[Signed deal handoff report]] |
| When does Oracle check Leo fields and where is its last successful run recorded? | [Daily evidence schedule and verification](https://github.com/timmymudryak/fhb-operations/blob/main/deployment/oracle/daily-evidence.md) |
| Which Leo fields and showings were verified, and what evidence is still missing? | [December 2 reconciliation and change register](https://docs.google.com/document/d/1UVo1KmkBQhy4kQ_A1-DE666QRQGN0WfkdTpe3kUBi20/edit) |
| What evidence changed on a signed deal awaiting review? | [[Signed deal evidence drafts]] |
| What decisions are waiting inside the business? | [[Internal handoff register]] |
| What changed in profit, costs, or owner draws? | [[Finance and closing controls]] |
| What did we spend on acquisition, over which period? | [[Marketing source and spend]] |
| Which source is current enough for this decision? | [[Source coverage and freshness]] |
| Which training assignment can move now, and who owns it? | [[Training handoffs]] |
| Where are the complete SOPs, edited versions and scripts? | [[Nucleus knowledge library]] |
| Did the Base44 records, fields and training resources transfer? | [[Nucleus source reconciliation]] |

## Desktop archive

The original local commands, editor addresses and instructions below are retained for recovery. For hosted work start with the [Oracle guide](https://github.com/timmymudryak/fhb-operations/blob/main/deployment/oracle/cloud-editors.md).

[Refresh operations](../../outputs/FHB%20Operations%20Studio/Refresh%20operations.command) · [New internal handoff](../../outputs/FHB%20Operations%20Studio/New%20handoff.command) · [Refresh handoffs](../../outputs/FHB%20Operations%20Studio/Refresh%20handoffs.command) · [Draft from playbooks](../../outputs/FHB%20Operations%20Studio/Draft%20from%20playbooks.command)

**Refresh operations** reads the live Leo open-task queue and transaction desk through the Mac’s existing authorized connection, reads the local finance and marketing foundation, and publishes six reports. A failed Leo read uses the last complete capture if available. Check its time and read mode in the source report. A new run does not update a bank reconciliation or re-evaluate a previously reviewed owner decision.

### Legacy drafting and handoffs

Edit [[AI work request]], run **Draft from playbooks**, and open [[Local AI draft]]. Use [[Using the local AI desk]] for examples. The local model receives only the question and selected excerpts.

For an internal handoff, choose **New internal handoff**, fill in the Obsidian properties, then refresh handoffs. Review the original notes in [[Governance and intake.base#Handoffs]]. The register separates examples and closed work.

### Local n8n editor links

| Workflow | Open the editor |
| --- | --- |
| Task ownership and deadlines | [Open workflow](http://127.0.0.1:5783/workflow/FHBTaskDesk00001) |
| Signed deal handoffs | [Open workflow](http://127.0.0.1:5783/workflow/FHBDealDesk00001) |
| Draft a handoff from changed Leo evidence | [Open workflow](http://127.0.0.1:5783/workflow/FHBSignedDraft01) · [Draft evidence for review](../../outputs/FHB%20Operations%20Studio/Draft%20signed%20deal%20evidence.command) |
| Internal handoff intake | [Open workflow](http://127.0.0.1:5783/workflow/FHBHandoff000001) |
| Closing and finance controls | [Open workflow](http://127.0.0.1:5783/workflow/FHBFinance000001) |
| Marketing source and spend | [Open workflow](http://127.0.0.1:5783/workflow/FHBMarketing0001) |
| Source coverage and freshness | [Open workflow](http://127.0.0.1:5783/workflow/FHBHealth0000001) |
| Local AI drafting | [Open workflow](http://127.0.0.1:5783/workflow/FHBLocalAI000001) |
| Team onboarding example | [Open workflow](http://127.0.0.1:5783/workflow/FHBOnboarding001) |
| Current rep training assignments | [Open workflow](http://127.0.0.1:5783/workflow/FHBTraining00001) · [Refresh from Nucleus](../../outputs/FHB%20Operations%20Studio/Refresh%20training.command) |
| Nucleus export and source checks | [Open workflow](http://127.0.0.1:5783/workflow/FHBSourceAudit01) |

The editor runs on this Mac. The vault actions also work when the editor is closed. Running an individual workflow in the editor uses its latest prepared input packet and saves a rendered note in the local exchange folder. The vault actions prepare inputs, run workflows, verify new output and publish the results here.

[[Morning operations review]] · [[Operations maintenance]] · [[FHB Home]]

### Desktop change history

[Source library](https://github.com/timmymudryak/fhb-operations/tree/main/sources) · [Change history](https://github.com/timmymudryak/fhb-operations/commits/main) · [Encrypted checkpoints](https://github.com/timmymudryak/fhb-operations/releases) · [Save changes to GitHub](../../outputs/FHB%20Operations%20Studio/Save%20changes%20to%20GitHub.command)
