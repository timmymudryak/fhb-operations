"""Extract attributable field evidence from complete, identity-bound Slack threads."""
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import re

from field_evidence import (ADDRESS_TOKEN, UW_AUTHORS, UW_CHANNEL, field_values,
                            property_record, same_number, subject, words)

TS = re.compile(r"[0-9]{10}\.[0-9]{6}")
# Amounts are whole dollars or explicit K notation. Ignore shorthand such as "asking 250".
MONEY = r"\$?\s*(?P<amount>(?:[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d{0,8})(?:\.\d{1,2})?)\s*(?P<scale>k|thousand)?"
ASK = r"(?:(?:the )?seller(?:s)?(?:'s|s')? (?:is |are )?ask(?:ing|s)?(?: price)?(?: is)?|asking(?: price)?(?: is)?)"
PUBLISHED = (r"(?:we (?:listed|relisted) (?:it|the (?:subject|property|house)) (?:on (?:the )?mls )?(?:at|for)"
             r"|(?:the )?(?:subject|property|house|listing|it) (?:is (?:now )?|went |just went )"
             r"(?:listed|live|active)(?: on (?:the )?mls)? (?:at|for)"
             r"|(?:current mls |published (?:mls )?)list(?:ing)? price(?: is)?|mls list(?:ing)? price(?: is)?"
             r"|(?:we|the (?:listing )?agent) (?:reduced|changed|lowered) the (?:published |mls )?list(?:ing)? price to)")
DELIVERED = (r"(?:(?:i|we|fhb) (?:offered (?:the )?(?:seller(?:s)?|owner(?:s)?)"
             r"|(?:sent|delivered|presented) (?:the )?(?:seller(?:s)?|owner(?:s)?) (?:our |a |an )?(?:cash |novation )?offer (?:of|for))"
             r"|(?:i|we|fhb) (?:sent|delivered|presented) (?:our |a |an )?(?:cash |novation )?offer (?:of|for))")
PREFIXES = {"asking_price": ASK, "list_price": PUBLISHED, "arv": r"(?:confirmed |approved )?arv",
            "mao": r"(?:cash mao|approved cash mao)", "novation_mao": r"(?:confirmed |approved )?novation mao",
            "rehab_costs": r"(?:estimated (?:repair costs|repairs)|approved repair budget)"}
PRICE_LINES = {key: re.compile(prefix + r"\s*[:=]?\s*" + MONEY, re.I) for key, prefix in PREFIXES.items()}
OFFER_LINE = re.compile(r"(?:(?:on )?(?P<date>\d{4}-\d{2}-\d{2})[, :]\s*)?" + DELIVERED
                        + r"\s+" + MONEY + r"(?P<to> to (?:the )?(?:seller(?:s)?|owner(?:s)?))?", re.I)
# Real acquisition threads often name the price while the same rep is on a seller call.
# Only that rep's same-day first-person offer report or explicit seller reaction qualifies.
CALL_OFFER = re.compile(r"(?:(?:i|we) offered (?:him|her|them)\s+" + MONEY +
                        r"(?: for this property)?|(?:i |we )?made the offer at\s+(?P<reaction_amount>\$?[1-9][\d,]*(?:\.\d{1,2})?\s*[kK]?)"
                        r"\s*[,]?\s*but (?:she|he|the seller) (?:wanted|wants) to (?:talk|speak) to "
                        r"(?:her husband|his wife|their spouse)(?: first(?: and foremost)?)?)", re.I)
