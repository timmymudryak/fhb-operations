"""Reconcile an expanded seller-source review to the original funded-property controls."""
from collections import defaultdict

from intake_exports import by_id, match_exports, read_originals
from intake_review import display_money as money, evidence_rows, report_row
from property_identity import review


SOURCE_ORDER = (
    "Search", "Demand Gen", "Google Ads, conflicting IDs", "REI Deal Systems Google PPC",
    "Rochester PPC", "Western NY paid program", "Unverified source",
)


def build(read, directory):
    packet = read("-funded-origins")
    receipt = read("-intake-evidence")
    opportunities, _, matches = match_exports(read_originals(directory, receipt), receipt)
    contact_ids = {r["Contact ID"] for r in opportunities.values()}
    subjects = read("-document-controls")["subjects"]
    cohort = {r["id"]: r["board"] for r in read("-documents")["rows"]
              if r["board"] in ("Under Contract", "Closed")}
    cash = by_id(read("-funded-cash")["cases"], "deal")
    if set(cash) != {k for k, board in cohort.items() if board == "Closed"}:
        raise ValueError("The closing and cash populations differ")
    intake = evidence_rows(read("-intake-contacts"), read("-intake-property-review"), matches,
                           subjects, cohort, cash, read("-campaigns"))
    first = {r["deal"]: r for r in intake if r["confirmed"] and r["fundedAfter"]}
    details = by_id(packet["cases"], "deal")
    for supplementary in packet["supplementalIntake"]:
        decision = details[supplementary["deal"]]
        opportunity = opportunities[supplementary["opportunity"]]
        if (opportunity["Contact ID"] != supplementary["contact"] or decision["contact"] != supplementary["contact"]
                or opportunity["Created on"][:10] != supplementary["date"]
                or decision["ids"] != [supplementary["campaign"]] or not supplementary["googleClick"]):
            raise ValueError("A separately identified inquiry differs from its acquisition record")
    if set(details) != set(cash) - set(first):
        raise ValueError("The expanded review does not reconcile to the original funded cohort")
    originals, _, base, extra, _ = review(read, directory)
    mapped = {**base, **extra}
    campaigns = packet["campaigns"]
    known = {r["deal"]: r for r in intake}
    rows = []
    for key, bank in cash.items():
        if key in first:
            r = first[key]
            ids = r["ids"]
            group = campaigns[ids[0]][1]
            if len(ids) != 1 or (r["campaignType"] and r["campaignType"] != group):
                raise ValueError("The original intake and account campaign type differ")
            evidence = f"{r['day']} intake. {r['match']}. {r['addr']}. Google click and one dated campaign."
            contact, original, links = r["contact"], "", []
        else:
            r = details[key]
            group, ids = r["source"], r["ids"]
            evidence, contact, links = r["evidence"], r["contact"], r["links"]
            original = r["original"]
            if original and mapped[original][1] != key:
                raise ValueError("Original property entry belongs to a different deal")
            if contact and contact not in contact_ids:
                raise ValueError("Missing original GHL acquisition contact")
            if key in known and (contact != known[key]["contact"] or set(ids) != set(known[key]["ids"] + known[key]["otherIds"])):
                raise ValueError("Dated contact or observed campaign identifiers differ")
        if group not in SOURCE_ORDER or group in ("Search", "Demand Gen") and (
                not ids or any(campaigns[c][1] != group for c in ids)):
            raise ValueError("Invalid source or conflicting campaign types")
        rows.append(dict(bank=bank, key=key, group=group, subject=subjects[key], ids=ids, expanded=key in details,
                         intake_day=first[key]["day"] if key in first else None,
                         contact=contact, original=originals.get(original), evidence=evidence, links=links))
    return packet, receipt["reportUrl"].rsplit("/", 1)[0] + "/contacts/detail/", rows


def total(rows, field):
    return sum(r["bank"][field] for r in rows)


