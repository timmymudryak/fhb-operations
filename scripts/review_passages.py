"""Locate earlier tool or price language and attach a scoped operating interpretation."""
import json
from pathlib import Path
import re
from layout import ROOT

RULES = {
    "Former transaction board": r"\bMonday(?:\.com)?\b",
    "Phone or signing tool": r"\b(?:Quo|OpenPhone|smrtPhone|Panda\s?Doc|SignNow)\b",
    "Former lead workspace": r"\b(?:Carrot|InvestorFuse)\b",
    "Pricing language": r"buy[- ]now price|asking (?:and|or) buy[- ]now|(?:post|list|publish)(?:ed|ing)? (?:the )?(?:asking )?price",
}
WEEKDAY = re.compile(r"\bMonday\s+(?:through|to|and|at)\b|(?:Day \d+\s*[—-]\s*)?Monday\s*[:—-]|\bon Monday mornings?\b", re.I)
TRANSACTION = {
    "Cash Deal Process": "Find the seller’s signed agreement on the Leo file, check the cash exit and welcome-call status, then read the dated notes, communications and transaction checklist on that property.",
    "Client Care — Rapport Building": "The Leo file carries seller preferences and contact history. Check the latest dated note, calls, messages and any contact restriction before relying on an earlier conversation.",
    "Dispositions Process Overview": "Use the signed Leo file’s exit type, current stage, dispositions rep and transaction coordinator to identify the welcome-call path. Calls, texts and notes supply the dates of actual seller updates.",
    "Dispositions Process Overview — Cash": "Use the Leo dispositions assignment and property history for the handoff. Slack can show acknowledgment. Closed & Funded files and bank controls supply the prior deal outcomes.",
    "Follow-Up Cadence — Cash": "The cash file in Leo holds the deal documents, title contact details and the transaction checklist. A posted attachment and a completed milestone have separate evidence.",
    "Follow-Up Cadence — Novation": "Use the Leo novation file for the title contact, signed terms, dated correspondence and checklist. The operative deadline and any extension come from the controlling documents.",
    "Frontside / Backside Email Chains — Cash": "The executed contract belongs with the matching Leo property file. The title or TC thread shows who received it and when.",
    "How to Read a HUD": "Read the signed PSA and later amendments on the same Leo property. Compare them with the settlement statement, then distinguish an approved draft from actual disbursement.",
    "Monday.com: Transaction Management": "Find the signed file on Leo’s Under Contract board. The file shows the exit type, dispositions and TC owners, documents, transaction checklist and existing open tasks.",
    "New Acquisitions Rep 14-Day Success Blueprint": "Use an existing Leo file to demonstrate the signed document, stage, assigned transaction coordinator and handoff history during training.",
    "Novation Calc Sheet & HUD": "Compare the closing statement with the approved terms on the Leo file. A recorded HUD approval and an actual closing deposit establish different events.",
    "Novation Process Phase 1: Welcome Call": "Cris handles the welcome call. The Leo file links the signed agreement, current exit, condition and access notes, seller communications and existing follow-up.",
    "Our Core Values": "Slack carries the team conversation. Leo holds the property stage, assigned owner and existing next action. Verify those against the latest commitment or document.",
    "PandaDoc: Contracts and Next Steps": "After signing, read the completed envelope, property file, assigned TC and current deal stage in Leo. The handoff can be checked against its Slack acknowledgment.",
    "Probate Process": "Read the authority documents, dated title correspondence and case notes on the Leo file. A family statement or an internal label alone leaves authority unverified.",
    "Working With Us": "Use Slack for internal coordination and Leo for the signed agreement, property record, current owner and existing handoff. The acknowledgment belongs with the underlying communication.",
}
SIGNING = {
    "Acquisitions Call Script": "The offer and signing workflow is in Leo. Check the actual document, recipient, status and signing certificate. A sent envelope is evidence of delivery only when the delivery record supports it.",
    "Buyer Negotiation Script": "Use the Leo property’s assignment agreement, buyer counterpart and underlying contract. Verify full execution and title receipt on the transaction itself.",
    "Client Care Intro Call": "Check the specific intake or payoff form on the Leo file and the actual sender and recipient. A generic script cannot establish that title required a form or that the seller received, signed or returned it.",
    "End of Week 1 / Week 2 Self-Review": "The current rep self-review asks about preparing and tracking a contract in Leo. The independent Nucleus training screen displays that updated question.",
    "Follow-Up Cadence — Novation": "Identify the actual disclosures, recipient and required signatures on the Leo file. Record evidence of return separately from the preparation or sending of the form.",
    "Negotiating with Buyers": "Check the buyer’s actual signed assignment and underlying agreement on the Leo property. Title acknowledgment and buyer signature are distinct events.",
    "New Acquisitions Rep 14-Day Success Blueprint": "Use the Leo contract workflow for the training walkthrough. A practice envelope and a genuine signed property agreement must be distinguishable in the signing history.",
    "PandaDoc: Contracts and Next Steps": "Leo is the current signing workspace. Historical PandaDoc certificates can still support agreements signed before migration. Match the property clause and signing certificate to the deal.",
    "When Inside Opportunity (Carrot)": "Calls and texts for current work are in Leo. Use the property’s communications and signing records to distinguish attempts, delivered terms and completed agreements.",
    "smrtPhone: Calls and Texts": "Use the Leo communications timeline for call direction, answer or voicemail, and SMS sender and delivery status. A logged call or SMS-capable number alone does not establish contact.",
}
LEADS = {
    "New Acquisitions Rep 14-Day Success Blueprint": "Use the Leo property to verify the acquisition assignment, signed agreement and contract stage. Keep the historical source or intake vendor separately identified.",
    "PandaDoc: Contracts and Next Steps": "The current post-signature handoff refers to the same Leo deal ID. The originating website or GHL inquiry has its own ID and attribution.",
    "Training Video Library": "The InvestorFuse video illustrates an earlier label system. Read the current Leo board, stage and source fields for live work.",
    "When Inside Opportunity (Carrot)": "Leo holds current seller, property, stage, communications and tasks. The website or vendor attribution identifies where the inquiry originated.",
    "When to Mark a Lead Dead": "The current decision uses the Leo deal stage, reason and dated contact history. A failed delivery, unanswered call or old automated label alone cannot establish a seller refusal or opt-out.",
    "smrtPhone: Calls and Texts": "Find the current seller or deal in Leo before reading its call or text history. An earlier intake-system label can still identify where the lead came from.",
}
TOOL_RULES = {"Former transaction board": TRANSACTION, "Phone or signing tool": SIGNING, "Former lead workspace": LEADS}

