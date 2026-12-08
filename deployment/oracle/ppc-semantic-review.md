# Private transcript review for PPC

The existing nightly rules grade cases that meet their evidence tests. This optional adapter can suggest a grade for ordinary conversations those rules could not interpret. It reads existing, identity-checked Leo records and returns an advisory result. It has no Leo, HighLevel or Slack client and cannot change a stage, send an alert or generate a transcript.

**Current availability.** During the December 7 cutover check, Oracle had no enrolled reviewer, no model listening on the existing desk's loopback port and no local copy of the desk's model or inference executable at their configured paths. No paid endpoint was contacted. The tests use synthetic conversations and a simulated model response. Actual model accuracy and capacity on Oracle have yet to be measured.

## Connecting the guard

Instantiate one `SemanticReviewer.from_enrollment()` per nightly process. The existing guard retains deal identity, protected stages, accepted human decisions and all mutation authority. After ordinary rules hold a file, call `reviewer.review(lead_id, streams, since, verified_refs=proof)` with complete native call, message and note streams for that lead and a time-zone-aware lower bound. `proof` contains the attributable `(kind, native_id)` pairs, where kind is `calls`, `messages` or `notes`. The native record's `leadId`, date and speaker attribution must match. Supply the original source window that covers the decision, including any earlier material decision and later contacts that could supersede it. The adapter cannot detect events the caller withheld.

- A **proposal** identifies a candidate stage. The citations tie the exact speaker, record ID, original timestamp, turn, quoted text offsets and hashes to the saved native source. A fresh read can reproduce them. These checks establish where the words appeared. An advisory proposal cannot release a write.
- **Unresolved** means the enrolled model read the window and cited evidence of a conflict, hypothetical or insufficiently established outcome. Keep the existing stage.
- A **coverage gap** means review could not be completed. Examples include unenrolled or unavailable inference, unverified speakers, missing answered-call transcripts, input limits and rejected model citations. Missing analysis is never counted as a completed review.

The adapter sends only the eligible text, native IDs, verified roles and timestamps to a fixed loopback endpoint. It excludes phone and email columns, author names, vendor summaries and recording bytes. Transcript text itself can contain personal information. Outputs contain constrained labels and hashes for replay. An unlabelled speaker or an opportunity window too large to send in full remains a coverage gap.

## Optional enrollment after authorization

Enrollment requires an already approved, fully local inference service on the Oracle host and approval to use its compute with these private transcripts. Its operator must verify capacity, disabled request-content logging, no forwarding to external services and acceptable grades on independent reviewed examples. The adapter supports the local `fhb-local` model at `127.0.0.1:5796/v1/chat/completions`. It accepts no provider URL or token and follows no redirects. A paid or external model would require a separate decision about the provider, data access and spending limit.

After those checks, the host operator may place an owner-only regular file at `/etc/fhb/ppc-semantic-review.json`, readable by the grading service. The file is owned by that service account or root. Its entire contents are:

```json
{"schema":1,"enabled":true,"engine":"oracle-local","model":"fhb-local","max_files":1}
```

The default is disabled. Remove the enrollment to disable subsequent runs. A process may attempt at most the configured one to four requests, with a 16 KiB request limit, at most 512 output tokens and a 20-second socket timeout. It does not retry failed requests. Use one reviewer per job invocation; independent invocations have independent budgets. No credential or external billing connection is needed for this local path.
