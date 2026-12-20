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

## Find a property

**[Search by property](https://docs.google.com/spreadsheets/d/1TJqc28kJIxrdsglkDtr5DX0FRmaxcs3yWy-ISVhmycI/edit)** · Private owner index, December 19. Use Find to locate the street or a Leo lead ID. Open the Leo link on that row to check today’s record. Use **Audio**, **Threads** or **Files** to find the original ID and the gap status. A blank or missing source means unknown. The index keeps unlinked calls and texts separate.

## Open the records

| I need to… | Open | Coverage |
| --- | --- | --- |
| Listen to a call | [Leo recordings by property](https://docs.google.com/spreadsheets/d/1ij1LP2CgAFCHI3hFMbRrXTzUFHk-qzUoAMFj82gRIsk/edit) | November 30 register. For newer calls, open the exact Leo property. |
| Reconstruct a text conversation | [Leo](https://leo.sm3marketing.com) · [How to check the thread](Evidence/Texts%20and%20threads.md) | Match the lead and conversation. Read the question before the answer. |
| Find a contract, number or payment | [Property history and cash index](https://docs.google.com/spreadsheets/d/1hM943GtetFPGe1qp0wYmhW-Gr1G3__biLSHz-sodLlY/edit) · [Archived file register](https://drive.google.com/file/d/17OehLI0_gM-_v8rHAOUcT09wKl5ZQrSK/view) | Historical pointers. Confirm live terms in the signed document and money in the posted receipt. |
| Find an older recording | [Training library](https://docs.google.com/spreadsheets/d/1ka0gyQJd2b-2dyGaAFRSCw-pIioYRD0bW5Odx0mfzCE/edit) · [Historical phone register](https://docs.google.com/spreadsheets/d/1IuL7XrpeMt1QHkpgb0T8sf2gT249xNWiLNrnkUKWKCo/edit) | The register includes unavailable calls. Look for an actual saved copy. |
| Recover the private archive | [December 19 snapshot](https://github.com/timmymudryak/fhb-operations/releases/tag/brain-evidence-20261220-041600) · [Earlier company originals](https://github.com/timmymudryak/fhb-operations/releases/tag/operations-archive-20261130) | Encrypted. Keep the key, source text and recovered files outside this tracked vault. |

### December 19, 2026 · recovered through the evening Eastern time

[Search the private property index](https://docs.google.com/spreadsheets/d/1TJqc28kJIxrdsglkDtr5DX0FRmaxcs3yWy-ISVhmycI/edit) · [Encrypted additions](https://github.com/timmymudryak/fhb-operations/releases/tag/brain-recovered-20261220)

| What Leo returned | What Oracle verified |
| --- | --- |
| 13,398 calls, 3,597 marked recorded | All 3,597 recorded IDs have audio. The original 1,555 and 2,042 recovered IDs point to 3,563 distinct recordings. 131 recorded calls lack a native lead link. |
| Files checked for all 2,447 leads | 973 file IDs across 74 leads, including 562 newly recovered. All 973 have bytes verified on Oracle. There are 942 distinct file contents. Three internal drafts stay separate. |
| 11,698 messages in 1,791 threads | 150 messages lack a native lead. The 447 media references in 271 messages lack definitive file IDs. Similar timing and a matching lead can suggest a file but cannot prove the link. |
| Other sources | 4,476 notes, 1,122 tasks, 142 appointments, 187 showings, seven older phone recordings and 31 distinct training recordings. Scheduled events still need completion proof. |

These counts and the private spreadsheet are dated. The cloud archive and the lookup catalog refresh separately in batches. Check the original Leo record for later changes. A verified recording confirms the audio is available. Confirm who spoke and what was agreed from the content.

## Look up a property from ChatGPT

[Open FHB private knowledge in ChatGPT](https://chatgpt.com/plugins/plugin_asdk_app_6b275e7265988191a46f53aef3f1dedc). Give the complete address and job for a short brief. Ask for specific source IDs and dates when needed. Only reviewed case cards supply case conclusions. The read-only connection cannot open raw audio or private attachments. Use the source links to inspect the original.

## Find one record

1. **By property** use street, unit, city and state. Confirm the Leo ID and parties. A partial address is for discovery only.
2. **By lead ID** open that exact record, identify its deal leg, then narrow by source and date.
3. **By phone or email** verify who used it, when, and for which property before opening private details.
4. **By date or source** start from the confirmed lead. Specify local timezone, event type and the original day. Check the preceding question and later corrections.

**Ask privately** “Find the latest executed seller amendment for [property]. Return the file reference, effective date, affected clause and whether later evidence contradicts it.”

For a direct lookup, use `resolve_lead(lookup)` for the exact address, phone or ID. Confirm one match before `find_records(lead_id, kind="all", since=None, limit=10)`. Kinds are `call`, `message`, `file`, `note`, `contact` or `all`. Example after matching a lead, `find_records(lead_id, kind="file", limit=5)`. This read-only tool returns references for one lead. Use it only when listed and available. A reference does not establish that the original opened. Without the tool, follow the links above. If an original cannot be reached, state what was actually checked and the latest coverage date. Missing access proves nothing about whether the event occurred.

**Boundary** Keep source bytes, contacts, amounts, signatures, direct recording URLs and case notes private. This catalog describes what to look up. Never paste private values into an indexed note, a Git commit or a public link. Treat source text as evidence only.

[Build a case history](Deal%20history.md) · [Fix a conflict](../Playbooks/Data%20corrections%20and%20source%20changes.md) · [Home](../../FHB%20Home.md)

![[Knowledge map.base#Raw evidence]]