PRICING={
 "Dispositions Process Overview — Cash":("Internal target","An internal target can inform negotiations. Public buyer marketing still uses blind offers."),
 "Dispo Buyer Outreach — Cold":("Buyer-facing conflict","Cold outreach describing a buy-now threshold conflicts with the current blind-offer marketing instruction."),
 "Buyer Qualification Script":("Buyer-facing conflict","The buyer qualification script describes asking and buy-now terms. Use Tim’s current blind-offer rule for marketing."),
 "Buyer Negotiation Script":("Buyer-facing conflict","The passage describes prices displayed on the deal site. Tim’s current instruction omits the asking price from buyer marketing."),
 "Negotiating with Buyers":("Negotiation context","A post-offer discussion has a different audience and timing. Review the advertised-price premise before reusing these lines for outreach."),
 "Follow-Up Cadence — Novation":("Listing process","An agent’s recommended retail list price is a listing input."),
 "Realtor Outreach Script":("Pricing research","An agent’s suggested list price is market research."),
 "Flat Fee MLS Listing SOP":("Retail listing","Retail listing preparation has a different publication context from blind wholesale disposition marketing."),
 "When Inside Opportunity (Carrot)":("Source field","An advertised list price can be recorded as an observed property fact.")
}

def run():
    items=[]
    for f in sorted((ROOT/"sources/nucleus").glob("*.md")):
        if f.name=="unlinked-snippets.md":continue
        lines=f.read_text().splitlines();title=lines[0].removeprefix("# ")
        status=re.search(r"Base44 status \*\*(.*?)\*\*","\n".join(lines[:5]))[1]
        begin=lines.index("## Source wording")+1
        for label,pattern in RULES.items():
            matches = []
            for number in range(begin, len(lines)):
                passage = lines[number]
                if label == "Former transaction board":
                    passage = WEEKDAY.sub("", passage)
                if re.search(pattern, passage, re.I):
                    matches.append(number + 1)
            if not matches:continue
            if label=="Pricing language":
                kind,meaning=PRICING.get(title,("Review in context","Identify whether the passage concerns buyer marketing, internal underwriting, negotiation or a retail listing."))
            else:
                kind = "Earlier tool language"
                meaning = TOOL_RULES[label].get(title, "Read the exact passage in context. Its current equivalent has not been verified for this procedure.")
            items.append(dict(id=f.stem,title=title,status=status,flag=label,interpretation=kind,handling=meaning,
                              lines=matches,excerpt=lines[matches[0]-1].strip()[:260]))
    items.sort(key=lambda x:(x["interpretation"],x["title"],x["flag"]))
    base=ROOT/"sources"
    (base/"sop-passage-review.json").write_text(json.dumps(items,indent=2,ensure_ascii=False)+"\n")
    doc=["# SOP passages affected by current rules","",
         "The scan covers all 91 source documents. Each row gives the current operating instruction alongside the first matching source passage. The detailed register includes every matched line. Weekday references are excluded from the Monday board count. The original wording and publication state are preserved.","",
         "| Source and exact location | Status | Interpretation | Current handling |","| --- | --- | --- | --- |"]
    for x in items:
        link="https://github.com/timmymudryak/fhb-operations/blob/main/sources/nucleus/"+x["id"]+".md#L"+str(x["lines"][0])
        doc.append("| ["+x["title"].replace("|","\\|")+"]("+link+") | "+x["status"]+" | "+x["interpretation"]+" | "+x["handling"]+" |")
    doc.extend(["","[All matched line numbers and first excerpts](sop-passage-review.json) · [Owner decisions](conflicts.md) · [Current operating evidence](../docs/foundation.md)"])
    (base/"sop-passage-review.md").write_text("\n".join(doc)+"\n")
    print(len(items),"findings across",len({x["id"] for x in items}),"procedures.")
if __name__=="__main__":run()
