---
owner_role: "Record owner"
outcome: "Definitions, source and timing for each record"
kind: "reference"
area: "Systems"
status: "reference"
tags: ["fhb/reference", "area/systems"]
aliases: ["What does this field mean"]
---

# FHB data dictionary

56 definitions from the November 27 data foundation. Use these to identify the record, its owner, its date and the evidence that supports it.

[Open the searchable foundation](../../../docs/foundation.md#fields) · [[Where to find the original]]

## Company

### Entity and brands

Fast Home Buyer, LLC operates FHB and Verified Home Buyer. VHB identifies the SEO/inbound brand.

- **Find it by** Legal entity and brand
- **Date to use** Effective date of an owner decision
- **Responsible role** Tim and Cris
- **Evidence** Keep the legal entity, brand, advertising channel and vendor in separate fields.

### Ownership and distributions

Tim owns 60% and Cris 40%. Each actual draw belongs to its recorded recipient.

- **Find it by** Owner name plus ledger component
- **Date to use** Distribution transaction date
- **Responsible role** Tim and Cris
- **Evidence** Equity percentages describe ownership. Use explicit allocations to split actual draws.

### Market and geography

A property belongs to its verified street, unit, city, county and state. Ad targeting is a separate geography.

- **Find it by** Lead ID plus exact parcel or address/unit
- **Date to use** Property evidence date and campaign effective date
- **Responsible role** Underwriting and marketing
- **Evidence** Capture unknown locations explicitly. Keep PPC exclusions scoped to PPC.

## Marketing

### Channel, vendor and source

Leo's configured hierarchy classifies acquisition. A source label on a summary can be free text.

- **Find it by** Channel ID → vendor ID → source ID
- **Date to use** Lead arrival and attribution capture
- **Responsible role** Marketing
- **Evidence** Retain missing sub-sources and original intake evidence. The channel-spend endpoint calls its vendor key channel_id.

### Ad spend and budget

An ad-platform charge or invoice measures spend. A bank/card debit establishes payment. A Leo manual entry is a budget input.

- **Find it by** Campaign or vendor plus service month and payment ID
- **Date to use** Service period, invoice date and posted date
- **Responsible role** Marketing and bookkeeping
- **Evidence** Keep billed, paid and budgeted values separate. A blank Leo budget is unknown.

### Inbound origin

The first documented inquiry may carry form, campaign, referrer or consent evidence.

- **Find it by** Lead ID → attribution.received_at and source identifiers
- **Date to use** Original inquiry with offset
- **Responsible role** Marketing
- **Evidence** An import creation date may be later. Preserve any original time and the intake source.

### Channel effectiveness

Compare costs and outcomes for the same cohort, attribution basis, channel and date range.

- **Find it by** Vendor/channel ID and report window
- **Date to use** Activity-date or lead-arrival period
- **Responsible role** Marketing
- **Evidence** An unmatched spend row or missing denominator leaves cost per lead undefined.

### Campaign delivery cost

USD cost attributed by Google Ads to the selected delivery period.

- **Find it by** FHB Ads customer and report dates
- **Date to use** Delivery period in Pacific time
- **Responsible role** Marketing
- **Evidence** Use the native total for the selected period. The November report overlaps the year-to-date report.

### Platform conversions

Conversion credit reported by Google Ads, including fractional attribution.

- **Find it by** Account, report period and displayed campaign name
- **Date to use** Ad reporting window
- **Responsible role** Marketing
- **Evidence** Use campaign attribution only for platform measures. Linking to a specific seller requires evidence of that inquiry.

### Corroborated PPC inquiry

A dated GHL intake opportunity matched to a particular Leo deal by the underlying audit.

- **Find it by** GHL opportunity ID and Leo lead ID
- **Date to use** GHL inquiry creation UTC
- **Responsible role** Marketing and acquisitions
- **Evidence** Preserve unmatched records and consent conflicts. Use the dated grading result when reviewing historical reporting.

## Intake

### Lead and seller

A Leo lead is a deal opportunity for a seller/property. One person may have several leads.

- **Find it by** lead.id → contact_id
- **Date to use** created_at, original arrival and updated_at separately
- **Responsible role** Acquisitions
- **Evidence** Match stable IDs first. Across imports require corroborating phone, email or exact address/unit. Names alone do not establish a match.

### Property and unit

Seller contact details describe a person. The subject address identifies the property under review.

- **Find it by** lead.id plus property_line1 and property_unit
- **Date to use** As observed, then dated corrections
- **Responsible role** Acquisitions and underwriting
- **Evidence** Preserve separate units, repeat opportunities and parcel ambiguities.

### Current assignment

Leo has distinct acquisition, disposition, underwriting and TC ownership slots.

- **Find it by** Lead ID → role-specific user ID
- **Date to use** assigned_at when supplied, plus snapshot time
- **Responsible role** Team lead
- **Evidence** Current assignee, creator, signer and historical performer are separate identities.

### Pipeline position

Current board and stage are a snapshot. Similar stage names exist on different boards.

- **Find it by** stageId → stage.id → board.id
- **Date to use** stage_entered_at when available
- **Responsible role** Record owner
- **Evidence** Use stage ID, especially NEW and OFFER MADE. Read archivedAt separately.

## Communications

### Call attempt

A call log records a dial or received call. It can be manual, automated, answered or unsuccessful.

- **Find it by** call.id → leadId or contactId
- **Date to use** startedAt and answeredAt
- **Responsible role** Recorded actor
- **Evidence** Keep direction, manual logged direction, status and voicemail. A dial is evidence of an attempt.

### Substantive contact

A documented exchange with the intended person establishes contact on the question at hand.

- **Find it by** Event ID and linked lead/contact
- **Date to use** Actual conversation or written reply
- **Responsible role** Acquisitions or TC
- **Evidence** Inspect the exchange for human engagement. An answer timestamp can include voicemail.

### Text message

Leo stores inbound, outbound and integration-logged messages and delivery states.

- **Find it by** message.id → leadId or contactId
- **Date to use** createdAt, then delivery changes if known
- **Responsible role** Sender or automation
- **Evidence** Use status, logged, sentVia and opt-out. An outbound row alone does not establish delivery or a human reply.

### Restrictions

Opt-out, channel limits, holds and seller timing govern further contact.

- **Find it by** Lead/contact ID plus original restriction event
- **Date to use** Effective time of restriction or documented change
- **Responsible role** Record owner
- **Evidence** Preserve STOP and later authorized evidence. A stage move does not remove restrictions.

## Execution

### Appointment

A booking has a scheduled start, owner, and status. A later call can corroborate attendance.

- **Find it by** appointment.id → leadId and userId
- **Date to use** startAt, endAt, createdAt
- **Responsible role** Appointment owner
- **Evidence** Use original offset, reschedules and actual event evidence before marking missed.

### Task

A task records a next action, owner list, due time, origin and completion.

- **Find it by** task.id → lead_id and owners[].user_id
- **Date to use** created_at, due_at, completed_at
- **Responsible role** Task owner
- **Evidence** Distinguish user, bot, stage, drip and API origins. Completion of the task does not prove delivery to a seller.

### Promise

A promise records who agreed to do what for whom, and the actual deadline if stated.

- **Find it by** Lead ID plus message, note or call ID
- **Date to use** Promise time, agreed deadline, fulfillment event
- **Responsible role** Person who made or accepted it
- **Evidence** A reminder or suggestion differs from an agreed promise. Preserve any ambiguous deadline.

### Automated follow-up

An active sequence identifies its trigger, channels and number of steps.

- **Find it by** Drip ID and associated stage or lead
- **Date to use** Configuration read time; event time on an actual send
- **Responsible role** System owner
- **Evidence** An active definition alone does not prove an individual enrollment or successful send.

## Underwriting

### Subject and comparables

The comparison set supplies evidence for the subject's value. Comps belong in the native comps section.

- **Find it by** Lead ID plus comparable property identity
- **Date to use** Sale/listing date and valuation-as-of date
- **Responsible role** Cris, underwriting
- **Evidence** Check address/unit, condition and size. A comp reference with no price is partial evidence.

### ARV, repairs, MAO

ARV is estimated after-repair value. Repair budget and maximum allowable offer are internal underwriting inputs.

- **Find it by** Lead ID and underwriting revision
- **Date to use** Underwriting decision date where evidenced
- **Responsible role** Underwriter
- **Evidence** Preserve the input evidence, the estimate, and the approved limit separately. Blank and zero differ.

### Payoff and liens

Payoff is the documented amount to satisfy a specified debt by a date.

- **Find it by** Lead ID, lender/lien and dated payoff letter
- **Date to use** Letter date and good-through date
- **Responsible role** Title and TC
- **Evidence** Seller estimate, recorded lien balance and current payoff are different. Retain source and expiry.

## Acquisitions

### Delivered offer

An offer is delivered when terms are communicated to the seller.

- **Find it by** Lead ID plus call/message/document event
- **Date to use** Delivery time and any later acceptance time
- **Responsible role** Rep who delivered it
- **Evidence** An internal offer_amount or MAO alone does not establish delivery.

### Call grading

A grade is a review of a specific call under a particular rubric and version.

- **Find it by** Call ID plus review ID and rubric version
- **Date to use** Call time and review time
- **Responsible role** Manager
- **Evidence** Use the actual call, applicable route, script and saved review. Record failed or incomplete reviews separately.

## Contract

### Contract and signature

Use the executed agreement, actual signers and all incorporated amendments to establish terms. Current documents/signatures belong in Leo.

- **Find it by** Lead ID plus file/envelope/version
- **Date to use** Execution, effective date and upload date separately
- **Responsible role** Acquisitions and TC
- **Evidence** File presence, Contract Out and a generic signer alone do not prove complete execution.

### Exit and deal legs

Assignment, novation, double close and retail listing are distinct structures. A double close may link two legs.

- **Find it by** Lead ID, first_leg_id when present, and document IDs
- **Date to use** Execution and each leg's settlement dates
- **Responsible role** Underwriter and TC
- **Evidence** Read the agreement and settlement evidence. Avoid adding both legs as independent economic deals without a defined unit.

### Amendment or retrade

A proposal, an accepted price change, and an executed amendment are distinct states.

- **Find it by** Retrade ID → leadId → signed amendment
- **Date to use** attemptedOn, createdAt, amendment execution
- **Responsible role** Acquisitions or TC
- **Evidence** Check accepted terms against the latest effective signed document.

## Dispositions

### Buyer and professional directory

Leo's Dispo Database contains buyers, agents, title, attorneys and other counterparties.

- **Find it by** contact.id plus contact kind and role per file
- **Date to use** Created/updated dates; relationship as-of
- **Responsible role** Disposition owner
- **Evidence** Do not count the whole directory as buyers. Keep counterparties distinct from staff.

### Photos, CMA and listing

Needed, scheduled, completed, signed listing docs and a live listing describe different events.

- **Find it by** Lead ID plus task, showing, CMA, photo or listing evidence
- **Date to use** Requested, scheduled and delivered dates
- **Responsible role** Disposition owner
- **Evidence** Use the actual CMA/photo packet or listing record to substantiate completion.

### Marketing and bids

Track buyer distribution, offers and chosen terms as separate events. Dispo marketing invites blind best/highest offers.

- **Find it by** Lead ID plus buyer/contact and offer evidence
- **Date to use** Submission, review and acceptance times
- **Responsible role** Dispositions
- **Evidence** Omit ARV, repairs and asking price in external marketing. Internal estimates remain internal.

### Showing

A request, a scheduled visit, a completed showing and feedback are separate states.

- **Find it by** Lead ID plus showing ID
- **Date to use** Requested/scheduled time and actual visit time if available
- **Responsible role** Disposition owner
- **Evidence** A buyer's interest or a calendar booking cannot establish attendance by itself.

## Closing

### Title, escrow and EMD

Track title opening, earnest money required, holder, receipt, applied funds and any refund.

- **Find it by** Lead ID plus title file, escrow reference and bank row
- **Date to use** Due, deposited, applied and refunded dates
- **Responsible role** Transaction coordinator
- **Evidence** Require holder confirmation or posted evidence for payment or release. Track escrow funds apart from income.

### Conditions and holds

Clear-to-close, title clearance, outstanding lien or legal hold and a scheduled closing require their own evidence.

- **Find it by** Lead ID plus title correspondence/instrument
- **Date to use** As-of date, recording date, release date and scheduled closing
- **Responsible role** TC / title contact
- **Evidence** A stage called Memorandum or Lawsuit cannot establish recording or filing. Read the instrument or official receipt.

### Settlement and funding

A final closing statement itemizes the agreed disbursement. Funding requires separate corroboration.

- **Find it by** Lead ID → deal control → source transaction
- **Date to use** Settlement date, wire instruction, posted date
- **Responsible role** TC and bookkeeping
- **Evidence** A scheduled closing, signed package, wire submission and posted receipt can occur on different days.

## Finance

### Bank or card transaction

One source row carries cash direction, source file, row reference and dates.

- **Find it by** row_uid → source_file and source_record
- **Date to use** Transaction date and posting date where available
- **Responsible role** Bookkeeping
- **Evidence** Retain exact cents and statement evidence. Identify transfers, card paydowns and duplicate exports before classifying.

### Economic component

A single transaction can fund several purposes. Use one component per classified economic part.

- **Find it by** component_id → row_uid or supplemental evidence
- **Date to use** Component accounting date and classification evidence
- **Responsible role** Bookkeeping
- **Evidence** Components are additive at their own grain. Summing source-row amounts after joining components double counts split transactions.

### Deal receipt and direct contribution

A deal control links property-level receipts and specifically supported costs to the Leo deal.

- **Find it by** leo_id → control_id → bank row IDs
- **Date to use** Operating close and matched receipt dates
- **Responsible role** Bookkeeping / TC
- **Evidence** Linked cash, gross-up, direct contribution and company profit have different meanings. Unallocated overhead stays at company level.

### Company profit

Recognized revenue less recognized expense for the period on the working P&L basis.

- **Find it by** component_id, accounting period and entity scope
- **Date to use** Ledger component date within declared coverage
- **Responsible role** Bookkeeping
- **Evidence** Recognize a cost once. Preserve the saved basis for reimbursements and netted settlement gross-ups.

### Compensation

Commission owed, payment submitted, settlement pending and cash posted are separate.

- **Find it by** Payee plus compensation component and payment reference
- **Date to use** Pay period, submission and posting dates
- **Responsible role** Bookkeeping
- **Evidence** Match a later debit back to an existing recognized payment. Use the dated update's evidence status.

### Owner distributions and funding

Distributions, owner loans, contributions, advances and company expenses are separate classifications.

- **Find it by** component_id → owner allocation
- **Date to use** Component date plus allocation decision date
- **Responsible role** Tim and Cris
- **Evidence** Show distributions by owner below profit. Keep the verified split of a shared payment.

### QuickBooks posting

QuickBooks is the posting record. A native audit supports the last synchronized cutoff.

- **Find it by** Transaction or journal ID, period and posting receipt
- **Date to use** Posted/accounting date and verified-through date
- **Responsible role** Bookkeeping
- **Evidence** Updating the working ledger does not extend the QuickBooks sync or bank-reconciliation cutoff.

### Vendor cost by month

Classified expense and offsets on existing components, grouped by counterparty and ledger month.

- **Find it by** component_id and row_uid
- **Date to use** Accounting date
- **Responsible role** Bookkeeping
- **Evidence** Open the source row or supplemental reference. Only a contract or invoice can establish the service term.

### Billed service period

The dates an invoice states the purchased service covers.

- **Find it by** Invoice reference and component_id
- **Date to use** Invoice date, service start/end and accounting date
- **Responsible role** Bookkeeping
- **Evidence** Apply the documented balance credit after subtotal and tax. Keep a payment receipt's service period unknown.

## People

### Staff, contractor and outside agent

System access, business role, signing authority and earned historical credit are distinct.

- **Find it by** Leo user ID, role record, or external contact ID
- **Date to use** Effective role interval and observed roster time
- **Responsible role** Management
- **Evidence** Ben Strok is an acquisitions rep; Ben Dings is an outside agent. A generic signature or current assignment cannot award historical credit.

### Performance and targets

A target is a planned outcome; report figures quantify defined events or cohorts.

- **Find it by** Rep ID, metric key, goal scope and period
- **Date to use** Report timezone, attribution and goal month
- **Responsible role** Manager
- **Evidence** Keep individual overrides, company targets and unassigned credit explicit.

### Compensation terms and hiring

A payee, a staff account, ownership and a compensation agreement answer different questions.

- **Find it by** Person or business entity, effective agreement and pay item
- **Date to use** Agreement effective date, pay period and payment date
- **Responsible role** Management and bookkeeping
- **Evidence** The dated register includes the signed October 2 offer and Tim’s October 27 shared-deal rule. Other agreements and the hiring pipeline require their own records.

### Acquisition credit on shared deals

Tim assigned 5% for a substantive documented handoff and 10% for closing.

- **Find it by** Lead, handoff evidence and signed contract
- **Date to use** Oct 27 policy and actual deal milestones
- **Responsible role** Acquisitions and Tim
- **Evidence** Check who completed each role. Tim decides disputed credit from the deal history.

## Systems

### Playbooks and versions

An approved procedure records how to execute work, the exceptions, and evidence needed to close it.

- **Find it by** Process and version; source instructions
- **Date to use** Approval date and superseding decision
- **Responsible role** Workflow owner
- **Evidence** Use current FHB decisions first. Keep original handoffs and retroactive corrections traceable.

### Provenance and data quality

Every imported observation has a source, identity, as-of scope and verification boundary.

- **Find it by** Collection receipt, native ID, source file and row
- **Date to use** Business event, source change and extraction time
- **Responsible role** Data maintainer
- **Evidence** Represent an unknown, an explicit zero, a conflict, a reconstruction and a verified fact separately.

## Vendors

### Provider and scope of work

A marketing vendor, property-service provider and payment recipient can be three different records.

- **Find it by** Dispo contact ID, marketing vendor ID or invoice identifier as appropriate
- **Date to use** Service date, invoice date and payment date
- **Responsible role** Business owner of the service
- **Evidence** Join only with corroborated identity and scope. The Leo marketing-vendor list is specific to acquisition sources.

### Recurring software and operating costs

A recurring charge identifies a payment. The agreement and service owner establish what it buys and when it renews.

- **Find it by** Merchant or invoice → ledger component and agreement
- **Date to use** Service dates, renewal date where evidenced, payment date
- **Responsible role** Bookkeeping and service owner
- **Evidence** Use recurring charges to locate the agreement. Renewal terms and cancellation dates need supporting documents.

## Governance

### Access and accountability

The roster shows user roles and assignability when read. Product permissions and actual record ownership may differ.

- **Find it by** user_id, manager_user_id and role
- **Date to use** Extraction time; permission change date if recorded
- **Responsible role** Workspace administrator
- **Evidence** Verify effective access for a specific action. A name in a historical file does not grant access.

### Policy change and source retirement

Tim confirmed Leo now handles tasks, calls, texts, documents and signatures. Monday, Quo and PandaDoc are historical sources.

- **Find it by** System role, confirmed date and historical evidence
- **Date to use** Confirmed November 27, 2026; exact migration dates unestablished
- **Responsible role** Tim
- **Evidence** Use original dated records for work before each cutover. Preserve unknown cutover dates.