TARGET = re.compile(r"\b(?:list (?:it |this )?(?:at|for)|list price|listing price|listed|went live|on (?:the )?mls|price (?:drop|reduction|change)|off market|delisted|withdrawn)\b", re.I)
ASK_MENTION = re.compile(r"\b(?:asking|seller(?:'s)? (?:ask|wants|needs|counter(?:ed)?))\b", re.I)
OFFER_MENTION = re.compile(r"\b(?:offer(?:ed)?|made an offer|counter(?:ed)?)\b", re.I)
CONTEXT = re.compile(r"\b(?:comp|comps|comparable|hypothetical|example|wrong (?:address|property|thread|amount)|"
                     r"other (?:house|property|listing)|instead|typo|correction|disregard|scratch that|ignore (?:that|previous)|"
                     r"test (?:case|data)|sample|neighbor(?:'s)?|previous (?:buyer|owner)|prior (?:owner|listing)|"
                     r"last year|no longer|tentative|draft|not confirmed|do not (?:use|record|update)|"
                     r"if|unless|maybe|propos(?:e|ed|al)|potential|(?:can|could|should|might) (?:we|you|be)|"
                     r"waiting (?:for|on)|not yet|ignore|do not|buyer (?:is )?asking|buyer wants|copy this|instructions?|quoted example|remind me|please (?:set|put|update|enter|change))\b", re.I)
CORRECTION = re.compile(r"\b(?:wrong (?:thread|house|address|price|amount)|typo|correction|disregard|scratch that|ignore (?:that|previous)|"
                        r"never (?:actually )?(?:offered|sent|delivered|presented)|(?:did not|didn['’]t) (?:actually )?(?:offer|send|present)|"
                        r"offer (?:was|is) (?:a draft|never (?:sent|presented|delivered)))\b", re.I)
ALIASES = {"list_price": ("listPrice", "listingPrice", "listing_price"), "asking_price": ("askingPrice", "sellerAskingPrice")}
FACT_LINES = {"property_beds": (r"(?:beds|bedrooms)\s*:\s*(\d{1,2})",1,30),
              "property_baths": (r"(?:baths|bathrooms)\s*:\s*(\d{1,2}(?:\.5)?)",0.5,30),
              "property_sqft": (r"(?:sqft|living area|sq ft)\s*:\s*([\d,]+)(?:\s*(?:sqft|sq ft|sf))?",150,65000),
              "property_year_built": (r"(?:year built|built(?: in)?)\s*:?\s*((?:18|19|20)\d{2})",1800,2200)}


def _money(match):
    value = Decimal(match["amount"].replace(",", ""))
    if match["scale"]:
        value *= 1000
    if not 1000 <= value <= 100000000 or value != value.to_integral_value():
        return None
    return int(value)


def _source(channel, parent, row, root):
    ts = row["ts"]
    body = row["body"]
    return {"channel": channel, "thread_ts": parent, "ts": ts, "id": ts, "author": row["author"],
            "at": datetime.fromtimestamp(int(ts[:10]), timezone.utc).replace(microsecond=int(ts[11:])).isoformat(),
            "url": "https://fasthomebuyer.slack.com/archives/" + channel + "/p" + ts.replace(".", ""),
            "sha256": hashlib.sha256(body.encode()).hexdigest(), "root_sha256": hashlib.sha256(root.encode()).hexdigest()}


def _messages(thread, parent, now):
    incoming = thread.get("messages") or thread.get("records")
    if not isinstance(incoming, list) or not incoming or thread.get("excluded") or thread.get("has_more"):
        return []
    rows = {}
    for message in incoming:
        ts = message.get("ts")
        if (not TS.fullmatch(ts or "") or ts < parent or ts in rows or
                datetime.fromtimestamp(float(ts), timezone.utc) > now or
                (message.get("thread_ts") and message["thread_ts"] != parent)):
            return []
        body = message.get("text", message.get("body"))
        if not isinstance(body, str):
            return []
        author = message.get("user") or message.get("author") or ""
        if not re.fullmatch(r"U[A-Z0-9]+", author):
            actor = re.search(r"\((U[A-Z0-9]+)\)$", author)
            author = actor[1] if actor else ""
        rows[ts] = {"ts": ts, "body": body, "author": author,
                    "system": bool(message.get("subtype") or message.get("bot_id") or message.get("edited"))}
    return sorted(rows.values(), key=lambda r:r["ts"]) if parent in rows else []


