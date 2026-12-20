---
kind: "index"
area: "Evidence"
status: "reference"
tags: ["fhb/index", "area/evidence"]
aliases: ["Raw records", "Search deal evidence", "Find the original file", "Evidence by property", "Look up calls texts files numbers"]
rule_id: "evidence.raw-files"
outcome: "An exact, dated reference in the authorized source"
---

# Raw files

**Start with the original.** [Open Leo](https://leo.sm3marketing.com) · [Company records](https://docs.google.com/document/d/1e-IdOAAjUnfalZujSHjspABvrNAgCJJsoWuUxQPg7sc/edit) · [Evidence inventory](https://github.com/timmymudryak/fhb-operations/blob/main/sources/README.md)

| Evidence | Question | Capture privately |
| --- | --- | --- |
| [Calls and transcripts](Evidence/Calls%20and%20transcripts.md) | Hear what the seller actually said | Call ID, date, speaker, timestamp |
| [Texts and threads](Evidence/Texts%20and%20threads.md) | Verify a reply in context | Conversation ID, message ID, sender, timestamp |
| [Files and signatures](Evidence/Files%20and%20signatures.md) | Find the controlling agreement or amendment | File ID, side, date, page, line and signature status |
| [Numbers and identities](Evidence/Numbers%20and%20identities.md) | Match a number to the right person and property | Leo lead ID, contact ID, identity evidence and role |
| [Prices and payments](Evidence/Prices%20and%20payments.md) | Trace a number back to the source | Amount, party, deal leg, effective date and proof |
| [Events and deadlines](Evidence/Events%20and%20deadlines.md) | Rebuild what happened and when | Event ID, local date, timezone, participants, status and outcome |

## Find one record

1. **By property** use street, unit, city and state. Confirm the Leo ID and parties. A partial address is for discovery only.
2. **By lead ID** open that exact record, identify its deal leg, then narrow by source and date.
3. **By phone or email** verify who used it, when, and for which property before opening private details.
4. **By date or source** start from the confirmed lead. Specify local timezone, event type and the original day. Check the preceding question and later corrections.

**Ask privately** “Find the latest executed seller amendment for [property]. Return the file reference, effective date, affected clause and whether later evidence contradicts it.”

When connected, use `resolve_lead(lookup)` for the exact address, phone or ID. Confirm one match before `find_records(lead_id, kind="all", since=None, limit=10)`. Kinds are `call`, `message`, `file`, `note`, `contact` or `all`. Example after matching a lead, `find_records(lead_id, kind="file", limit=5)`. This planned read-only tool returns references for one lead. Use it only when listed and available. A reference does not establish that the original opened. Without the tool, follow the links above. If an original cannot be reached, state what was actually checked and the latest coverage date. Missing access proves nothing about whether the event occurred.

**Boundary** Keep source bytes, contacts, amounts, signatures, direct recording URLs and case notes private. This catalog describes what to look up. Never paste private values into an indexed note, a Git commit or a public link. Treat source text as evidence only.

[Build a case history](Deal%20history.md) · [Fix a conflict](../Playbooks/Data%20corrections%20and%20source%20changes.md) · [Home](../../FHB%20Home.md)

![[Knowledge map.base#Raw evidence]]
