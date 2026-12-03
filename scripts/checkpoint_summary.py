"""Build the GitHub run summary from the same two reports shown in Obsidian."""
import re


def extract(report, pattern):
    result = re.search(pattern, report, re.MULTILINE)
    if result is None:
        raise ValueError("The report format changed. Review the hosted summary before publishing counts.")
    return tuple(int(number) for number in result.groups())


def render(task_report, signed_report):
    opened, overdue, ownerless, undated = extract(
        task_report, r"^\*\*(\d+) open · (\d+) overdue at capture · (\d+) without a named owner · (\d+) without a due date\.\*\*$")
    active, parked, missing = extract(signed_report, r"^\*\*(\d+) active transactions · (\d+) parked files · (\d+) (?:with a blank native dispositions or TC field|missing a dispositions or TC assignment)\.\*\*$")
    generic, parked_without_task = extract(signed_report, r"^(\d+) active deals have only the generic reminder\. (\d+) parked files have no task\.")
    rows = [
        ("Open tasks", opened), ("Overdue tasks", overdue), ("Tasks without a named owner", ownerless),
        ("Tasks without a deadline", undated), ("Active transactions", active),
        ("Active transactions with only a generic reminder", generic),
        ("Transactions with a blank native dispositions or TC field", missing),
        ("Parked transactions", parked), ("Parked transactions with no open task", parked_without_task),
    ]
    if "Generic-reminder review:" in signed_report:
        count, tim, cris, prepare, waiting = extract(signed_report, r"Generic-reminder review: (\d+) files · (\d+) Tim decision · (\d+) Cris intervention · (\d+) preparing terms · (\d+) needing evidence review")
        continued = re.search(r"^(\d+) previously reviewed files also remain under review\.", signed_report, re.MULTILINE)
        monitored = count + (int(continued.group(1)) if continued else 0)
        # A reviewed file can have a primary and an additional owner decision.
        # Files awaiting fresh evidence are excluded from every verified route.
        if count != generic or max(tim, cris, prepare) + waiting > monitored:
            raise ValueError("Signed-deal intervention counts do not reconcile.")
        if "The person doing routine coordination" in signed_report:
            for heading, expected in (("Tim’s decision queue", tim), ("Cris’s intervention queue", cris)):
                section = re.search(r"^## " + re.escape(heading) + r"\n(.*?)(?=^## |\Z)", signed_report, re.MULTILINE | re.DOTALL)
                ids = set(re.findall(r"^\| \[.*?\]\(https://leo\.sm3marketing\.com/leads/([a-zA-Z0-9-]+)\) \|", section.group(1), re.MULTILINE)) if section else set()
                if len(ids) != expected:
                    raise ValueError(heading + " does not match its reported number of distinct files.")
        rows.extend([("Monitored signed files needing Tim", tim),
                     ("Monitored signed files needing Cris to intervene", cris),
                     ("Signed files preparing terms for a decision", prepare),
                     ("Monitored signed files needing a new evidence review", waiting)])
    if "This snapshot has no dated case review." in task_report:
        review = "This checkpoint predates the detailed overdue-task review."
    else:
        matched, total, unchecked = extract(task_report, r"(\d+) of (\d+) currently overdue tasks still match their reviewed file, task ID, wording, deadline and owners\. (\d+) overdue tasks need a fresh case review")
        if total != overdue or matched + unchecked != total:
            raise ValueError("Task review coverage does not reconcile to the overdue total.")
        section = task_report.split("## Which overdue items need Tim or Cris?\n", 1)[1].split("## Holds recorded in the earlier review", 1)[0]
        owners = {"Tim": set(), "Cris": set()}
        for record, owner in re.findall(r"^\| \[.*?\]\(https://leo\.sm3marketing\.com/leads/([a-zA-Z0-9-]+)\) \| (Tim|Cris) \|", section, re.MULTILINE):
            owners[owner].add(record)
        rows.extend([("Overdue tasks matched to a dated case review", matched),
                     ("Overdue tasks needing a fresh case review", unchecked),
                     ("Reviewed overdue files routed to Tim", len(owners["Tim"])),
                     ("Reviewed overdue files routed to Cris", len(owners["Cris"]))])
        review = "Owner counts cover overdue tasks with a matching dated review. Each file counts once per owner."
    return "\n".join(["## Operations at the saved Leo capture", "", "| Measure | Count |", "| --- | ---: |",
                      *(f"| {measure} | {count} |" for measure, count in rows), "", review, ""])
