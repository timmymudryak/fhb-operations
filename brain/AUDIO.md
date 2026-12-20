# Existing Leo call recordings

Run `audio_collector.collect_audio(archive,state,read,max_pages=2,max_blobs=8)` from the same private cloud worker that owns `collector.collect`. Use the existing systemd credential and Leo read adapter. Keep `audio.sqlite` in the private state directory and include it in encrypted recovery alongside `evidence.sqlite`. Never expose the audio directory through the ChatGPT service. Stop the scheduler before restoring the archive or merging a staged delta.

## Reads and coverage

1. Request the read-only call list with the existing transcript field, never the transcript-generation action. Scan recent calls with a two-hour overlap and recheck the complete history in separate bounded pages. Start a new historical sweep 12 hours after the prior one finishes. An unfinished page retains its place. A changed lead identity or start time goes on hold.
2. Save sanitized call metadata by exact native call ID. Unknown lead IDs remain unassigned and outside deal views. The only eligible MP3 download is the current signed storage object on the fixed Leo S3 host under the call's own native ID. Never send a Leo credential to the storage service. Skip already-saved audio. Keep links out of storage, logs and summaries.
3. Validate stored bytes by digest and re-read. Different calls with matching bytes retain separate receipts. An individual download over 48 MiB, missing link, short response, unexpected format or fetch failure stays on hold. The combined batch budget is 96 MiB. Such cases are re-evaluated automatically on the next eligible encounter. A read or database failure stops that batch without advancing its page.
4. Review `missing_audio` (known recorded calls without a verified copy), `unbound_audio` (the subset lacking a native lead ID), `open_holds`, `deferred`, and `complete_traversals` (full historical passes). The call checkpoint records metadata coverage only. A successful tick does not prove all files or calls are current. When the private state is lost, the same archive can be scanned anew without duplicating copies.

To verify offline, run `python3 -B -m unittest brain.test_audio_collector` from the deployment checkout. The tests use synthetic identities and mocked HTTP only.
