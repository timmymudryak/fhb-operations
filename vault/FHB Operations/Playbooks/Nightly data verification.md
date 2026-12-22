---
owner_role: "Operations"
outcome: "See the latest covered records and the exceptions that still need proof"
kind: "playbook"
area: "Operations"
status: "reference"
tags: ["fhb/playbook", "area/operations"]
aliases: ["Nightly refresh", "Is the data current", "Backup coverage", "Data freshness"]
---

# Nightly data verification

Open the [private data finder](https://docs.google.com/spreadsheets/d/1TJqc28kJIxrdsglkDtr5DX0FRmaxcs3yWy-ISVhmycI/edit#gid=212210001). Read **Nightly** for the last checked time, scope and exceptions. Search **Current leads** by the exact Leo ID or property and confirm the unit before opening Leo. The original Finder, Audio, Threads, Files and Coverage tabs are dated evidence.

Ask FHB private knowledge to check the latest evidence for the exact deal. Compare the last completed sweep for each source to the source record's update time. A recent lead refresh does not prove its files or showings were checked at the same time.

1. Compare distinct native IDs and timestamps. Include archived leads. Match by stable ID before comparing counts. Preserve a previous row when a page fails or the source is unavailable.
2. Keep messages with no lead ID and unresolved matches separate. Group threads by conversation AND lead. Count the call, saved audio and available transcript separately. A link alone cannot prove the recording was saved.
3. Check [encrypted layers](https://github.com/timmymudryak/fhb-operations/releases?q=brain-layer) and the [last restore test](https://github.com/timmymudryak/fhb-operations/actions/workflows/recovery.yml). A successful report restore covers only the items listed in that run. Raw media recovery also requires the base and its complete sequence of layers.
4. Record counts, last successful time, missing IDs and failed reads separately. Unknowns stay blank. Retry the missing range from the last good point, then verify the saved values. Never delete unmatched history or assign a record by name alone.

This check updates evidence and the private index only. Keep recordings, contacts, financial details and credentials out of the notes. Leave owner, stage, offers, outreach, team tasks and sharing unchanged.
