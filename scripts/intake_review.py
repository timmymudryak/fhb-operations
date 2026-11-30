"""Rebuild the intake-to-bank inventory from dated original exports and individual contact history."""
from collections import Counter, defaultdict
from datetime import date

from campaign_inventory import event_ids
from ppc_inventory import resolve
from intake_exports import by_id, csv_rows, match_exports, read_originals


def cell(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def counts(counter):
    return ", ".join(f"{n:,} {k}" for k, n in counter.most_common())


def display_money(value):
    return f"${value / 100:,.2f}"


def report_row(*values):
    return "| " + " | ".join(cell(v) for v in values) + " |"


def evidence_rows(contacts, decisions, matches, subjects, cohort, cash, catalog):
    observed = by_id(contacts["rows"], "id")
    reviews = by_id(decisions["rows"], "opportunity")
    candidate_rows = {m["opportunity"]: m for m in matches if m["candidate"] in cohort}
    if set(reviews) != set(candidate_rows) or set(observed) != {m["contact"] for m in candidate_rows.values()}:
        raise ValueError("Property review misses an active or funded contact candidate")
    if len(candidate_rows) != len({m["candidate"] for m in candidate_rows.values()}):
        raise ValueError("Multiple opportunities per reviewed property require explicit attribution reconciliation")
    grouped = defaultdict(list)
    for item in catalog["campaigns"]:
        grouped[item["id"]].append(item)
    rows = []
    for key, match in candidate_rows.items():
        lead, contact = match["candidate"], match["contact"]
        submitted = observed[contact]
        note = reviews[key]
        if (note["deal"], note["contact"], note["submittedStreet"], note["propertyStreet"], note["propertyCity"]) != (
                lead, contact, submitted["street"], subjects[lead]["street"], subjects[lead]["city"]):
            raise ValueError("A property decision refers to a different source address or identifier")
        day = date.fromisoformat(match["day"])
        this_day = day.strftime("%b") + " " + str(day.day) + " at "
        intake = [e for e in submitted["events"] if e["at"].startswith(this_day)
                  and e["type"] in ("Contact created", "Survey submitted")]
        ids = set().union(*(event_ids(e) for e in intake))
        same_day = [e for e in submitted["events"] if e["at"].startswith(this_day)]
        seen = set().union(*(event_ids(e) for e in same_day))
        all_ids = set().union(*(event_ids(e) for e in submitted["events"]))
        candidates = ids | seen
        if not all_ids <= set(catalog["requestedIds"]):
            raise ValueError("An observed campaign ID was omitted from the source table lookup")
        # The account sometimes writes one value into utm_campaign and a different value into gad_campaignid.
        # Leave both visible. Only a single consistent source on the opportunity date can enter a channel sum.
        unique_id = next(iter(candidates)) if len(candidates) == 1 else None
        campaign_names = {g["name"] for g in grouped.get(unique_id, [])}
        kinds = {catalog["spend"][n]["kind"] for n in campaign_names if n in catalog["spend"]}
        source_type = next(iter(kinds)) if len(kinds) == 1 else ""
        named = sorted(campaign_names)
        exact_property = note["status"] == "Matching street and city" or (
            note["status"] == "Matching street only" and match["match"] == "Phone and email")
        sources = {e["referrerFields"].get("utm_source") for e in same_day}
        google = "Google" in sources and any(e["referrerFields"].get("gclidPresent") for e in same_day)
        source_confirmed = bool(exact_property and intake and google and unique_id and named)
        paid = cash.get(lead)
        funded_after = bool(paid and all(day.isoformat() <= r["date"] for r in paid["rows"] if r["link"] == "receipt"))
        rows.append(dict(day=match["day"], deal=lead, opportunity=key, contact=contact, subject=subjects[lead],
                         board=cohort[lead], match=match["match"], addr=note["status"], detail=note["detail"],
                         original=submitted["street"], source=match["source"], intake=len(intake),
                         submitted=any(e["type"] == "Survey submitted" for e in intake), google=google,
                         ids=sorted(candidates), otherIds=sorted(all_ids - candidates), campaignNames=named,
                         campaignType=source_type, exactProperty=exact_property, confirmed=source_confirmed,
                         fundedAfter=funded_after, cash=paid))
    return sorted(rows, key=lambda r: (r["board"] == "Closed", r["subject"]["state"], r["subject"]["street"]))


def sections(read, folder, pt):
    receipt = read("-intake-evidence")
    raw = read_originals(folder, receipt)
    opportunities, leo, matches = match_exports(raw, receipt)
    ppc = read("-ppc-readback")
    alias = {"current": "november", "prior": "earlier", "weekend": "weekend", "earlierAudit": "graded"}
    if any(ppc["digests"][k] != receipt["digests"][v] for k, v in alias.items()):
        raise ValueError("The independent Leo searches refer to different GHL exports")
    november = by_id(csv_rows(raw["november"]), "Opportunity ID")
    earlier = by_id(csv_rows(raw["earlier"]), "Opportunity ID")
    graded = by_id(csv_rows(raw["graded"]), "GHL opportunity ID")
    checked = by_id(ppc["rows"], "opportunity")
    if set(checked) != set(november) or {k for k, r in checked.items() if r["priorAudited"]} != set(graded):
        raise ValueError("The independent Leo read does not cover the GHL cohort")
    if {k for k, r in checked.items() if r["newSinceComparison"]} != november.keys() - earlier.keys():
        raise ValueError("The new inquiry count differs from the two accepted exports")
    for key, r in checked.items():
        quality, candidate = resolve(r["phoneIds"], r["emailIds"])
        if (quality, candidate) != (r["match"], (r["candidate"] or {}).get("id")):
            raise ValueError("The saved Leo lookup result disagrees with its exact identity searches")
    dates = sorted(r["day"] for r in matches)
    match_status = Counter(r["match"] for r in matches)
    status = Counter(r["status"] for r in matches)
    stages = Counter(r["stage"] for r in matches)
    new = [r for r in checked.values() if r["newSinceComparison"]]
    actual = read("-documents")["rows"]
    cohorts = {"Active signed": {r["id"] for r in actual if r["board"] == "Under Contract"},
               "Parked or memorandum": {r["id"] for r in read("-parked")["rows"]},
               "Funded": {r["id"] for r in actual if r["board"] == "Closed"},
               "Canceled": {r["id"] for r in read("-canceled")["rows"]}}
    by_lead = defaultdict(list)
    for r in matches:
        if r["candidate"]:
            by_lead[r["candidate"]].append(r)
    out = ["## GHL intake and the Leo seller population", "",
           f"The complete GHL acquisitions export has {len(matches):,} opportunities on {len({r['contact'] for r in matches}):,} contact IDs, created {dates[0]} through {dates[-1]} in {receipt['zone']}. Status on the exported opportunities reads {counts(status)}. The stage named Closed contains {stages['Closed']} opportunities. Actual funded revenue is recorded separately by property and deposit.", "",
           f"The Leo seller export covers all {len(leo):,} current on-board deal IDs. The seller screen also lists {receipt['sellerContactsWithoutDeal']} seller without a deal. Matching used complete phone numbers and normalized email addresses. An identity match establishes a person-level candidate. One seller can own multiple properties.", "",
           "| Match across primary exported fields | Opportunities |", "| --- | ---: |"]
    for category, number in match_status.most_common():
        out.append(report_row(category, number))
    out += ["", f"{sum(len(items) > 1 for items in by_lead.values())} Leo deal IDs have multiple candidate opportunities in the historical export. Alternate numbers held in individual profiles can change a primary-field match.", "",
            "| Leo group | Properties | Linked by both identifiers | Phone only | Email only | Without a unique candidate |",
            "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for name, ids in cohorts.items():
        best = Counter(next((v for v in ("Phone and email", "Phone only", "Email only") if
                             any(r["match"] == v for r in by_lead.get(i, []))), "None") for i in ids)
        out.append(report_row(name, len(ids), best["Phone and email"], best["Phone only"], best["Email only"], best["None"]))
    under = sum(r["stage"].casefold() == "under contract" for r in checked.values())
    weekend = len(csv_rows(raw["weekend"]))
    out += ["", f"From {receipt['from']} through {receipt['through']}, the unfiltered export reproduced {len(november)} records in the first 27 days and {weekend} on November 28–29. Compared with the earlier {len(earlier)}-row export, {len(new)} additional opportunities arrived. The earlier stage review covered {len(graded)} eligible files. {under} of the full {len(checked)} are in GHL’s Under Contract stage.", "",
            f"At {pt(ppc['ended'])}, {ppc['distinctQueries']} independent exact phone and email searches in Leo produced {counts(Counter(r['match'] for r in checked.values()))}. Timing and eligibility explain why the full population and the earlier review differ.", "",
            f"[GHL source pipeline]({receipt['reportUrl']}) · [Leo seller population]({receipt['leoUrl']})", ""]
    subjects = read("-document-controls")["subjects"]
    cohort = {r["id"]: r["board"] for r in actual if r["board"] in ("Under Contract", "Closed")}
    cash = {r["deal"]: r for r in read("-funded-cash")["cases"]}
    contact_data = read("-intake-contacts")
    catalog = read("-campaigns")
    rows = evidence_rows(contact_data, read("-intake-property-review"), matches, subjects, cohort, cash, catalog)
    classes = Counter(r["addr"] for r in rows)
    valid = [r for r in rows if r["confirmed"]]
    funded = [r for r in valid if r["fundedAfter"]]
    out += ["## Which inquiries can be traced to these properties", "",
            f"Read {len(rows)} original GHL contact cards for the active signed and funded candidates at {pt(contact_data['read'])}. The GHL card and Leo property comparison yielded {counts(classes)}. Full source history retains every visible visit, contact creation and survey entry read on those cards.", "",
            f"{len(valid)} properties have corroborating identity and address, an intake event on the local opportunity date, a Google click marker and one numeric campaign on that date that appears in the production location or targeting records. {len(funded)} of them also have a later bank receipt. These are documented links to properties. An observed click cannot establish the fee the ad caused.", "",
            "| Account campaign type | Active signed | Funded properties | Gross funded fees on linked properties |",
            "| --- | ---: | ---: | ---: |"]
    for kind in sorted({r["campaignType"] or "Type unavailable in dated Ads report" for r in valid}):
        subset = [r for r in valid if (r["campaignType"] or "Type unavailable in dated Ads report") == kind]
        fc = [r for r in subset if r["fundedAfter"]]
        out.append(report_row(kind, sum(r["board"] == "Under Contract" for r in subset), len(fc),
                              display_money(sum(r["cash"]["revenues"] for r in fc))))
    out += ["", "Types above come from matching the production campaign ID and name to the Google Ads account report. The name of a survey and GHL’s Paid Search label alone do not distinguish Search, Demand Gen or video placement. The account spend report covers a different period from these historical inquiries.", "",
            "| Leo property | Pipeline | GHL evidence | Source on opportunity date | Property or evidence limit |",
            "| --- | --- | --- | --- | --- |"]
    root = receipt["reportUrl"].rsplit("/", 1)[0] + "/contacts/detail/"
    for r in rows:
        prop = r["subject"]["street"] + ", " + r["subject"]["city"]
        link = f"[{prop}](https://leo.sm3marketing.com/leads/{r['deal']})"
        evidence = f"[{r['day']}]({root}{r['contact']}) · " + ("Survey" if r["submitted"] else ("Contact created" if r["intake"] else "Opportunity only"))
        names = " / ".join(r["campaignNames"])
        campaign = ", ".join(r["ids"]) + (" · " + names if names else "")
        if len(r["ids"]) > 1:
            campaign += " · source fields disagree"
        if r["otherIds"]:
            campaign += " · another date also shows " + ", ".join(r["otherIds"])
        reason = r["detail"] or r["addr"]
        if r["addr"] == "Matching street only":
            reason += " · " + r["match"]
        if r["confirmed"]:
            reason += " · corroborated"
        out.append(report_row(link, r["board"], evidence, campaign or "No dated campaign recovered", reason))
    return out + ["", f"The encrypted checkpoint retains both original system exports, the dated contact evidence and source-table references behind these comparisons. [Google Ads account report]({catalog['account']['url']})", ""]
