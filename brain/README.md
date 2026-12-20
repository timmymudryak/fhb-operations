# Private FHB knowledge service

**Status is measured on the target host.** This branch is the deployable copy. A passing test or a GitHub release does not activate the Oracle scheduler, grant account permissions, or connect a workspace.

## What to open

| Need | Entry point |
| --- | --- |
| Find the playbook by the job | [FHB home](https://github.com/timmymudryak/fhb-operations/blob/main/vault/FHB%20Home.md) |
| Confirm the available recordings, files and gaps | [Raw files](https://github.com/timmymudryak/fhb-operations/blob/main/vault/FHB%20Operations/Reference/Raw%20files.md) |
| Recover one property or thread into a separate, access-controlled Obsidian vault | [Private evidence export](ARCHIVE.md) |
| Get the reviewed rules and one property in a compact response | [Private lookup service](reader.py) |
| Review what the automatic source reader will and will not collect | [Collection boundaries](COLLECTOR.md) |
| Change a recurring rule or withdraw a correction | [Learning, trust and schedule](LEARNING.md) |
| Install and restore the local PostgreSQL store on Oracle | [Database](ops/README.md) |

## What each layer keeps

1. The reviewed vault contains business procedures, dated decisions, source links and examples. The historical Nucleus reference index is for discovery. Look up the current facts separately.
2. The private archive keeps structured, dated records and exact stored bytes. It groups by native lead, file, conversation and call IDs. One identical binary can support several legitimate source records. A recording flag means the source indicated availability. A verified binary is a separate result. The archive distinguishes earlier machine transcripts from native text, expense assumptions from money received and drafts from signed documents.
3. PostgreSQL holds reviewed guidance and limited case cards. The reader ranks English full-text matches with deterministic lexical vectors. It does not call an embedding provider. The case itself can enter a response only on an exact deal match. The separate read-only catalog contains pointers, addresses, dates and phone search digests. Treat it as confidential. It cannot open raw files.
4. The n8n clock submits one bodyless refresh every quarter hour. The service consumes reviewed vault changes, trusted corrections and staged case cards. The native Leo collector is separate. Its five-minute system timer runs a rotating queue. Keep inline collection off in n8n. An approved source must change for a new instruction to persist. There is no passive access to conversations.
5. A private tunnel serves four read-only tools to the authorized workspace. There is no stage, messaging, mutation, unrestricted file, or SQL interface. A workspace association is an access boundary. Never add an organization or workspace unless all authorized app users can see business case summaries. Keep access private to Tim until verified.

## Production layout

The personal read-only connection uses an outbound tunnel. Select FHB private knowledge, then give a full property address and a task. The app can look up property keys, approved guidance, reviewed briefs and evidence IDs. It cannot read the recording bytes, access arbitrary attachments, or assume a briefing exists for each address. See [recovery, schedules and evidence checks](RECOVERY.md). The vault on main is authoritative. This release branch tracks the cloud runtime separately.

## Restore the seed

Use the private [expanded evidence release](https://github.com/timmymudryak/fhb-operations/releases/tag/brain-evidence-20261220-041600). The encrypted originals include the archive database, coverage, exact gap ledgers and case cards. The smaller encrypted ZIP is a separate one-case Obsidian example. Verify the encrypted digest against the independent constant in the [restore drill](../.github/workflows/brain-test.yml) before decryption. The repository recovery identity is separate from Oracle's host identity. Never send that private identity to the host. During initial provisioning stream a verified decryption through an authenticated channel into a new private directory, or re-encrypt the stream for the verified host recipient. Never decrypt into a checkout.

On the server, use Python 3.11 or higher and the verified application virtual environment. The following reads a decrypted tar stream from standard input. The destination must not exist. Use only a root-owned private parent and enough space for the original, scratch database and planned backups. Do not use this over an existing collection.

```sh
umask 077
/opt/fhb-brain/venv/bin/python -B /opt/fhb-brain/check_release.py extract --root /var/lib/fhb-brain/first-restore
```

Verify the object hashes and the counts, preserve the dated manifest and baseline, and move the verified archive into position only on a new installation. Keep the source bundle immutable and store the mutable collection separately. Recheck coverage after every recovery. Never put raw recovery material or credentials in a plain commit.

## Host setup

1. Use the existing Oracle host under the existing key, only after checking its restricted ingress, available disk, RAM, scheduler and power state. Review the [dedicated database installer](ops/README.md). Stage this exact branch's brain directory at `/opt/fhb-brain` as root, with scripts readable but writable only by root, and the public recovery recipient under `ops`. Create an isolated Python environment with `psycopg[binary]==3.3.10`. Preserve the main repository and all existing schedules.
2. Check the vault content on the server against the pinned GitHub revision. If it is behind, use the existing change review mechanism. Never reset an edited checkout. Give the writer read-only access to just the reviewed sources. Follow [the service ownership layout](ops/fhb-brain-refresh.service) for data and separate read-only references. The inbox and its approved subdirectory must remain root controlled. The collector credential is a separate opt-in. Do not use the PPC key.
3. Restrict the refresh loopback endpoint to the existing n8n scheduler account. Install and start only the new refresh service, then follow the [n8n install and verification guide](LEARNING.md). Verify a scheduled execution, receipt, source counts, and a second unchanged refresh. A manually started HTTP request is insufficient. Rehearse replacement on an isolated database before moving any existing schedule.
4. After approval, use the [official private tunnel distribution](https://github.com/openai/tunnel-client/releases/latest). Verify the Linux build against published SHA-256 and the installed command help. Install its binary at `/opt/fhb-brain/tunnel-client`. A dedicated client key needs Tunnels Read and Use. Keep only the key in the root-only credential file `/etc/credstore/fhb-brain-link`. Place only the non-secret BRAIN_TUNNEL_ID in `/etc/fhb/brain-link.env`. The exact workspace must be associated with the same tunnel. Leave scope narrow. [Connection instructions](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels).
5. Stage [the outbound service](ops/fhb-brain-link.service) and use the same restricted identity and systemd credentials to run `/bin/bash /opt/fhb-brain/ops/tunnel.sh init` once and `doctor` before enabling `run`. Confirm the admin interface is private and no public ports were added. Check that the process can see the catalog but cannot read the archive, unrelated operations keys or the writer credentials. Publish no external app. Verify tool discovery from the intended private ChatGPT user and a fresh call-prep conversation. Check a wrong property, ambiguous phone, source conflict, missing case and no-op rerun.
6. The initial seed is a snapshot. Schedule and verify ongoing encrypted backups of the evidence database, content objects, private corrections, cases and collector state before claiming continuous recovery. Use consistent SQLite snapshots and [the PostgreSQL drill](ops/archive-db.sh). Verify off-host hashes, actual restore and source counts. Do not mark a case complete because the job itself succeeded.

## Test evidence

Use a disposable administrative BRAIN_TEST_DSN only. `python -B -m unittest discover -s brain` covers identity, stale evidence, negative privileges, corrections, duplicate runs, original bytes, file and thread scope. `python -B brain/check_release.py synthetic` starts an independent reader with a new case. The GitHub clock drill accelerates only its disposable copy. Production stays on the quarter-hour definition. The protected recovery job verifies the real encrypted seed, rebuilds the private vault, and tests a fresh read against an isolated disposable database. Only counts and assertions belong in logs. A hosted test is distinct from a production Oracle receipt.

For rollback disable the new tunnel and refresh service, revert only this n8n workflow with the recorded prior version, and stop the isolated database after a checked backup. Retain the evidence and the previous approved revision. Do not change existing CRM or advertising jobs.