def render(read, directory):
    packet, contacts_url, rows = build(read, directory)
    expanded = [r for r in rows if r["expanded"]]
    dates = sorted(tx["date"] for r in rows for tx in r["bank"]["rows"] if tx["link"] == "receipt")
    supported = [r for r in rows if r["group"] != "Unverified source"]
    out = ["# Funded deal sources", "", f"Reviewed {packet['asOf']}. Covers the {len(rows)} properties on the funded Leo board matched to bank receipts dated {dates[0]} through {dates[-1]}. Each property counts once, including paid releases and properties with multiple deposits or marketing touches.", "",
           f"Source evidence supports {len(supported)} properties with **{money(total(supported, 'revenues'))}** in gross fees. The expanded review covers {len(expanded)} properties with **{money(total(expanded, 'revenues'))}** in gross fees and **{money(total(expanded, 'contribution'))}** after direct deal costs.", "",
           "## Sources that produced funded fees", "",
           "| Source | Other properties reviewed | Their gross fees | All funded properties | All gross fees | All fees after direct deal costs |",
           "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for group in SOURCE_ORDER:
        selected = [r for r in rows if r["group"] == group]
        subset = [r for r in selected if r["expanded"]]
        out.append(report_row(group, len(subset), money(total(subset, "revenues")), len(selected),
                              money(total(selected, "revenues")), money(total(selected, "contribution"))))
    out += [report_row("Total", len(expanded), money(total(expanded, "revenues")), len(rows),
                       money(total(rows, "revenues")), money(total(rows, "contribution"))), "",
            "Search and Demand Gen use the campaign type in the ad account. Where the property has a documented PPC source and no unique campaign, its fee stays in that broader source. Western NY rests on Tim’s contemporary account. Unverified properties have a later Google PPC label only.", "",
            "## The other funded properties", "",
            "| Property in Leo | Deposit dates | Bank deposits | Gross fees | Source |",
            "| --- | --- | ---: | ---: | --- |"]
    ordered = sorted(expanded, key=lambda r: (-r["bank"]["revenues"], r["subject"]["street"]))
    def property_link(r):
        s = r["subject"]
        return f"[{s['street']}, {s['city']}, {s['state']}](https://leo.sm3marketing.com/leads/{r['key']})"
    for r in ordered:
        b = r["bank"]
        dates_received = ", ".join(tx["date"] for tx in b["rows"] if tx["link"] == "receipt")
        out.append(report_row(property_link(r), dates_received, money(b["cash"]), money(b["revenues"]), r["group"]))
    out += ["", "### Evidence by property", ""]
    for r in ordered:
        out.extend([f"**{r['subject']['street']}**. {r['evidence']}", ""])
        refs = []
        if r["contact"]:
            refs.append(f"[Original inquiry]({contacts_url}{r['contact']})")
        refs.extend(f"[{name}]({url})" for name, url in r["links"])
        o = r["original"]
        if o:
            refs.append(f"Original Carrot record `{o['Id']}` ({o['Date Created']}, {o['Created Type']}, {o['Campaign']})")
        if r["ids"]:
            refs.append("Campaign IDs " + ", ".join(r["ids"]))
        if refs:
            out.extend([" · ".join(refs), ""])
    out += ["## Fees by identified campaign", "",
            "Single-campaign properties carry their full gross fee. Where two Demand Gen campaigns appear on successive days, the property has its own row. The two conflicting Google records stay outside individual campaign totals.", "",
            "| Google Ads campaign | Campaign ID | Type | Funded properties | Gross fees |",
            "| --- | --- | --- | ---: | ---: |"]
    buckets = defaultdict(list)
    for r in rows:
        if r["group"] in ("Search", "Demand Gen"):
            buckets[tuple(r["ids"])].append(r)
    for ids, selected in sorted(buckets.items(), key=lambda item: -total(item[1], "revenues")):
        names = " then ".join(packet["campaigns"][i][0] for i in ids)
        out.append(report_row(names, " / ".join(ids), selected[0]["group"], len(selected),
                              money(total(selected, "revenues"))))
    out += ["", f"{packet['adsScope']} [Google Ads account report]({packet['adsUrl']})", "",
            "### Earlier funded properties included in those totals", "",
            "| Property in Leo | Dated inquiry | Account campaign ID | Type | Gross fees |",
            "| --- | --- | --- | --- | ---: |"]
    for r in sorted((r for r in rows if not r["expanded"]), key=lambda r: -r["bank"]["revenues"]):
        out.append(report_row(property_link(r), f"[{r['intake_day']}]({contacts_url}{r['contact']})",
                              r["ids"][0], r["group"], money(r["bank"]["revenues"])))
    out += ["",
            "## From deposits to gross fees", "",
            "| Amount reconciled | Other properties reviewed | All funded properties |",
            "| --- | ---: | ---: |"]
    for label, value in (
        ("Deposits received", lambda r: r["cash"]),
        ("Advance repayment excluded", lambda r: r["cash"] - r["recognized"]),
        ("Settlement withholdings added back to gross", lambda r: r["revenues"] - r["recognized"]),
        ("Gross deal fees", lambda r: r["revenues"]),
        ("Direct deal costs", lambda r: r["directCosts"]),
        ("Contribution before advertising and overhead", lambda r: r["contribution"]),
    ):
        out.append(report_row(label, *(money(sum(value(r["bank"]) for r in group)) for group in (expanded, rows))))
    out += ["", "Gross fees and contribution use the working closing ledger. Advertising spend and other business overhead are excluded. [[Business inventory]] contains the bank-row reconciliation and the original intake comparison.", ""]
    return "\n".join(out)
