---
owner_role: "Operations"
outcome: "Repeatable local runs with source timestamps and recoverable edits"
kind: "reference"
area: "Systems"
status: "legacy"
tags: ["fhb/reference", "area/systems"]
aliases: ["Original desktop maintenance"]
---

# Operations maintenance

**Desktop archive.** [Cloud editing and recovery](https://github.com/timmymudryak/fhb-operations/blob/main/deployment/oracle/cloud-editors.md) describes the separate hosted path.

| Routine | What actually happens |
| --- | --- |
| Refresh operations | A local runner asks the authorized Leo connection for two read-only datasets, builds the input packets, then executes the six installed n8n reports. |
| Refresh handoffs | Reads notes in the Handoffs inbox and publishes only that register. |
| Draft from playbooks | Starts the local model if needed, processes the chosen note and excerpts, verifies any quoted evidence and publishes a draft. |
| Open n8n | [Launch the editor](../../../outputs/External%20AI%20Tools/Open%20n8n.command). A first visit may ask you to set up a local n8n owner account. The vault actions work independently of the editor login. |
| Run the AI workflow from inside n8n | [Start the local model](../../../outputs/FHB%20Operations%20Studio/Start%20local%20AI.command) first. Use the vault action to load any changed question into the input packet. |

The Leo reader uses the existing Leo connector registered on this Mac. It does not call a chat model or copy a CRM key into n8n. The n8n reports have manual triggers. Operational changes, outreach and posting remain separate actions.

When the live read is unavailable, the capture time stays visible. If the finance totals do not reconcile, or a new workflow run fails, the reports from that batch are held back. The command window identifies the affected step.

Use separate notes for your annotations. If a generated report has been edited, the next refresh saves a copy of the previous text under [recovered report edits](../../../docs/foundation.md#recovered-report-edits) before publishing.

[Workflow exports](../../../n8n) · [Run receipts](../../../docs/foundation.md#run-receipts) · [[Operations desk]]
