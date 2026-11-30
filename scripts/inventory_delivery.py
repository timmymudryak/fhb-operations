"""Describe the actual sending lines, delivery states and owner-visible training routes."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone


def when(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def pairs(groups, purpose, since=None):
    """Count recipients within each property; senders must be two distinct configured acquisition lines."""
    eligible = []
    split = []
    examples = []
    for key, messages in groups.items():
        observed = [r for r in messages if since is None or when(r["at"]) >= since]
        human = [r for r in observed if r["purpose"] == "manual"]
        automated = [r for r in observed if r["purpose"] == purpose]
        if not human or not automated:
            continue
        eligible.append(key)
        choices = [(a, h) for a in automated for h in human if a["line"] != h["line"]]
        if choices:
            split.append(key)
            # Keep the closest observed pair in time to make the original events straightforward to verify.
            a, h = min(choices, key=lambda p: abs((when(p[0]["at"]) - when(p[1]["at"])).total_seconds()))
            examples.append((key, a, h, any(x["conversation"] and x["conversation"] == y["conversation"] for x, y in choices)))
    return eligible, split, examples


def routing(read, pt):
    cfg = read("-routing-settings")
    packet = read("-routing-delivery")
    if packet["configRead"] != cfg["read"]:
        raise ValueError("The actual sending lines must refer to the settings read with this capture")
    lines = {r["line"]: r for r in cfg["lines"]}
    acquisition = {k for k, r in lines.items() if r["role"] == "acquisitions"}
    all_rows = packet["rows"]
    if len(lines) != len(cfg["lines"]) or len({(r["kind"], r["id"]) for r in all_rows}) != len(all_rows):
        raise ValueError("The source contains a duplicate event or ambiguous sender")
    for event in all_rows:
        if not when(packet["from"]) <= when(event["at"]) < when(packet["until"]):
            raise ValueError("An event falls outside the fixed delivery window")
    texts = [r for r in all_rows if r["kind"] == "messages"]
    calls = [r for r in all_rows if r["kind"] == "calls"]
    if len(texts) + len(calls) != len(all_rows):
        raise ValueError("An event type needs its own treatment")
    outgoing = [r for r in texts if r["direction"] == "outbound" and not r["logged"]]
    delivered = [r for r in outgoing if r["status"] == "delivered"]
    names = {"manual": "Manual", "automation": "Automation", "bot": "Bot", "after_hours_first": "After-hours first response"}
    groups = defaultdict(list)
    for r in delivered:
        if r["line"] in acquisition and r["deal"] and r["recipientOnDeal"] is not None:
            groups[r["deal"], r["recipientOnDeal"]].append(r)
    eligible_total, split_total, post_total = set(), set(), set()
    examples = []
    table = []
    for purpose in sorted(({r["purpose"] for r in outgoing} - {"manual"}), key=lambda x: (x != "automation", x != "bot", x)):
        eligible, split, evidence = pairs(groups, purpose)
        post_eligible, post_split, _ = pairs(groups, purpose, when(cfg["ticketSent"]))
        eligible_total.update(eligible)
        split_total.update(split)
        post_total.update(post_split)
        examples.extend((purpose, key, a, h, same) for key, a, h, same in evidence)
        table.append(f"| {names.get(purpose, purpose)} and manual | {len(eligible)} | {len(split)} | {len({k[0] for k in split})} | {len(post_eligible)} | {len(post_split)} |")
    role_lines = [f"{r['label'].title()} {r['line']} ({r['marketingSource']})" for r in cfg["lines"] if r["marketingSource"]]
    fallback = ", ".join(r["label"].title() + " " + r["line"] for r in cfg["lines"] if r["fallback"])
    end = when(packet["until"]) - timedelta(seconds=1)
    out = ["## Which numbers actually reached the same recipient", "",
           f"Leo was read twice for calls and twice for texts from {pt(packet['from'])} through {pt(end.isoformat())}. The comparisons agreed across {len(texts):,} texts and {len(calls):,} calls. The earliest event returned was {pt(min(r['at'] for r in all_rows))}. This is the observed Leo history for the window.", "",
           f"Among delivered texts from configured acquisition numbers, {len(eligible_total)} property-and-recipient pairs received both a manual text and at least one automated category. On {len(split_total)} pairs across {len({k[0] for k in split_total})} properties, the sending number changed between categories. Each pair uses the same full destination and Leo deal ID. Different phones on the same deal are counted separately.", "",
           "| Message types | Pairs receiving both | Pairs with different numbers | Distinct properties with different numbers | Pairs receiving both after ticket | Different numbers after ticket |",
           "| --- | ---: | ---: | ---: | ---: | ---: |", *table, "",
           f"After the support ticket was opened, {len(post_total)} distinct pairs had both sends during the remaining window and different sending numbers. The counts by category can overlap. {sum(1 for *_, same in examples if same)} category-pairs also shared the same Leo conversation ID across the different sending numbers. Different conversation IDs can still reach the same phone. Actual delivery status is the provider’s status. Read receipt and human response are separate.", "",
           "| Routing example | Automated category and time (Pacific) | Actual sending line | Manual text time (Pacific) | Actual sending line |",
           "| --- | --- | --- | --- | --- |"]
    # Include one most recent observed pair in each category; avoid disclosing the recipient number.
    for purpose in ("automation", "bot", "after_hours_first"):
        bucket = [ex for ex in examples if ex[0] == purpose]
        if not bucket:
            continue
        _, key, a, h, _ = max(bucket, key=lambda ex: min(when(ex[2]["at"]), when(ex[3]["at"])))
        def sender(r):
            return lines[r["line"]]["label"].title() + " " + r["line"]
        out.append(f"| [Leo deal](https://leo.sm3marketing.com/leads/{key[0]}) | {names[purpose]} · {pt(a['at'])} | {sender(a)} | {pt(h['at'])} | {sender(h)} |")
    out += ["", f"Ticket #{cfg['ticket']} was {cfg['status'].lower()} at {pt(cfg['read'])}. Tim asked for a consistent regional acquisition number based on the property with a seller-area-code fallback. The last recorded support reply was {pt(cfg['supportReply'])}. {cfg['supportPosition']} [Support record]({cfg['ticketUrl']})", "",
            f"Phone settings showed {len(acquisition)} acquisition lines and {len(lines) - len(acquisition)} dispositions line. The configured acquisition fallback was {fallback}. Explicit marketing assignments were {', '.join(role_lines)}. {cfg['setupChecksPassed']} of {cfg['setupChecksTotal']} setup checks passed. {cfg['missingVendor']} had no assigned vendor number. Existing conversations and new threads can follow different rules. [Leo phone settings]({cfg['settingsUrl']})", "",
            "| Outbound text type | Delivered | Undelivered | Sent, delivery unconfirmed | Other |", "| --- | ---: | ---: | ---: | ---: |"]
    for purpose, label in names.items():
        states = Counter(r["status"] for r in outgoing if r["purpose"] == purpose)
        out.append(f"| {label} | {states['delivered']:,} | {states['undelivered']:,} | {states['sent']:,} | {sum(n for k,n in states.items() if k not in ('sent','delivered','undelivered')):,} |")
    out += ["", "| Call direction | Records | Completed with an answer timestamp | No answer | Voicemail status | Busy | Canceled | Failed |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    by_direction = sorted({r["direction"] for r in calls})
    for direction in by_direction:
        group = [r for r in calls if r["direction"] == direction]
        states = Counter(r["status"] for r in group)
        completed = sum(r["status"] == "completed" and r["answered"] for r in group)
        out.append(f"| {direction.title()} | {len(group):,} | {completed:,} | {states['no-answer']:,} | {states['voicemail']:,} | {states['busy']:,} | {states['canceled']:,} | {states['failed']:,} |")
    return out + ["", "An answered call can end in a voicemail system. A phone number’s configured region alone cannot establish that it was the nearest available number at the time of delivery.", ""]


def training(read, pt):
    p = read("-training-routes")
    docs = {x["id"]: x for x in p["documents"]}
    assignments = p["assignments"]
    if len(assignments) != p["assignmentCount"] or len({r["id"] for r in assignments}) != len(assignments):
        raise ValueError("The assignment population does not reconcile to the source")
    statuses = Counter(r["status"] for r in assignments)
    responsible = Counter(r["responsible"] for r in assignments)
    routes = Counter(r["destination"] for r in assignments)
    guide = p["guide"]
    if any(not s["doc"] or s["doc"] not in docs for s in guide):
        raise ValueError("A training guide pointer has no source document")
    live = [d for d in docs.values() if d["status"] == "Live"]
    rules = p["rules"]
    unique_rules = {r["id"] for r in rules}
    dated_live = [r for r in live if r["last_reviewed"]]
    out = ["## What the enrolled rep and manager can open", "",
           f"Checked the original procedure, change history and existing assignment rows against the installed copy at {pt(p['read'])}. The enrollment has {len(assignments)} assignments, {responsible['rep']} assigned to the rep and {responsible['manager']} to the manager. The source shows {statuses['Reviewed']} Reviewed, {statuses['Not Started']} Not Started and {statuses['Blocked']} Blocked. The manager’s existing feedback explicitly retires the old WAM training on {sum(r['retiredInFeedback'] for r in assignments)} blocked entries.", "",
           "| Existing resource route | Assignments | Verified destination |", "| --- | ---: | --- |"]
    descriptions = {
        "Training guide chapter": "The old archived reference opens the mapped chapter. Each responsible person could read its content.",
        "Procedure page": "Direct document route. The responsible account could see each linked document.",
        "Replacement access playbook": "The installed interface redirects the removed manager setup document to the rep-access playbook.",
        "No procedure link": "The source assignment has an empty procedure reference. Some activities use meetings, practice or other material."}
    for key, number in routes.most_common():
        group = [r for r in assignments if r["destination"] == key]
        if key in ("Training guide chapter", "Procedure page") and not all(r["ownerCanReadDocument"] for r in group):
            raise ValueError("A responsible user cannot open an expected training document")
        if key == "Training guide chapter" and any(r["storedStatus"] != "Archived" for r in group):
            raise ValueError("The historical training route changed")
        out.append(f"| {key} | {number} | {descriptions[key]} |")
    manager_only = sum(r["destination"] == "Procedure page" and r["responsible"] == "manager" and not r["visible"] for r in assignments)
    readable = sum(s["visibleToAllEnrolled"] and s["contentPresent"] for s in guide)
    out += ["", f"{readable} of {len(guide)} checked sections in {p['chapterCount']} training chapters returned content visible to the enrolled rep. {manager_only} direct manager resources were visible to the manager only.", "",
            f"The procedure review found {len(rules)} current guidance entries for {len(unique_rules)} of {len(docs)} original procedures, including {sum(d['id'] in unique_rules for d in live)} live procedures. They identify {len({(r['id'], line) for r in rules for line in r['lines']})} distinct source lines. Current guidance identifies Leo’s role, buyer-facing pricing and the exceptions for internal underwriting and retail listings.", "",
            f"Only {len(dated_live)} of {len(live)} live procedures has a populated last-reviewed date. The original change history contains {len(p['reviewEvents'])} reviewed events. A visible or published procedure can still have an unknown review date.", "",
            "| Dated evidence | Procedure | Current source status | Date entered |",
            "| --- | --- | --- | --- |"]
    for doc in sorted((r for r in docs.values() if r["last_reviewed"]), key=lambda d: d["title"]):
        out.append(f"| Last-reviewed field | {doc['title']} | {doc['status']} | {doc['last_reviewed']} |")
    for event in sorted(p["reviewEvents"], key=lambda r: r["at"]):
        out.append(f"| Review event | {event['title']} | {docs.get(event['document'], {}).get('status', 'Document absent from current export')} | {event['at'][:10]} |")
    return out + ["", "[[Training handoffs]] · [[Nucleus source reconciliation]]", ""]
