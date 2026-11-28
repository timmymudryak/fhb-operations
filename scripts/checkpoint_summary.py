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
    active, parked, missing = extract(signed_report, r"^\*\*(\d+) active transactions · (\d+) parked files · (\d+) missing a dispositions or TC assignment\.\*\*$")
    generic, parked_without_task = extract(signed_report, r"^(\d+) active deals have only the generic reminder\. (\d+) parked files have no task\.")
    rows = [
        ("Open tasks", opened), ("Overdue tasks", overdue), ("Tasks without a named owner", ownerless),
        ("Tasks without a deadline", undated), ("Active transactions", active),
        ("Active transactions with only a generic reminder", generic),
        ("Transactions missing a dispositions or TC assignment", missing),
        ("Parked transactions", parked), ("Parked transactions with no open task", parked_without_task),
    ]
    if "Generic-reminder review:" in signed_report:
        count, tim, cris, prepare, waiting = extract(signed_report, r"Generic-reminder review: (\d+) files · (\d+) Tim decision · (\d+) Cris intervention · (\d+) preparing terms · (\d+) needing evidence review")
        if count != generic or tim + cris + prepare + waiting > count:
            raise ValueError("Signed-deal intervention counts do not reconcile.")
        rows.extend([("Signed generic-reminder files needing Tim", tim),
                     ("Signed generic-reminder files needing Cris to intervene", cris),
                     ("Signed files preparing terms for a decision", prepare),
                     ("Generic-reminder files needing a new evidence review", waiting)])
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
