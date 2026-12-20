---
owner_role: "Tim and Cris"
outcome: "Trace each business handoff to its source, owner, date and evidence"
kind: "reference"
area: "Operations"
status: "reference"
tags: ["fhb/reference", "area/operations"]
aliases: ["How a lead becomes cash"]
---

# Business inventory map

Open [[Business inventory]] for the dated counts, reconciliations and remaining coverage gaps. Tim requested an inventory before any new tasks or assignments. An exception in this inventory is an observation. Its business impact, existing owner and any work already underway belong in the review before a new task is considered.

## From first inquiry to cash

| Part of the business | What comes in and what goes out | Where ownership and timing come from | Evidence that connects the handoff |
| --- | --- | --- | --- |
| Company and market | Fast Home Buyer and Verified Home Buyer operate under FHB. The brand, advertising channel, provider and state are separate identifiers. | Tim and Cris have 60% and 40% ownership respectively. A business rule carries its effective date and source. | Owner decisions and source records establish which brand, territory and policy apply. [[FHB data dictionary]] |
| Paid and organic intake | An ad, website inquiry, inbound call or referral produces a seller/property record. | The advertising report supplies delivery dates. The original inquiry supplies arrival time. Leo identifies the receiving rep. | Match the external inquiry to a Leo deal using property and contact evidence. Leo's method of entry, such as webhook or manual, answers a different question from campaign attribution. [[Marketing measurement]] |
| Acquisition and qualification | A seller/property record moves through first contact, discovery, qualification and the chosen path. | The current Leo acquisitions assignment, contact time and written contact restrictions identify who owns the handoff and when contact is appropriate. | Use the same deal ID, source, latest substantive conversation and stage history where available. A logged call attempt establishes an attempt. [[Intake and underwriting]] · [[Commitments and contact restrictions]] |
| Underwriting and offer | Property condition, comparable sales, repairs, debt/payoff and seller objectives support a price, exit path and terms. | Tim identifies Cris as the operating owner for underwriting and welcome calls. Leo carries file-specific underwriter assignments. | Connect the dated comps and underwriting decision to the offer actually delivered. Cash, Concierge/novation and decline decisions have different outcomes. [[Intake and underwriting]] |
| Signing, amendments and retrades | An offer becomes a signed acquisition agreement. Later agreements can change parties, dates, economics or obligations. | The counterparties, signatures and dates on each executed instrument control. The acquisitions and transaction owners come from the specific file. | Identify the seller-side agreement and each resale or assignment leg separately. An uploaded file, CRM stage or text proposal alone does not establish execution. [[Signed deal to closing]] |
| Welcome and transaction setup | The signed agreement opens the post-contract file, welcome conversation, sale plan and closing checklist. | Cris handles welcome calls. Leo records the dispositions rep and transaction coordinator separately. Confirm the buyer, title and agent identities in that file. | Join the signed contract, checklist, scheduled events and assigned roles to the same deal ID. A checklist item needs dated completion evidence. [[Signed deal to closing]] |
| Property preparation and listing | Photo access, CMA and listing documents support a market-ready property. | The file shows the coordinator, outside agent, requested items, confirmed appointment and timestamp. | Distinguish needed, scheduled and received photos or CMA. A signed listing document, photo delivery and live listing establish different milestones. [[Disposition readiness]] |
| Buyers, showings and offers | The buyer directory and listing generate inquiries, access requests, offers and counteroffers. | The contacts table identifies the outside party. The source conversation or showing record supplies the accepted terms or access status. | A property ID, buyer identity and timestamp tie the bid to its file. FHB's marketing omits ARV, repair estimates and asking price. A seller or buyer restriction needs a current source. [[Disposition readiness]] |
| Title, escrow and conditions | Executed terms and the title file establish EMD, outstanding liens, payoff, releases, approvals and signing. | The named title officer, lender, agent or signer can hold a dependency while the Leo coordinator owns the FHB follow-up. | A title receipt, clearance, written payoff or signed extension proves the corresponding milestone. Use the affected property and account, and distinguish internal check times from contractual dates. [[Title conditions and signature checks]] |
| Settlement and cash | Signed closing documents and the settlement statement lead to disbursement and bank activity. | Title supplies the final statement and funding notice. The bank supplies the posting date and account. | Join the Leo deal to its closing control, settlement evidence and one or more bank rows. Deposits, fees, reimbursements and returned advances can have different treatment. [[Closing and cash]] |
| Books, compensation and distributions | Bank and card activity divides into economic components, categories, compensation, profit and owner distributions. | Bookkeeping uses the bank and reporting cutoff. Ownership, actual payment and an agreement determine the relevant allocation. | Reconcile source rows to ledger components and QuickBooks for the same period. Keep Tim and Cris distributions below profit and separated by owner. A forecast has its own assumptions and date. [[Month-end reconciliation]] |

## Supporting operations

| Function | Evidence and boundary |
| --- | --- |
| Existing tasks and commitments | A Leo task has its own ID, origin, assignees and due date. A separate owner decision can be supported by contracts or messages. The inventory counts the existing queue and explains overlaps. [[Tasks and handoffs]] · [[Owner decisions]] |
| Staff, access and responsibility | Leo's assignable roster, a file's roles, the Nucleus joined roster and pending invitations answer different questions. Historic staff names and outside agents retain their original context. [[Who owns what]] · [[Rep setup and access verification]] |
| Training and quality | The Nucleus curriculum records assignments, submissions, quiz results and manager approvals. Original recordings and training resources support review. Leo call grading uses the script and route in effect at the time. [[Training handoffs]] · [[Nucleus knowledge library]] |
| Communication and exceptions | Slack holds discussion. Leo holds deal activity. Gmail, signed documents and title or bank records can supply evidence missing from the CRM. A direct owner correction is attributed to the owner without rewriting the earlier source. [[Signed deal handoff report]] |
| Vendors and recurring costs | The service agreement or invoice establishes provider, price and coverage period. Bank charges establish payment. A recurring merchant name alone cannot establish a contractual obligation. [[FHB data dictionary]] · [[Finance and closing controls]] |
| Procedures and system ownership | Base44 Nucleus carries the retained SOPs, versions, onboarding and operator functions. Drive provides comparison copies. Obsidian, n8n and the private GitHub repository hold the working documentation, reports and recovery history. [[Nucleus source reconciliation]] · [[Where to find the original]] |
| Integration and recovery | Leo is the current CRM, task and transaction system. Tim retired Monday, Quo and PandaDoc. Their historical identifiers can still explain a migrated record. Current sender destinations, publication connections, team access and recovery checks each have their own evidence. [[Operations maintenance]] · [[Source coverage and freshness]] |

## Reading disagreements

Record the business question, source system, record ID, date type and coverage before interpreting a discrepancy. Keep the CRM assignment, the person being waited on, the person authorized to decide, and the person who recorded a review distinct. Preserve the reason and date when an owner changes an instruction. Use the original document or posted transaction when the question concerns signing or cash.

[[Operations desk]] · [[Business inventory]] · [[FHB data dictionary]]
