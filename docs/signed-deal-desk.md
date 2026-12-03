# Signed deal desk

Open **Signed deal handoff report** in Obsidian, or open **Signed deal desk** from Nucleus. Each reviewed property has one accountable person, a concrete next action, a follow-up time or event, and the evidence that closes the action. A file can also have a separate decision for the other owner. The owner totals overlap in that case.

## Disposition ownership

Cris Santos handles all seller welcome calls and dispositions. Record the person who can carry out the immediate action separately. A seller may control access, an agent may owe a CMA, and escrow may owe a written payoff. A native role field, generic reminder or urgent flag alone cannot establish that Cris missed a step or that Tim should take it.

For a material issue, the optional `tim_visibility` field can explain why Tim may want to look. The desk shows its existing dated references. Only an explicit choice by Tim enters his decision queue. The automatic verification accepts a first-person commitment in his own original Leo text or note. It checks the staff account, exact dated record and full statement against the current capture. An unverified old Tim assignment reopens for review and stays in decision history. Tim may choose to step in by phone, Slack or any other channel. The current automation can verify qualifying Leo texts and notes. Other evidence may be shown for optional review without asking anyone to enter it again. The system leaves seller contact restrictions intact.

## Decision history

Select **Decision history** on the signed desk or expand a property at the end of the Obsidian handoff. Each dated review preserves the owner, next action, timing, completion evidence and cited source records as they stood then. A later owner correction supersedes the earlier instruction on the active card. The history also shows when a recheck was scheduled or a file left monitoring. A historical owner is counted only in the historical entry. Older reviews can lack an attributed reviewer. The private release retains their original state.

## Run a fresh check

Use **Check signed deals.command** in FHB Operations Studio. It checks the open task census and current signed transaction desk, reads the underlying Leo activity on each active file with only the generic reminder, and runs the signed-deal workflow in n8n. The report records its actual Leo capture time. Parked files and files with a specific outstanding task appear separately.

The desktop check **Check signed deals for owner decisions** is scheduled daily at 8 a.m. and 2 p.m. on the current Pacific-time Mac. The Mac and its authorized Leo connector must be available. Each run compares the current terms, assigned people, open tasks, completed tasks, notes, text history, calls, files, appointments, showings and retrades with the last reviewed evidence. A changed case returns to evidence review. The automation reads the changed material, records the supported action and owner, and reruns n8n. Incomplete source reads stay visible for review. The separate hourly GitHub save preserves definitions and approved encrypted inputs.

## Review a changed file

Select **Tim** or **Cris** on the Nucleus signed desk to see that person’s current interventions. **Owner decisions** counts unique properties, so a deal with two distinct decisions appears once there and once in each owner’s filter. The card shows the source property, owner, action, checkpoint and completion criteria. Expand the evidence for its basis, dated references and escalation condition. **Needs review** holds new, changed, incomplete and overdue-checkpoint files. Their earlier instructions stay labeled while a reviewer resolves the change. These filters use the n8n report from the same run as the Obsidian note. They do not grant a person access to the installation.

The independent Nucleus app also checks the desk on the authorized operations computer. It checks for due work every minute, uses 8 a.m. and 2 p.m. Pacific with daylight saving time, and picks up individual case checkpoints between those runs. The first check after the host wakes catches a missed scheduled time. A failed capture retries in five minutes, an incomplete file in fifteen minutes, and an unresolved immediate file in thirty minutes. The signed desk shows its last capture, next scheduled check and reason. An administrator can choose **Check Leo now**. A separate recovery installation can display the last saved report until a Leo reader is connected there.

1. Start with the latest dated statement or document on the same property. Verify who said it, what was agreed, whether there is a signature, and which earlier instruction it changes. Check related records such as an upcoming showing or an unfinished task.
2. Give one person the immediate action. Name the outside party who controls the next step. If Tim has personally taken a separate decision, record the cited acceptance, its checkpoint and its completion proof. An owner already assigned as transaction coordinator does not automatically make a routine task an owner intervention.
3. Record the exact source ID and its source timestamp. Use the original case review to trace older evidence. Keep private messages, customer documents and live sign-in links in their source system.
4. Apply the private decision through the signed-deal runner. It checks the property, evidence fingerprint, source record, date, route, required fields and duplicate references before rendering the report. Check the published note and run receipt for the same batch.
5. A new commitment, change of terms, access restriction or safety report takes priority over an old generic reminder. A proposed decision stays conditional until its proof is in the file.

