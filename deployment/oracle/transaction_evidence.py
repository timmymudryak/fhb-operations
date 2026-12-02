"""Read Leo transaction evidence. The caller stores the result privately and owns the checkpoint."""

from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta, timezone
from hashlib import sha256
import json
import re

from cris_handoffs import instant, pages
import original_evidence as originals

UNSET = object()

HISTORY_BATCH = 48
VERSION = 1
FIELDS = {
    "list_price": re.compile(r"\b(?:mls|list(?:ing)? price|relist\w*|delist\w*|price (?:change|cut|reduction)|off (?:the )?market)\b", re.I),
    "closing_date": re.compile(r"\b(?:clos(?:e|es|ed|ing)|settlement|postpon\w*|reschedul\w*|extension)\b", re.I),
}
DOCUMENTS = (
    ("agreement", re.compile(r"\b(?:contract|agreement|psa|assignment|novation|addendum|amendment|counteroffer)\b", re.I)),
    ("title or funds", re.compile(r"\b(?:escrow|emd|earnest|payoff|settlement|closing disclosure|hud|alta|wire|lender)\b", re.I)),
    ("listing", re.compile(r"\b(?:listing|mls)\b", re.I)),
)
PRICE = r"\$(?P<price>(?:[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d*))(?:\.00)?"
DAY = r"(?P<day>20\d{2}-\d{2}-\d{2})"
POST_CONTRACT = {"transaction", "closed", "cancelled"}
# Review-only: a factual-looking communication can locate the original instrument.
# These phrases do not distinguish an executed original from a summary or a copy.
REVIEW_FIELDS = {
    "official payoff": re.compile(r"\b(?:payoff (?:letter|statement|quote) (?:attached|received)|(?:attached|received) (?:the )?(?:official |lender.s )?payoff (?:letter|statement|quote))\b", re.I),
    "end-buyer earnest money": re.compile(r"\b(?:end[- ]buyer(?:.s)? (?:emd|earnest money) (?:cleared|received|deposited)|received (?:the )?end[- ]buyer(?:.s)? (?:emd|earnest money))\b", re.I),
    "executed terms": re.compile(r"\b(?:fully executed (?:agreement|contract|addendum|assignment)|(?:agreement|addendum|contract) (?:is |was )?fully executed)\b", re.I),
    "funding or settlement": re.compile(r"\b(?:final (?:closing disclosure|settlement statement)|(?:wire|proceeds) (?:received|disbursed)|loan (?:has )?funded)\b", re.I),
}


def blank(value):
    return value is None or isinstance(value, str) and not value.strip()


def normalized(text):
    return " ".join(re.findall(r"[\w#]+", str(text or "").casefold()))


def source(source_type, row_id, when):
    return {"kind": source_type, "id": row_id, "at": when}


def address_forms(profile):
    lead = profile["lead"]
    street = normalized(lead.get("property_line1"))
    city = normalized(lead.get("property_city"))
    state = normalized(lead.get("property_state"))
    unit = normalized(lead.get("property_unit"))
    if not street or not street[0].isdigit() or not city or len(state) != 2:
        return set()
    if unit:
        # Explicit units remain mandatory even if the displayed street omits them.
        number = re.sub(r"^(?:(?:unit|suite|apt|apartment)\s*|#\s*)", "", unit)
        if not number:
            return set()
        suffix = r"(?:\b(?:unit|suite|apt|apartment)\s*|#\s*)" + re.escape(number) + r"$"
        if not re.search(suffix, street):
            street += " unit " + number
    full = f"{street} {city} {state}"
    postal = normalized(lead.get("property_zip"))
    return {full, full + " " + postal} if postal else {full}


def recognize(text, addresses):
    """Accept a whole, self-contained original statement, never an excerpt embedded in prose."""
    endings = (
        ("list_price", rf"(?P<address>.+?) is (?:now )?(?:listed|live|active) on (?:the )?MLS at {PRICE}"),
        ("closing_date", rf"(?:the )?seller(?:'s|’s)? closing for (?P<address>.+?) is (?:confirmed|scheduled) for {DAY}"),
    )
    for field, pattern in endings:
        if field == "list_price":
            pattern += r"(?:[.;]\s*MLS\s*(?:#|ID\s*:?\s*)\s*(?P<mls>[a-z0-9][a-z0-9-]{2,19}))?"
        match = re.fullmatch(pattern + r"[.!]?", (text or "").strip(), re.I)
        if not match or normalized(match["address"]) not in addresses:
            continue
        if field == "list_price":
            return field, int(match["price"].replace(",", "")), match["mls"]
        try:
            return field, date.fromisoformat(match["day"]).isoformat(), None
        except ValueError:
            return None
    return None


