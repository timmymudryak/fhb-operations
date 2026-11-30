"""Explain which existing Leo configuration can produce a lead, reminder or reporting credit."""
from collections import Counter, defaultdict


def sections(setup, pt):
    campaigns = setup["campaigns"]
    endpoints = setup["intake"]
    tasks = setup["tasks"]
    by_deal = defaultdict(list)
    for task in tasks:
        if task["deal"]:
            by_deal[task["deal"]].append(task)
    repeated = [task for task in tasks if task["generic"]]
    generic_deals = {t["deal"] for t in repeated}
    only_generic = sum(all(t["generic"] for t in by_deal[k]) for k in generic_deals)
    origins = Counter(t["origin"] for t in repeated)
    boards = Counter(t["board"] for t in repeated)
    source_counts = ", ".join(f"{count} marked “{name}”" for name, count in sorted(origins.items()))
    board_counts = ", ".join(f"{count} on {name}" for name, count in sorted(boards.items()))

    intake = ["## How leads enter Leo", "",
              f"The CRM configuration was checked {pt(setup['ended'])}. It lists {len(endpoints)} incoming connections. "
              "A create connection opens a new lead. An update connection can also create a record when the seller cannot be matched. "
              "The provider’s configured default and the source ultimately stored on a lead can differ.", "",
              "| Incoming connection in Leo | Function | Status | Default vendor | Default source |",
              "| --- | --- | --- | --- | --- |"]
    for row in endpoints:
        intake.append(f"| {row['name']} | {row['kind']} | {row['status']} | {row['defaultVendor'] or 'Unspecified'} | {row['defaultSource'] or 'Unspecified'} |")
    intake += ["", "| Channel | Vendor | Active vendor | Configured sources | Months with a manual spend entry in 2026 |",
               "| --- | --- | --- | --- | ---: |"]
    spend = {r["name"]: r["monthsEntered"] for r in setup["spend"]}
    for v in setup["vendors"]:
        sources = ", ".join(s["name"] + ("" if s["active"] else " (inactive)") for s in v["sources"])
        intake.append(f"| {v['channel']} | {v['name']} | {'Yes' if v['active'] else 'No'} | {sources or 'None listed'} | {spend.get(v['name'], 'Outside budget list')} |")
    intake += ["", "The manual spend column covers values entered on Leo’s vendor budget screen. "
               "Google Ads delivery and bank payments have their own evidence. [[Marketing source and spend]]", ""]

    reminders = ["## How reminders and performance credit are generated", "",
                 f"Leo has {len(campaigns)} configured drip campaigns, {sum(c['active'] for c in campaigns)} active, "
                 f"with {sum(c['steps'] for c in campaigns)} steps. {sum('task' in c['channels'] for c in campaigns)} campaigns include a task step. "
                 f"{sum(bool(c['stage']) for c in campaigns)} have an explicit board and stage trigger. "
                 "A campaign without a stage trigger can have another entry path. Current enrollment and delivery require separate evidence.", "",
                 f"The open queue had {len(tasks)} tasks at this read. {len(repeated)} used the wording “follow up with seller/agent”, "
                 f"one on each of {len(generic_deals)} properties ({source_counts}, {board_counts}). "
                 f"On {only_generic} properties it was the only open task. The other {len(generic_deals) - only_generic} already had at least one additional task. "
                 "The n8n signed-file handoff reads this distinction. A campaign’s ability to create a task does not identify who originated a particular reminder.", "",
                 "| Campaign | Board and stage trigger | Steps | Channels in the configured sequence |",
                 "| --- | --- | ---: | --- |"]
    for c in campaigns:
        trigger = f"{c['board']} / {c['stage']}" if c["stage"] else "No stage trigger shown"
        reminders.append(f"| {c['name']} | {trigger} | {c['steps']} | {', '.join(c['channels'])} |")

    credits = setup["credit"]["rows"]
    if len(credits) != len({r["id"] for r in credits}):
        raise ValueError("Duplicate entry in the report credit history")
    metrics = Counter(row["metric"] for row in credits)
    summary = ", ".join(f"{count} {name}" for name, count in metrics.most_common())
    dates = sorted(r["dated"] for r in credits)
    if dates:
        endpoints = (pt(dates[0]).split(" ", 3)[:3], pt(dates[-1]).split(" ", 3)[:3])
        dates = " to ".join(dict.fromkeys(" ".join(d) for d in endpoints))
    else:
        dates = "No posted changes"
    reminders += ["", f"The report credits history returned {len(credits)} adjustments on {len({r['deal'] for r in credits})} distinct deals. "
                  f"Recorded dates in Pacific time were {dates}. The counts by metric were {summary}. The current owner and the person credited in a report can differ.",
                  "", f"For the {setup['goalPeriod']} goal period, acquisitions has {setup['goals']['acq']['configuredRows']} stored goal rows "
                  f"and dispositions has {setup['goals']['dispo']['configuredRows']}. These counts include saved monthly and rep-specific entries. "
                  "A target, an activity count, a transfer of credit and a funded receipt are distinct records.", ""]
    return intake, reminders
