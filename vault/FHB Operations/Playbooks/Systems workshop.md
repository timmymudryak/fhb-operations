---
owner_role: "Process owner"
outcome: "A tested change with a measurable result"
kind: "playbook"
area: "Team"
status: "legacy"
tags: ["fhb/playbook", "area/team"]
aliases: ["Test a workflow change", "Legacy desktop examples"]
---

# Systems workshop

**Historical desktop instructions.** This is a preserved example, outside the cloud workflow. [Current cloud editing and recovery](https://github.com/timmymudryak/fhb-operations/blob/main/deployment/oracle/cloud-editors.md).

| Tool | Job in this trial | Open it |
| --- | --- | --- |
| Obsidian | Keep the procedure, its owner, and its evidence in one place. | [[Process template]] · [[FHB data dictionary]] |
| n8n | Run a repeatable checklist and inspect the task output. | [Open the local editor](http://127.0.0.1:5783/workflow/FHBOnboarding001) · [Start n8n on this Mac](../../../outputs/External%20AI%20Tools/Open%20n8n.command) · [Onboarding workflow file](../../../outputs/External%20AI%20Tools/Team%20Onboarding.n8n.json) |
| GitHub Copilot | Change the workflow and its test together, then review the difference. | [Open Copilot for the sample project](../../../outputs/External%20AI%20Tools/Open%20GitHub%20Copilot.command) |

[Open this vault with GitHub Copilot](../../../outputs/External%20AI%20Tools/Open%20playbook%20with%20Copilot.command). Its Obsidian skills can work with these notes and the operating library after GitHub sign-in.

## Working systems

Open [[Operations desk]] for the operating workflows. [[Using the local AI desk]] explains how to draft from selected FHB notes on this Mac.

## Try the onboarding example

Two fictional hires start December 7, 2026. One already completed the access review. One needs a trainer. The baseline produces **five draft tasks**. Compare any revision to that baseline.

**Change to try:** Add a manager check-in five weekdays after each start date. Skip it when already complete. Both sample hires should gain a December 14 check-in and the missing trainer should still be visible.

[Example checklist](../../../outputs/External%20AI%20Tools/Team%20Playbook/Team%20onboarding.md) · [Example change request](../../../outputs/External%20AI%20Tools/Team%20Playbook/Try%20a%20process%20change.md)

## Pick the next process

Choose one recurring job and find an example someone completed by hand. Write down its trigger, responsible role, required inputs, and what completion looks like. Test one ordinary case, one missing input and one already-complete case. Before adopting the change, compare time spent, incorrect assignments and duplicate tasks to the manual run.

Save the practice workflow in n8n, then use **Save changes to GitHub** on the operations desk. Open the latest commit to see the saved node change alongside the playbook edit.

## Sources and change history

[Supporting SOPs, knowledge base and chats](https://github.com/timmymudryak/fhb-operations/blob/main/sources/playbook-evidence.md#systems-workshop) · [Workflow](https://github.com/timmymudryak/fhb-operations/blob/main/n8n/onboarding.json) · [Playbook revisions](https://github.com/timmymudryak/fhb-operations/commits/main/vault/FHB%20Operations/Playbooks/Systems%20workshop.md)

[Choose a job](../Reference/Job%20directory.md) · [Home](../../FHB%20Home.md)