On the operations host, the signed-in administrator can open **Review and record a changed handoff**. Select the property and the dated Leo records you checked, then enter the owner, specific action, checkpoint, basis and evidence that would close the issue. A second owner can have a separate decision. An unassigned or previously changed source stays in the review list until a complete capture supports a decision. Saving records the signed-in reviewer and publishes the owner cards and Obsidian note through n8n. Retrying the same submission recovers an interrupted publication. The signed desk can run independently of the finance and marketing reports.

Each reviewed file can have a dated internal evidence recheck. At the first capture after that time the file moves from its active owner queue to evidence review, even if Leo has received no new activity. The note shows who should verify the evidence, each owner’s previous instruction, the due time and the proof to obtain. Immediate concerns remain visible during an overdue recheck or an incomplete read. A source change or passed checkpoint requires a fresh review before recording a new decision. Set the next internal recheck separately from a contractual closing date or a promised visit.

A previously reviewed case stays on the desk when its reminder is replaced, its tasks disappear, or it leaves the signed transaction list. The next read checks the current Leo file and shows its stage, task, and assigned person. Release the case after recording the proof that its owner interventions have ended. New active files with generic reminders enter the same review automatically.

## Drafts for the reviewer

The signed-deal check refreshes **Signed deal evidence drafts** automatically. Use the separate launcher to rerun drafting after a model outage. The handoff report lists the changed fields, record IDs and their original dates. A record that disappears from a listing is labeled “no longer returned.” The reviewer checks the source before deciding what happened.

The draft desk uses up to six excerpts from Leo, prioritizing changed records and references behind the earlier decision. It removes links, phone numbers, email addresses and recognizable access codes before sending the text to the model on this computer. The model selects at most two quotations. The workflow checks them word for word and takes the last reviewed owner, next step, checkpoint and proof directly from the decision record. For a new file it shows “Unconfirmed.” Additional model assertions, unmatched quotes and unfinished responses send the file back to evidence review. Original immediate actions stay visible. The reviewer checks the interpretation, accountable person and deadline against Leo.

Open **Signed deal evidence drafts** in Obsidian or the administrator's Nucleus desk. The draft runner takes no action on a property and makes no changes to the verified queue. Edits to an earlier generated note are preserved in the local recovered report edits folder. The on-demand launcher operates on the last completed capture and prints its time in the report.

Records mentioning personal identifiers, account access or authentication are excluded from the AI excerpts. Review those in their original system as appropriate. When an older handoff has only collection checksums, the workflow identifies individual newly added records only if it can reconstruct and verify the exact prior collection. Otherwise it reports the changed collection.

## Restore on another computer

Restore the operations studio, its n8n workflows, the vault and encrypted report inputs using [new-computer recovery](recovery.md). A saved capture can reproduce the last verified report. The authorized Leo connection is required for new evidence. Run the fresh check once, confirm its source time in the published report, then attach the twice-daily schedule to the restored project.

The existing Mac uses its authorized Leo desktop connection. Another operations host can read the same ten Leo endpoints directly with an FHB key scoped to **read**. Keep the credential in a file owned by the service account and readable only by that account (mode 0600). Set `FHB_LEO_READ_KEY_FILE` to its absolute path in the service environment. The program sends the credential only to the fixed Leo API address, uses GET for every request, and checks every page. Credential errors stop the read and leave the prior capture visible. The GitHub recovery package contains no live Leo credential.

After the first property-by-property pass, the reader checks messages and note edits since the start of that pass and calls placed during it. If a monitored record arrived or changed mid-read, the runner reads the affected property again and checks the changes once more. A file that continues to change stays in the evidence queue for another check. Other source types retain the individual read times within the published capture window.