def seller_permission(profile, messages, value, start, broker_at):
    seller = profile["contact"]["id"]
    phones = {p["e164"] for p in profile.get("phones", []) if p.get("e164") and p.get("is_primary") is True and not p.get("bad_at")}
    addresses = address_forms(profile)
    found = []
    for row in messages:
        if (row.get("contactId") != seller or row.get("direction") != "inbound" or row.get("status") != "received"
                or not row.get("conversationId") or row.get("fromE164") not in phones or not row.get("toE164")
                or row["fromE164"] == row["toE164"] or row.get("purpose") == "automation"
                or any(row.get(k) for k in ("logged", "isReaction", "isOptOut"))):
            continue
        wording = rf"I (?:authorize|approve) (?:the )?(?:MLS )?listing (?:of|for) (?P<address>.+?) at {PRICE}[.!]?"
        match = re.fullmatch(wording, (row.get("body") or "").strip(), re.I)
        if not match or normalized(match["address"]) not in addresses or int(match["price"].replace(",", "")) != value:
            continue
        at = instant(row.get("createdAt"))
        if at and start <= at <= broker_at:
            ref = source("Leo seller authorization", row["id"], row["createdAt"])
            ref["sha256"] = sha256(row["body"].encode()).hexdigest()
            found.append((at, ref))
    return max(found, key=lambda pair: pair[0], default=(None, None))[1]


def fingerprint(item):
    fields = ("lead_id", "property_address", "contact_id", "professional_contact_id", "seller_id", "field", "value", "before", "event_at", "mls_id", "sources")
    payload = {name: item.get(name) for name in fields}
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def professional(fetch, profile, row, field, contacts):
    contact_id = row.get("contactId")
    primary = profile.get("contact", {}).get("id")
    if not contact_id or not primary or primary != profile["lead"].get("contact_id") or primary == contact_id:
        return False
    role = "realtor" if field == "list_price" else "title"
    matches = [item for item in profile.get("related_contacts", []) if item.get("contact_id") == contact_id]
    if len(matches) != 1 or matches[0].get("role") != role or matches[0].get("side") not in {"seller", "both"}:
        return False
    if contact_id not in contacts:
        contact = fetch("leo_contact_get", {"id": contact_id})["contact"]
        if contact.get("id") != contact_id:
            raise ValueError("Contact readback identity mismatch")
        contacts[contact_id] = contact
    contact = contacts[contact_id]
    phones = {p["e164"] for p in contact.get("phones", []) if p.get("e164") and not p.get("badAt")}
    seller_phones = {p["e164"] for p in profile.get("phones", []) if p.get("e164")}
    expected_name = normalized(matches[0].get("full_name"))
    link_email = (matches[0].get("email") or "").strip().casefold()
    contact_email = (contact.get("email") or "").strip().casefold()
    return bool(contact.get("contactType") == role and expected_name and normalized(contact.get("fullName")) == expected_name
                and (not link_email or not contact_email or link_email == contact_email)
                and row.get("fromE164") in phones - seller_phones and row.get("toE164") and row["fromE164"] != row["toE164"])


def rotation(ids, after, size):
    ids = sorted(ids)
    start = bisect_right(ids, after)
    cycle = ids[start:] + ids[:start]
    return cycle[:size]


def field_context(field, text):
    # Short follow-ups like "that changed" can invalidate the immediately preceding proof.
    return bool(FIELDS[field].search(text or "") or re.search(
        r"\b(?:cancel\w*|terminat\w*|amend\w*|scratch that|wrong (?:date|price|address)|correction|disregard|fell through|changed)\b",
        text or "", re.I))


def document_index(files):
    index = []
    for row in files:
        if not row.get("id"):
            raise ValueError("Document is missing its identifier")
        name = re.sub(r"[_-]+", " ", row.get("name") or "")
        categories = [kind for kind, pattern in DOCUMENTS if pattern.search(name)]
        if categories:
            index.append({**source("Leo file", row["id"], row.get("created_at")), "categories": categories})
    return sorted(index, key=lambda ref: ref["id"])


def indexed_rows(fetch, lid, data, params):
    items = pages(fetch, f"leo_{data}_list", {"lead_id": lid, "limit": 100, **params}, data)
    grouped = {}
    for row in items:
        if row.get("leadId") != lid:
            continue  # Conversations may carry messages explicitly filed to another lead.
        key = row.get("id")
        if not key or key in grouped and grouped[key] != row:
            raise ValueError("Source identity or pagination changed")
        grouped[key] = row
    return list(grouped.values())