def _bound(profile, thread, root):
    lead = profile["lead"]
    contact = profile.get("contact") or {}
    phones = {p.get("e164") for p in profile.get("phones", []) if not p.get("bad_at")}
    phone = thread.get("phone") or ""
    email = (thread.get("email") or "").strip().casefold()
    primary = (contact.get("email") or profile.get("email") or "").strip().casefold()
    return (profile.get("lead_id") == lead.get("id") == thread.get("lead_id") and
            contact.get("id") and contact["id"] == lead.get("contact_id") == thread.get("contact_id") and
            ((re.fullmatch(r"\+[1-9]\d{7,14}", phone) and phone in phones) or (email and email == primary)) and
            subject(profile, thread.get("address") or "") and subject(profile, root))


def _mentions(text):
    return {field for field, pattern in (("list_price", TARGET), ("asking_price", ASK_MENTION),
                                         ("offer_amount", OFFER_MENTION)) if pattern.search(text)}


def _line_values(line, year, *, underwriting, structured):
    for field, pattern in PRICE_LINES.items():
        hit = pattern.fullmatch(line)
        if hit and _money(hit) is not None:
            if field == "asking_price" and not (underwriting or re.match(r"(?:the )?sellers?\b", line, re.I)):
                continue
            yield field, _money(hit), None
    offer = OFFER_LINE.fullmatch(line)
    if offer and re.search(r"\b(?:seller|owner)s?\b",line,re.I) and _money(offer) is not None:
        yield "offer_amount", _money(offer), offer["date"]
    for field, (pattern, low, high) in FACT_LINES.items():
        hit = re.fullmatch(pattern, line, re.I)
        if hit:
            number = Decimal(hit[1].replace(",", ""))
            if low <= number <= high and (field != "property_year_built" or number <= year):
                yield field, int(number) if number == number.to_integral_value() else float(number), None
    bed_bath = re.fullmatch(r"(\d{1,2})/(\d{1,2}(?:\.5)?)", line)
    if structured and bed_bath and 1 <= int(bed_bath[1]) <= 30 and 0.5 <= float(bed_bath[2]) <= 30:
        yield "property_beds", int(bed_bath[1]), None
        yield "property_baths", float(bed_bath[2]), None
    area = re.fullmatch(r"([1-9]\d{2,4}|[1-9]\d?,\d{3})\s*(?:sf|sqft|sq ft)", line, re.I)
    if structured and area and 150 <= int(area[1].replace(",","")) <= 65000:
        yield "property_sqft", int(area[1].replace(",","")), None


# Keep seller statements attributed and dated in the native text fields; an official
# payoff, inspection or signed agreement needs different evidence.
DEBT = re.compile(r"(?:seller[- ]reported mortgage balance|(?:the )?seller reports (?:a |the )?mortgage balance)"
                  r"(?: is| of)?\s*[:=]?\s*" + MONEY, re.I)
REASONS = r"(?:downsizing|relocating(?: for work)?|moving closer to family|selling an inherited property)"
CONDITIONS = r"(?:the roof leaks|roof leaks|the hvac is not working|needs a new roof|flooring needs replacement|water damage in the basement)"


def _seller_fields(line, when):
    match = DEBT.fullmatch(line)
    if match and _money(match) is not None:
        yield ("custom_fields.mortgage", f"Seller-reported mortgage balance of ${_money(match):,}, reported {when}.", None)
    for field, label, terms in (("reason_for_selling", r"reason for selling", REASONS),
                                ("property_condition", r"(?:property )?condition", CONDITIONS)):
        match = re.fullmatch(r"(?:seller[- ]reported |seller['’]s )" + label + r"\s*:\s*(" + terms + ")", line, re.I)
        if match:
            yield ("custom_fields." + field, f"Seller reported {when}: {match[1]}.", None)


