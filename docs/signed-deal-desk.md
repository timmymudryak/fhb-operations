# Signed deal desk

Open **Signed deal handoff report** in Obsidian, or open **Signed deal desk** from Nucleus. Each reviewed property has one accountable person, a concrete next action, a follow-up time or event, and the evidence that closes the action. A file can also have a separate decision for the other owner. The owner totals overlap in that case.

## Run a fresh check

Use **Check signed deals.command** in FHB Operations Studio. It checks the open task census and current signed transaction desk, reads the underlying Leo activity on each active file with only the generic reminder, and runs the signed-deal workflow in n8n. The report records its actual Leo capture time. Parked files and files with a specific outstanding task appear separately.

The desktop check **Check signed deals for owner decisions** is scheduled daily at 8 a.m. and 2 p.m. on the current Pacific-time Mac. The Mac and its authorized Leo connector must be available. Each run compares the current terms, assigned people, open tasks, completed tasks, notes, text history, calls, files, appointments, showings and retrades with the last reviewed evidence. A changed case returns to evidence review. The automation reads the changed material, records the supported action and owner, and reruns n8n. Incomplete source reads stay visible for review. The separate hourly GitHub save preserves definitions and approved encrypted inputs.

## Review a changed file

1. Start with the latest dated statement or document on the same property. Verify who said it, what was agreed, whether there is a signature, and which earlier instruction it changes. Check related records such as an upcoming showing or an unfinished task.
2. Give one person the immediate action. Name the outside party separately. If Tim and Cris have genuinely independent decisions, record the second decision with its own checkpoint and completion proof. An owner already assigned as transaction coordinator does not automatically make a routine task an owner intervention.
3. Record the exact source ID and its source timestamp. Use the original case review to trace older evidence. Keep private messages, customer documents and live sign-in links in their source system.
4. Apply the private decision through the signed-deal runner. It checks the property, evidence fingerprint, source record, date, route, required fields and duplicate references before rendering the report. Check the published note and run receipt for the same batch.
5. A new commitment, change of terms, access restriction or safety report takes priority over an old generic reminder. A proposed decision stays conditional until its proof is in the file.

Each reviewed file can have a dated internal evidence recheck. At the first capture after that time the file returns for review even if Leo has received no new activity. The report keeps the last supported owner and action visible and lists the proof to obtain. An immediate concern stays visible when a source read fails. A source change or passed checkpoint requires a fresh review before recording a new decision. Set the next internal recheck separately from a contractual closing date or a promised visit.

A previously reviewed case stays on the desk when its reminder is replaced, its tasks disappear, or it leaves the signed transaction list. The next read checks the current Leo file and shows its stage, task, and assigned person. Release the case after recording the proof that its owner interventions have ended. New active files with generic reminders enter the same review automatically.

## Restore on another computer

Restore the operations studio, its n8n workflows, the vault and encrypted report inputs using [new-computer recovery](recovery.md). A saved capture can reproduce the last verified report. The authorized Leo connection is required for new evidence. Run the fresh check once, confirm its source time in the published report, then attach the twice-daily schedule to the restored project.