def examine(fetch, lid, now, catalog=UNSET, previous=None):
    profile = fetch("leo_lead_get", {"id": lid})
    lead = profile["lead"]
    if profile.get("lead_id") != lid or lead.get("id") != lid:
        raise ValueError("Lead readback identity mismatch")
    board = profile["board"]["kind"]
    docs = fetch("leo_lead_files_list", {"id": lid})
    if docs.get("next_cursor") or len(docs["files"]) >= 500:
        raise ValueError("File list may be incomplete")
    if catalog is UNSET:
        catalog = originals.host_catalog()
    file_records, original_counts = originals.reconcile(lid, docs["files"], catalog, (previous or {}).get("originals", {}))
    original_readbacks = originals.readback_status(catalog, file_records, profile) if catalog else []
    files = document_index(docs["files"])
    messages = indexed_rows(fetch, lid, "messages", {"include_logged": "true"})
    notes = indexed_rows(fetch, lid, "notes", {})
    calls = indexed_rows(fetch, lid, "calls", {"include": "transcript"})
    context = [(source("Leo message", r["id"], r.get("createdAt")), r.get("body")) for r in messages]
    context.extend((source("Leo voice memo transcript", r["id"], r.get("createdAt")), r["transcript"]) for r in messages if r.get("transcript"))
    context.extend((source("Leo note", r["id"], r.get("editedAt") or r.get("createdAt")), r.get("body")) for r in notes)
    context.extend((source("Leo call transcript", r["id"], r.get("startedAt")), r["transcript"]) for r in calls if r.get("transcript"))
    recognized = defaultdict(list)
    contacts = {}
    holds, candidates = [], []
    addresses = address_forms(profile)
    if board in POST_CONTRACT:
        for topic, pattern in REVIEW_FIELDS.items():
            refs = [ref for ref, body in context if pattern.search(body or "")]
            if refs:
                holds.append({"topic": topic, "reason": "Communication mentions transaction evidence; original instrument or receipt required",
                              "sources": sorted(refs, key=lambda ref: (ref["kind"], ref["id"]))})
    for row in messages:
        # Only direct, successfully received professional correspondence can propose a native value.
        if (row.get("direction") != "inbound" or row.get("status") != "received" or not row.get("conversationId")
                or any(row.get(flag) for flag in ("logged", "isReaction", "isOptOut"))
                or row.get("purpose") == "automation"):
            continue
        finding = recognize(row.get("body"), addresses)
        if not finding:
            continue
        field, value, mls_id = finding
        ref = source("Leo message", row["id"], row.get("createdAt"))
        at = instant(ref["at"])
        if not at or at > now or not professional(fetch, profile, row, field, contacts):
            holds.append({"field": field, "reason": "Original date or linked professional identity unverified", "sources": [ref]})
            continue
        ref["sha256"] = sha256(row["body"].encode("utf-8")).hexdigest()
        recognized[field].append((value, at, ref, row["contactId"], row["conversationId"], mls_id))
    for field, facts in recognized.items():
        value, at, _, author, _, mls_id = max(facts, key=lambda fact: fact[1])
        refs = sorted((fact[2] for fact in facts), key=lambda ref: ref["id"])
        fact_ids = {ref["id"] for ref in refs}
        possible_changes = [ref for ref, body in context if ref["id"] not in fact_ids and field_context(field, body)
                            and (not ref["at"] or instant(ref["at"]) >= at)]
        # Leo can put replies in the same professional conversation on another lead.
        # The lead-filter alone cannot exclude a later correction or reversal there.
        threads = defaultdict(set)
        for _, _, _, contact_id, conversation, _ in facts:
            threads[contact_id].add(conversation)
        for contact_id, conversations in threads.items():
            replies = pages(fetch, "leo_messages_list", {"contact_id": contact_id, "since": at.isoformat(),
                            "include_logged": "true", "limit": 100}, "messages")
            for reply in replies:
                if (reply.get("leadId") != lid and reply.get("conversationId") in conversations
                        and field_context(field, reply.get("body"))):
                    if not reply.get("id") or not reply.get("createdAt"):
                        raise ValueError("Unidentifiable related conversation evidence")
                    possible_changes.append(source("Leo related conversation", reply["id"], reply["createdAt"]))
        relevant_files = {"listing", "agreement"} if field == "list_price" else {"agreement", "title or funds"}
        possible_changes.extend(ref for ref in files if relevant_files.intersection(ref["categories"])
                                and (not ref["at"] or instant(ref["at"]) >= at))
        unresolved = [entry for entry in file_records.values() if entry["review_state"] not in {originals.REVIEWED, originals.METADATA}]
        other_ids = {ref["id"] for ref in possible_changes}
        for entry in unresolved:
            if entry["file_id"] not in other_ids and (entry["review_state"] == originals.CHANGED
                    or not entry["uploaded_at"] or instant(entry["uploaded_at"]) >= at):
                possible_changes.append(source("Leo unreviewed original", entry["file_id"], entry["uploaded_at"]))
        why = None
        permission = None
        if field == "list_price":
            permission = seller_permission(profile, messages, value, at - timedelta(days=7), at)
        if permission:
            refs.append(permission)
            permission_at = instant(permission["at"])
            permission_thread = next(r["conversationId"] for r in messages if r["id"] == permission["id"])
            possible_changes.extend(ref for ref, body in context if ref["id"] not in fact_ids | {permission["id"]}
                                    and field_context(field, body) and ref["at"] and permission_at <= instant(ref["at"]) < at)
            possible_changes.extend(ref for ref in files if relevant_files.intersection(ref["categories"])
                                    and ref["at"] and permission_at <= instant(ref["at"]) < at)
            # A seller can revoke authority, including between consent and the listing going live.
            seller_stream = pages(fetch, "leo_messages_list", {"contact_id": profile["contact"]["id"],
                                  "since": permission["at"], "include_logged": "true", "limit": 100}, "messages")
            for reply in seller_stream:
                if (reply.get("id") != permission["id"] and reply.get("contactId") == profile["contact"]["id"]
                        and (reply.get("leadId") == lid or reply.get("conversationId") == permission_thread)
                        and (field_context(field, reply.get("body")) or field_context(field, reply.get("transcript"))
                             or re.search(r"\b(?:revoke|stop|pause|withdraw|hold|wait|do not|don.t)\b", reply.get("body") or "", re.I))
                        and (not reply.get("createdAt") or instant(reply["createdAt"]) >= permission_at)):
                    if not reply.get("id"):
                        raise ValueError("Unidentifiable seller response")
                    possible_changes.append(source("Leo seller conversation", reply["id"], reply.get("createdAt")))
        if len({(fact[0], fact[5]) for fact in facts}) > 1 or possible_changes:
            why = "Differing values or later evidence requires reconciliation"
        elif board != "transaction" or lead.get("archived_at"):
            why = "Historical or off-board evidence needs its original effective period verified"
        elif field == "closing_date" and date.fromisoformat(value) <= now.date():
            why = "A past or same-day schedule cannot establish the actual closing date"
        elif field == "closing_date":
            why = "Seller schedule only; native closing-date semantics require the authoritative contract or closing record"
        elif not mls_id or not any(c.isdigit() for c in mls_id) or now - at > timedelta(hours=24) or not permission:
            why = "Fresh broker MLS identification and matching written primary seller authorization required"
        elif field not in lead:
            why = "Native field unavailable in current profile"
        elif not blank(lead[field]):
            if not isinstance(lead[field], bool) and str(lead[field]) == str(value):
                continue
            why = "Native value is already populated and protected"
        item = {"field": field, "value": value, "before": lead.get(field), "event_at": at.isoformat(),
                "contact_id": profile["contact"]["id"], "professional_contact_id": author,
                "seller_id": profile["contact"]["id"], "mls_id": mls_id,
                "sources": sorted(refs + possible_changes, key=lambda ref: (ref["kind"], ref["id"]))}
        if why:
            holds.append({**item, "reason": why})
        else:
            candidates.append(item)
    if catalog:
        groups = defaultdict(list)
        for entry in sorted(file_records.values(), key=lambda row: row["file_id"]):
            state = entry["review_state"]
            if state != originals.REVIEWED:
                groups[state].append({**source("Leo file", entry["file_id"], entry["uploaded_at"]), "sha256": entry.get("sha256")})
        for state, refs in groups.items():
            holds.append({"reason": "Original document review status", "document_status": state, "sources": refs})
    elif files:
        holds.append({"reason": "Original catalog unavailable; source pages not verified in this run", "sources": files})
    counts = {"messages": len(messages), "notes": len(notes), "calls": len(calls),
              "transcripts": sum(bool(row.get("transcript")) for row in calls),
              "files": len(docs["files"]), "indexed_documents": len(files)}
    counts.update({"original_" + key: value for key, value in original_counts.items()})
    common = {"lead_id": lid, "property_address": profile.get("property_address")}
    candidates = [{**common, **item} for item in candidates]
    for item in candidates:
        item["fingerprint"] = fingerprint(item)
    return {"checked": now.isoformat(), "counts": counts, "board": board,
            "originals": file_records, "original_field_readbacks": original_readbacks,
            "original_catalog_sha256": catalog["catalog_sha256"] if catalog else None, "candidates": candidates, "holds": [{**common, **item} for item in holds]}