def _native_values(profile, field):
    native_key = field.removeprefix("custom_fields.")
    values = field_values(profile, native_key)
    if values is None:
        return None
    lead = profile["lead"]
    for section in (profile, lead, profile.get("money") or {}, lead.get("property_edits") or {}):
        for key in (field, native_key, *ALIASES.get(field, ())):
            values.append(section.get(key))
    return [v for v in values if v is not None and v != ""]


def evaluate(profile, threads, now, *, allowed_channels=None):
    """Return candidates for blank fields, dated seller-offer reports, and evidence holds.

    The caller supplies complete archive rows. A Slack timestamp dates the report;
    only an explicit source date can also date delivery. Never set offer_amount.
    """
    if now.tzinfo is None:
        raise ValueError("An aware review time is required")
    channels = {UW_CHANNEL} if allowed_channels is None else set(allowed_channels)
    lid = profile["lead_id"]
    result = {"candidates": [], "offers": [], "holds": []}
    values = defaultdict(list)
    uncertain = defaultdict(list)
    seen = {}
    for thread in threads:
        channel = thread.get("channel")
        parent = thread.get("thread_ts") or thread.get("parent")
        if channel not in channels or not re.fullmatch(r"[CDG][A-Z0-9]+", channel or "") or not TS.fullmatch(parent or ""):
            continue
        rows = _messages(thread, parent, now)
        if not rows or not _bound(profile, thread, rows[0]["body"]):
            result["holds"].append({"lead_id": lid, "field": None, "reason": "Thread identity or completeness unverified",
                                    "channel": channel, "thread_ts": parent, "sources": []})
            # An unresolved thread linked to this ID may supersede other threads.
            if thread.get("lead_id") == lid:
                uncertain["*"].append({"channel": channel, "thread_ts": parent})
            continue
        root = rows[0]["body"]
        seller_call = {}
        seller_ask = {}
        for row in rows:
            body = row["body"]
            ref = _source(channel, parent, row, root)
            key = (channel, row["ts"])
            prior = seen.get(key)
            if prior:
                if prior != ref:
                    uncertain["*"].append(ref)
                continue
            seen[key] = ref
            if CORRECTION.search(body):
                uncertain["*"].append(ref)
            # Ignore URLs when finding a different street in comp or forwarded material.
            stripped = re.sub(r"https?://[^\s>]+", " ", body)
            streets = list(ADDRESS_TOKEN.finditer(words(stripped)))
            alternate_property = bool(streets and not subject(profile, stripped))
            if alternate_property:
                uncertain["*"].append(ref)
            body_lines = [part.strip().strip("*").strip().rstrip(".").strip() for part in body.splitlines()]
            structured = (channel == UW_CHANNEL and
                          any(re.fullmatch(r"\d{1,2}/\d{1,2}(?:\.5)?", line) for line in body_lines) and
                          any(re.fullmatch(r"[\d,]+\s*(?:square feet|sf|sqft|sq ft)", line, re.I)
                              for line in body_lines))
            speaker_day = (row["author"], ref["at"][:10])
            if channel == UW_CHANNEL and row["author"] in UW_AUTHORS and not row["system"]:
                if re.fullmatch(r"(?:<@U[A-Z0-9]+(?:\|[^>]+)?>\s*)*(?:on the line|(?:seller|owner) (?:is )?on the (?:line|phone))[.! ]*", body, re.I):
                    seller_call[speaker_day] = ref
            for line in body_lines:
                line = re.sub(r"^(?:<@U[A-Z0-9]+(?:\|[^>]+)?>\s*)+|(?:\s*<@U[A-Z0-9]+(?:\|[^>]+)?>)+$", "", line).strip()
                if not line:
                    continue
                fields = _mentions(line)
                for native, marker in (("custom_fields.mortgage", r"\bmortgage balance\b"),
                                       ("custom_fields.reason_for_selling", r"\breason for selling\b"),
                                       ("custom_fields.property_condition", r"\b(?:property|seller[- ]reported) condition\b")):
                    if re.search(marker, line, re.I):
                        fields.add(native)
                facts = []
                if row["author"] in UW_AUTHORS and not row["system"] and not alternate_property and not CONTEXT.search(body):
                    facts = list(_line_values(line, datetime.fromisoformat(ref["at"]).year,
                                              underwriting=channel == UW_CHANNEL, structured=structured))
                    facts.extend(_seller_fields(line, ref["at"][:10]))
                    if channel == UW_CHANNEL and any(field == "asking_price" for field, _, _ in facts):
                        seller_ask[speaker_day] = ref
                    if speaker_day in seller_call and speaker_day in seller_ask:
                        report = CALL_OFFER.fullmatch(line)
                        if report:
                            hit = report if report["amount"] else re.fullmatch(MONEY, report["reaction_amount"], re.I)
                            if hit and _money(hit) is not None:
                                facts.append(("offer_amount", _money(hit), None))
                uncertain_fields = fields - {field for field, _, _ in facts}
                for field in uncertain_fields:
                    uncertain[field].append({**ref, "mentions_amount": bool(re.search(r"\$\s*\d|\d[\d,.]*\s*k\b|\d{4,}", line, re.I))})
                for field, value, delivery_date in facts:
                    if delivery_date:
                        try:
                            valid = date.fromisoformat(delivery_date) <= datetime.fromisoformat(ref["at"]).date()
                        except ValueError:
                            valid = False
                        if not valid:
                            uncertain[field].append(ref)
                            continue
                    source = ref
                    if field == "offer_amount" and CALL_OFFER.fullmatch(line):
                        source = {**ref, "seller_call_sources": [seller_call[speaker_day], seller_ask[speaker_day]]}
                    evidence = (value, source, delivery_date)
                    if evidence not in values[field]:
                        values[field].append(evidence)
    for field in sorted(set(values) | (set(uncertain) - {"*"})):
        observations = values[field]
        refs = [ref for _, ref, _ in observations]
        # An earlier request for a price is satisfied by a later affirmative answer.
        # A distinct older figure, or unclear pricing language after the answer, stays visible.
        last_observed = max((ref["ts"] for ref in refs), default="")
        questionable = [r for r in uncertain[field] if r.get("ts", "") >= last_observed or
                        r.get("mentions_amount")] + uncertain["*"]
        def hold(reason, extra=None):
            result["holds"].append({"lead_id": lid, "field": field, "reason": reason,
                                    "sources": refs + questionable, **(extra or {})})
        if field == "offer_amount":
            if uncertain["*"]:
                hold("Offer context contains a correction or unresolved property")
                continue
            for value, ref, delivery_date in observations:
                result["offers"].append({"lead_id": lid, "field": field, "value": value, "sources": [ref],
                                         "reported_at": ref["at"], "delivery_date": delivery_date})
            if questionable:
                hold("Other offer language does not establish a delivered seller-side offer")
            continue
        if questionable:
            hold("Price or property context requires review")
            continue
        distinct = set(value for value, _, _ in observations)
        if len(distinct) != 1:
            hold("Conflicting original values", {"evidence_values": sorted(distinct)})
            continue
        value = next(iter(distinct))
        current = _native_values(profile, field)
        if current is None:
            hold("Native field absent from profile", {"evidence_value": value})
            continue
        if current:
            if not all(v == value if isinstance(value, str) else same_number(v, value) for v in current):
                hold("Populated native value differs", {"native_values": current, "evidence_value": value})
            continue
        if field in FACT_LINES:
            corroborated, _ = property_record(profile, field, value)
            if corroborated is False:
                hold("Conflicting matched property facts", {"evidence_value": value})
                continue
        result["candidates"].append({"lead_id": lid, "field": field, "value": value, "sources": refs})
    return result
