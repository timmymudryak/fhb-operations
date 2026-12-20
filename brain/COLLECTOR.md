# Oracle Leo evidence refresh

The private Oracle worker runs one bounded batch per invocation. Run it under the existing service identity with its read credential loaded by systemd. No scheduler or credentials are created here.

```python
from collector import collect, oracle_reader
from raw import Archive
archive = Archive(private_root)
try:
    counts = collect(archive, private_root, oracle_reader(), max_pages=8)
finally:
    archive.close()
```

- The service owns the 0700 directory. Keep the state database, holds, locks and evidence database off the public reader. Back up both databases together with existing encryption. Restore them together or restart collection with empty collector state against the recovered archive. Never put either database into source control.
- The read adapter uses the isolated leo_http.py reader on Oracle and uses only the systemd credential named `leo-read`. Pages are separated by at least 400 ms within the batch. The reader handles HTTP backoff. One collector holds a nonblocking lock at a time.
- Leads including archived leads, messages including logged ones, notes, all task statuses, appointments from 1970 onward and retrades rotate through 100-row pages. After each completed lead, message or note traversal, the next pass starts two hours before that traversal began. The other feeds repeat in full. Changes to delivery status and existing voice memo text are retained along with the original message and thread fields when Leo supplies them. No thread is guessed for logged messages. No calls API, recording fetch or transcription occurs here.
- Property links require an exact native lead UUID. A message with its own valid ID and an explicitly empty lead remains private and unassigned. Conflicting identities stay on hold. The separate audio collector can preserve unassigned recordings. A lead discovery schedules its full profile, verified primary contact, native files and showings. Later changes can accelerate a refresh. Detail pages are eligible again after a day. Actual lag depends on the page budget and queue. Lead-specific responses use the requested ID and reject contradictory IDs. Native lists reaching 500 items or indicating more on an unpageable endpoint are flagged.
- File bytes require native tenant, lead and file IDs in the exact approved HTTPS storage path, a signed query, and a matching positive byte count. No redirects, proxies or Leo headers are passed. Each batch permits four attempts and 16 MiB in total. Already archived file IDs skip download. Failed or oversized files stay on hold. Budget deferrals resume from the last handled ID on a fresh listing. A later sweep covers newly inserted lower IDs. Signed URLs and credential fields are removed before archiving row data.
- Collector progress commits after archive writes. On interruption the affected page retries on its next turn. Archive deduplication makes replay safe. Missing records never imply deletion. No writes to Leo or messages to staff occur here.

Only return aggregate counts to n8n. `baselines` measures the number of the six feeds that reached a terminal page at least once. `due` counts ready detail jobs. `added` counts revisions, including separate metadata and binary receipts. `open_holds` counts distinct unclosed exceptions in the private `collector.sqlite` holds table. Inspect that table for identity, coverage, size or read failures. A successful batch alone never establishes full coverage.

Offline verification from the repository root uses `python3 -B -m unittest brain.test_collector -v`. All transport responses are synthetic.