def refresh_candidate(fetch, now, candidate):
    """Return identical, currently supported evidence for a blank field, or None. No writes."""
    if (candidate.get("field") != "list_price" or not candidate.get("lead_id") or not candidate.get("fingerprint")
            or candidate["fingerprint"] != fingerprint(candidate)):
        return None
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("The scanner needs an absolute check time")
    current = examine(fetch, candidate["lead_id"], now.astimezone(timezone.utc))
    return next((item for item in current["candidates"] if item["fingerprint"] == candidate["fingerprint"]), None)


def scan(fetch, now, previous):
    """Scan live transactions, outstanding proposals and a fair rotating slice of all other leads."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("The scanner needs an absolute check time")
    now = now.astimezone(timezone.utc)
    if previous and previous.get("version") != VERSION:
        raise ValueError("Unknown transaction checkpoint version")
    prior_cursor = previous.get("cursor", "")
    ledger = dict(previous.get("ledger", {}))
    checked, errors = [], []
    totals = defaultdict(int)
    population = set()
    live, batch, selected = [], [], []
    native_board = set()
    catalog = None
    try:
        catalog = originals.host_catalog()
        rows = pages(fetch, "leo_leads_list", {"archived": "any", "limit": 200}, "leads")
        # Leo orders by last update. An edit mid-walk can move an unseen lead ahead
        # of the paginated cursor. Repeat from the scan start and merge the delta.
        delta = pages(fetch, "leo_leads_list", {"archived": "any", "updated_since": now.isoformat(), "limit": 200}, "leads")
        enumeration = {}
        for row in rows:
            lid = row.get("id")
            if not lid or not row.get("boardKind") or lid in enumeration and enumeration[lid] != row:
                raise ValueError("Portfolio identity or pagination changed")
            enumeration[lid] = row
        for row in delta:
            if not row.get("id") or not row.get("boardKind"):
                raise ValueError("Incomplete portfolio delta")
            enumeration[row["id"]] = row
        population = set(enumeration)
        reported = fetch("leo_reports_active_deals", {})["deals"]
        native_board = {row["lead_id"] for row in reported}
        if not native_board <= population:
            raise ValueError("Native active-deal report disagrees with current portfolio")
        live = sorted(lid for lid, row in enumeration.items() if row["boardKind"] == "transaction" and not row.get("archivedAt"))
        live_set = set(live) | native_board
        batch = rotation(population - live_set, prior_cursor, HISTORY_BATCH)
        proposals = {lid for lid, entry in ledger.items() if entry.get("candidates")} & population
        selected = sorted(live_set | proposals | set(batch))
        for lid in selected:
            try:
                entry = examine(fetch, lid, now, catalog, ledger.get(lid))
                ledger[lid] = entry
                checked.append(lid)
                for kind, count in entry["counts"].items():
                    totals[kind] += count
            except (KeyError, TypeError, ValueError, RuntimeError, OSError) as error:
                errors.append({"lead_id": lid, "error_type": type(error).__name__})
        ledger = {lid: entry for lid, entry in ledger.items() if lid in population}
    except (KeyError, TypeError, ValueError, RuntimeError, OSError) as error:
        errors.append({"area": "portfolio enumeration", "error_type": type(error).__name__})
    complete = not errors
    return {
        "version": VERSION, "cursor": batch[-1] if complete and batch else prior_cursor,
        "coverage": {"complete": complete, "portfolio": len(population), "active_transactions": len(live),
                     "native_active_deal_report": len(native_board), "historical_selected": len(batch), "selected": len(selected), "checked": len(checked),
                     "portfolio_reviewed_to_date": len(ledger), "source_counts_this_run": dict(totals),
                     "original_catalog": {"sha256": catalog["catalog_sha256"], "counts": catalog["counts"]}
                                        if catalog else {"status": "not_enrolled"},
                     "limits": "Only a broker-reported current MLS list price with written seller authorization can advance. Seller closing schedules and original-document references are review-only."},
        "errors": errors, "ledger": ledger,
        "candidates": [item for lid in checked for item in ledger[lid]["candidates"]] if complete else [],
        "holds": [dict(item, last_checked=entry["checked"]) for _, entry in sorted(ledger.items()) for item in entry["holds"]],
    }
