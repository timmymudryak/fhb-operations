# Automatic refresh and reviewed corrections

After activation, the Oracle n8n scheduler asks the private ingestion service to refresh every 15 minutes. The code here does not subscribe to ChatGPT conversations. A confirmed preference must reach an approved server source before another chat can retrieve it. Editing the reviewed vault or recording a sourced decision once is sufficient. No person needs to repeat that instruction on each deal.

## Sources and trust

* Read the deployed, reviewed business vault at `/srv/fhb/repo/vault`. Treat this checkout as a trusted source. Do not use an editable uploads folder. Playbooks, confirmed decisions, examples, and reference material keep their path, file hash, source timestamp, aliases and rule identifiers. The source timestamp is the file revision time. A dated review, where present, is separate metadata. Do not use generated reports, inbox drafts, personal notes, conversation exports, attachments, links or launchers as instructions.
* A separate index of Nucleus titles and original IDs points to procedures marked Live in the preserved source. These are historical locators. Follow current owner decisions over older examples. Only the reference enters the index, never an automatic replay of historical script text.
* The private change journal is append only. An owner-authored correction or decision needs its own independent approval receipt. A source claiming to be the owner is insufficient. A model suggestion or an untrusted note remains pending even with an approval file. An outcome requires the exact lead UUID and stays private to that lead. A lead-specific decision cannot become a general preference. No CRM actions, model requests, Slack messages or new transcripts occur in this engine.
* A refresh compares semantic document content and provenance against previous receipts. Unchanged entries do not create a second version. Each namespace commits as one snapshot. A read failure or invalid source aborts the run. Do not treat old data as current after a failure. A verified revision supersedes its predecessor only with the next version, same topic and lead, exact predecessor ID and later timestamp. Ambiguous pinned histories stay pending as a group. Monitor the held and conflict counts separately from execution success.

## Connect the protected change journal

Create `/srv/fhb/brain-inbox` and its `approved` subdirectory as root, group fhbingest, mode 0750. Use the same permissions for the `events` subdirectory, or give a trusted collector write access only there. The ingestion service gets read access only. Neither the ChatGPT reader, n8n editor, nor the collector may write approval files. Preserve the journal and approval receipts in encrypted recovery. No plaintext deal details belong in Git.

The following synthetic example shows the input form. Never source an approval from the same extraction that generated a candidate. Have the trusted owner channel attest the exact reviewed bytes, with a reference to the dated owner decision.

```json
{
  "id": "short-answer-v1",
  "topic": "seller-call-format",
  "origin": "owner",
  "kind": "correction",
  "title": "Start with the strongest fact",
  "body": "For a live seller call, put the strongest supported point first.",
  "version": 1,
  "as_of": "2026-01-01T12:00:00Z",
  "source": "synthetic:owner-instruction:1"
}
```

Stage each bounded UTF-8 JSON object as `events/<id>.json` by atomic rename. Use lowercase slugs. Publish the administrator-owned `approved/<id>.sha256` at 0640, one lowercase SHA-256 over the exact JSON bytes including the final newline if any. Keep approved event IDs immutable. To replace a rule, use a new ID with the same topic, increment version and add `previous` equal to the prior ID. Withdrawing the latest approval allows the previous valid version to resume. Preserve withdrawn receipts outside the active approval directory. Never delete old event files. If a source was corrupted, restore the original bytes from the approved backup and submit a new event ID.

Kinds are `correction`, `decision` and `outcome`. Origins are `owner`, `evidence` and `assistant`. Supply `lead_id` on all case-specific entries. Restrict the payload to a short, sourced observation. Exclude contact details, authentication data, temporary links and raw transcripts. The learning process intentionally does not promote repeated guesses to fact.

## Enable and verify on Oracle

Install the code and JSON together in the reviewed root-owned `/opt/fhb-brain` release. Verify the service responds on the private loopback endpoint before installing the clock. Restrict that endpoint to the Oracle scheduler account, including local network policy. The fixed headers are routing labels, not credentials. Keep the n8n dashboard and ingestion port private. A blocked local HTTP route is a deployment failure. Do not disable security controls globally.

Run as the Oracle administrator at an idle time. These commands assume the existing FHB scheduler and Python 3.11.

```sh
python3.11 /opt/fhb-brain/learning_schedule.py install
python3.11 /opt/fhb-brain/learning_schedule.py verify
```

Installation matches exactly one workflow ID and definition. It imports only a missing draft, compares the published versions of all other workflows and reuses the existing scheduler. First publication requires a scheduler restart in a quiet interval. Busy runs stop publication and revert this clock. A conflicting existing draft is preserved for review. The editor database is never modified.

The verification command must run after a native clock tick at 30 seconds past minute 1, 16, 31 or 46. It checks the latest completed scheduled execution, exact published graph, both nodes, execution age and positive note count. Compare the reported execution ID and receipt with the server's corresponding refresh and a fresh read-only lookup. A manually invoked endpoint or a green import is not that verification. For rollback, run `python3.11 /opt/fhb-brain/learning_schedule.py rollback` during an idle interval. This restores the prior activation and leaves the draft, vault, receipts and editor intact.
