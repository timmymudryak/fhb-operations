"""Compare the two complete Leo profile scans with its boards, roles, primary contacts and prior evidence."""
from collections import Counter


def sections(read, pt, reopened=None):
    leads, contacts, live = read("-portfolio-leads"), read("-portfolio-contacts"), read("")["leo"]
    for packet in (leads, contacts):
        if packet["changedPerPass"][-1:] != [0] or len({r["id"] for r in packet["profiles"]}) != len(packet["profiles"]):
            raise ValueError("The full profile list contains a duplicate or an unreconciled change")
    current = [r for r in leads["profiles"] if not r["archived"]]
    expected = {b["name"]: b["total"] for b in live["boards"]}
    if Counter(r["board"] for r in current) != expected:
        raise ValueError("The detailed deal population does not reconcile to all current boards")
    if len(contacts["profiles"]) != live["contacts"]["count"]:
        raise ValueError("The directory differs from the initial profile census")
    no_role = [r for r in current if not any(r["roles"].values())]
    active = [r for r in current if r["board"] == "Active Leads" and not r["roles"]["acquisitions"]]
    studied = read("-active-ownership")["rows"]
    if {r["id"] for r in studied} != {r["id"] for r in active} or not all(r["closedPages"] for r in studied):
        raise ValueError("The active-ownership review differs from the current acquisition population")
    people = contacts["profiles"]
    phone = sum(r["phones"]["count"] > 0 for r in people)
    email = sum(r["email"] for r in people)
    invisible = sum(r["phones"]["count"] > 0 and not r["listPhone"] for r in people)
    missing = sum(not r["email"] and not r["phones"]["count"] for r in people)
    if any(not r["roles"]["dispositions"] or not r["roles"]["transaction_coordinator"] for r in current if r["board"] == "Under Contract"):
        raise ValueError("The current signed-role coverage changed during the inventory")
    out = ["## What the complete Leo profiles show", "",
           f"The profile reads finished at {pt(leads['ended'])} for deals and {pt(contacts['ended'])} for the dispositions directory. The individual records reconcile to all {len(current):,} on-board properties, {len(leads['profiles']) - len(current)} archived property and {len(people):,} dispositions contacts. Both final checks for updates returned zero changes.", "",
           f"{len(no_role)} on-board properties have none of the four named operating roles. Their boards are " +
           ", ".join(f"{board} ({count})" for board, count in Counter(r["board"] for r in no_role).most_common()) +
           f". All {expected['Under Contract']} active signed properties have a named dispositions owner and a transaction coordinator.",
           "", f"Of {len(people):,} dispositions contacts, {phone:,} have a phone, {email:,} have email and {missing} have neither. {invisible:,} phones appeared on the individual profile while the corresponding list row showed no phone. This establishes a stored contact method only.", "",
           "### The two blank acquisitions roles on Active Leads", ""]
    for r in sorted(studied, key=lambda s: s["street"] or ""):
        # Match each finding to the actual historical field or completed contact result.
        historical = [n for n in r["notes"] if "[Previous CRM fields]" in n["body"] and "Action Event: dead" in n["body"]]
        if historical:
            note = historical[0]
            details = dict(line.split(": ", 1) for line in note["body"].splitlines() if ": " in line)
            other_roles = ", ".join(k.replace("_", " ") + " " + v for k, v in r["roles"].items() if v)
            out.append(f"- [{r['street']}, {r['city']}](https://leo.sm3marketing.com/leads/{r['id']}) is currently {r['stage']}. Its imported note records the prior sub-pipeline as {details.get('Sub-Pipeline')} with action {details.get('Action Event')} and loss date {details.get('Lost Date')}. Leo returned {len(r['tasks'])} tasks, {len(r['calls'])} calls and {len(r['messages'])} texts on this file. Other assigned roles are {other_roles}. The current and historical stages conflict. A new seller request is unverified.")
            if reopened:
                reread = next((item for item in reopened["rows"] if item["id"] == r["id"]), None)
                if reread and reread.get("historicalInbound"):
                    out[-1] = (f"- [{r['street']}, {r['city']}](https://leo.sm3marketing.com/leads/{r['id']}) has a blank acquisitions role and {other_roles} in other roles. "
                               + reread["explanation"] + " The current Leo file has no calls, texts or tasks.")
        elif r["source"] == "inbound_call" and not r["street"]:
            counts = Counter((x["direction"], x["status"]) for x in r["calls"])
            done = sum(bool(t["completed"]) for t in r["tasks"])
            inbound = sum(m["direction"] == "inbound" for m in r["messages"])
            out.append(f"- [Unidentified inbound caller](https://leo.sm3marketing.com/leads/{r['id']}) has no property or named operating role. The record shows {counts['inbound','no-answer']} missed inbound call, {counts['outbound','no-answer']} unanswered return calls, {inbound} inbound texts and {done} completed drip reminders. The last callback transcript recorded a full mailbox. Seller identity and property ownership remain unverified.")
        else:
            raise ValueError("An unassigned active file needs its own evidence interpretation")
    organic = [r for r in current if r["marketing"]["channel"] == "SEO/Organic"]
    source_blank = sum(not r["marketing"]["source"] for r in current)
    config = read("-setup")
    active_web = [r for r in config["intake"] if r["status"] == "active" and r["name"].lower().startswith("website")]
    out += ["", "### Website and source visibility", "",
            f"Of the {len(current):,} on-board profiles, {sum(r['marketing']['vendor'] == 'REI Deal Systems' for r in current):,} carry REI Deal Systems as vendor, {source_blank:,} lack the more specific source and {len(organic)} carry SEO/Organic. The configuration includes {len(active_web)} active website intake or update endpoints for fast-home-buyer.com. " +
            ("Both show blank default vendor and source." if len(active_web) == 2 and all(not x["defaultVendor"] and not x["defaultSource"] for x in active_web) else "Endpoint defaults are listed under How leads enter Leo.") +
            " The actual number of organic inquiries requires the origin website’s submission records. Configured endpoints and lead labels cannot supply that count.", "",
            "[[Leo portfolio inventory]] · [[Signed deal handoff report]]", ""]
    return out
