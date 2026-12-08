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

Enrollment requires an already approved, fully local inference service on the Oracle host and approval to use its compute with these private transcripts. Its operator must verify capacity, disabled request-content logging, no forwarding to external services and acceptable grades on independent reviewed examples. The adapter supports the local `fhb-local` model at `127.0.0.1:5796/v1/chat/completions`. It accepts no provider URL or token and follows no redirects. The separate external option below requires its own recorded decision about provider access, private data and spending.

After those checks, the host operator may place an owner-only regular file at `/etc/fhb/ppc-semantic-review.json`, readable by the grading service. The file is owned by that service account or root. Its entire contents are:

```json
{"schema":1,"enabled":true,"engine":"oracle-local","model":"fhb-local","max_files":1}
```

The default is disabled. Remove the enrollment to disable subsequent runs. A process may attempt at most the configured one to four requests, with a 16 KiB request limit, at most 512 output tokens and a 20-second socket timeout. It does not retry failed requests. Use one reviewer per job invocation; independent invocations have independent budgets. No credential or external billing connection is needed for this local path.

## Optional OpenAI API project

The separate `OpenAISemanticReviewer.from_enrollment()` has the same `review(lead_id, streams, since, verified_refs=...)` interface. The runtime owner can explicitly select this provider after approval. There is no automatic fallback from the local model to the API. The caller continues to hold every stage change for its own evidence and human-decision checks.

An enrolled request sends text from the approved lead's existing call, attributable messages and human notes to the fixed TLS endpoint at `api.openai.com`. Oracle replaces native record IDs with per-request aliases and masks recognizable email addresses, phone numbers, URLs and US Social Security numbers. Names, addresses and private terms can still occur in the evidence. Verified citations are mapped back to their original record, exact timestamp, speaker and words on Oracle. Invented quotes, refusals, incomplete output and tool calls are rejected.

The adapter requests a single synchronous Responses API result, with a strict JSON schema, `store=false`, no tools, no prior conversation, and no recording, file upload or transcript generation. Response storage and abuse monitoring have different policies. The owner's project data controls and provider terms determine applicable retention. [Responses API reference](https://developers.openai.com/api/reference/resources/responses/methods/create) · [Structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs) · [OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data)

**Budget.** Enrollment records the owner-approved daily and monthly estimated budgets in US cents. A daily attempt count and expiry are optional. Daily and monthly boundaries use UTC. Before sending, a private SQLite transaction reserves both an attempt and a conservative estimate using the request's UTF-8 byte length plus 2,048 tokens of overhead, USD 4 per million input tokens and USD 10 per million output tokens. Each request is at most 96 KiB and asks for at most 1,024 output tokens, including reasoning. Connections time out after 25 seconds of socket inactivity. Failures and ambiguous timeouts keep their reservation, and the same evidence and request cannot be billed again by this adapter. A missing budget ledger disables API calls. These are application controls. Actual charges depend on the model, current price and account terms. Check the project's price, data settings, API permissions and access to the named model before enrollment. [Terra model and pricing](https://developers.openai.com/api/docs/models/gpt-6.1-terra) · [API pricing](https://developers.openai.com/api/docs/pricing)

**Private Oracle enrollment.** Run the following steps only after Tim approves sending the described evidence to his named project, its data controls, daily and monthly spending limits, and whether an expiry or separate call limit is wanted. Install operator scripts and their dependencies in a reviewed root-owned directory. The existing account, billing plan and restricted API key remain under FHB's control.

1. From an SSH terminal, the administrator runs `ppc_openai_enroll.py store-key` as root and enters the existing restricted project key at the hidden prompt. The script refuses an unprotected terminal and keeps the key in an owner-only file. It performs no provider call. A key alone enables no review.
2. The administrator runs `ppc_openai_enroll.py prepare-budget` as the existing `fhb` service user. This creates or reuses the budget ledger and returns a non-secret ledger ID. Keep the same ledger across renewals. On host recovery, restore the current ledger or reconcile that day's spending before enrolling a replacement.
3. As root, run `ppc_openai_enroll.py enroll` with `--project`, `--ledger-id`, `--daily-limit-cents`, `--monthly-limit-cents` and `--authorize-private-transcript-text`. Supply `--expires-utc` or `--max-daily-calls` only when part of the approval. Provide the specific values the owner approved. The operator tool saves policy only and makes no API call.
4. Install `ppc-openai-credentials.conf.example` as an optional drop-in for `fhb-ppc-nightly.service` and reload systemd. It imports only the two named credentials from the root-owned credential store for the duration of the service. When either is absent, the provider adapter returns a coverage gap. Deployment and provider selection belong to the nightly runtime owner. To disable the provider on subsequent runs, remove its enrollment from `/etc/credstore`. To revoke provider access immediately, revoke the key in the FHB OpenAI project. Secrets stay outside Git, backups, shell arguments, process environment, Slack and this chat.

The preparation and tests use synthetic data and mocked API responses. Verify account access, retention choices, provider/model availability, and grades on a separately authorized pilot before using model suggestions operationally.
