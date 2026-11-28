"""Locate earlier tool or price language and attach a scoped operating interpretation."""
import json
from pathlib import Path
import re
from layout import ROOT

RULES={
 "Former transaction board":r"\bmonday\.com\b|\bMonday\s+(?:board|CRM|item|task|column|status|automation)\b",
 "Phone or signing tool":r"\b(?:Quo|OpenPhone|smrtPhone|PandaDoc|SignNow)\b",
 "Pricing language":r"buy[- ]now price|asking (?:and|or) buy[- ]now|(?:post|list|publish)(?:ed|ing)? (?:the )?(?:asking )?price"
}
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
            matches=[number+1 for number in range(begin,len(lines)) if re.search(pattern,lines[number],re.I)]
            if not matches:continue
            if label=="Pricing language":
                kind,meaning=PRICING.get(title,("Review in context","Identify whether the passage concerns buyer marketing, internal underwriting, negotiation or a retail listing."))
            else:kind,meaning="Earlier tool language","Check the equivalent record or action in Leo before reusing this instruction."
            items.append(dict(id=f.stem,title=title,status=status,flag=label,interpretation=kind,handling=meaning,
                              lines=matches,excerpt=lines[matches[0]-1].strip()[:260]))
    items.sort(key=lambda x:(x["interpretation"],x["title"],x["flag"]))
    base=ROOT/"sources"
    (base/"sop-passage-review.json").write_text(json.dumps(items,indent=2,ensure_ascii=False)+"\n")
    doc=["# SOP passages affected by current rules","",
         "The scan covers all 91 source documents. Each row links to exact text in the tracked copy. A match about a retail list price or market research has a different meaning from an advertised wholesale asking price.","",
         "| Source and exact location | Status | Interpretation | Current handling |","| --- | --- | --- | --- |"]
    for x in items:
        link="https://github.com/timmymudryak/fhb-operations/blob/main/sources/nucleus/"+x["id"]+".md#L"+str(x["lines"][0])
        doc.append("| ["+x["title"].replace("|","\\|")+"]("+link+") | "+x["status"]+" | "+x["interpretation"]+" | "+x["handling"]+" |")
    doc.extend(["","[All matched line numbers and first excerpts](sop-passage-review.json) · [Owner decisions](conflicts.md)"])
    (base/"sop-passage-review.md").write_text("\n".join(doc)+"\n")
    print(len(items),"findings across",len({x["id"] for x in items}),"procedures.")
if __name__=="__main__":run()
