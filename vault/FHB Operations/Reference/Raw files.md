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

### December 19, 2026 · snapshot coverage

The expanded recovery package contains 35,776 current record references, including **2,447 lead records**, **13,398 call records**, **11,698 messages in 1,791 threads** and **4,476 notes**. The search catalog derives 1,247 distinct phone lookup keys from available records. A phone can be shared or reassigned. Always verify the matching property.

* Of 3,597 calls marked recorded, 1,555 call IDs have audio in the package. The remaining 2,042 are listed individually in the encrypted recording gap file. Nine audio references duplicate other audio content.
* 411 native file IDs across 36 properties were saved and checked. They represent 389 distinct file contents. File inventories from December 2 and 19 covered 241 leads, including properties with no files returned. Do not assume the rest have none. Three internal draft documents are separate.
* 447 media entries across 271 messages need attachment verification. 162 calls and 150 messages lack a native lead ID. They remain unassigned.
* Also captured are 1,122 task records, 142 appointments, 187 showing records, seven older phone recordings and 31 distinct training recordings. A scheduled event alone does not establish completion.
* Source cutoffs vary by feed. The archive contains original bytes where verified, structured records with temporary links removed, the original identifiers and the unresolved lists. This dated recovery check does not demonstrate live synchronization.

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
