# Oracle evidence and recovery

## What runs

| Clock | Owner | Input and result |
| --- | --- | --- |
| Every five minutes from minute 03 UTC | fhb-brain-evidence.timer | Read-only Leo feed and detail queue, plus two call pages with bounded attachment recovery. Writes only into the private archive and collector state. |
| Minutes 01, 16, 31 and 46 at second 30 | FHBOCIBrain00001 in n8n | Refresh reviewed guidance and the compact property catalog from the current archive. Leave BRAIN_COLLECT=0. |
| Minute 26 UTC each hour | fhb-brain-layer.timer | Seal one private GitHub prerelease. Re-download it, confirm its encrypted digest, decrypt it on Oracle and validate every new record, binary and sidecar before advancing the recovery cursor. |

The scheduled evidence collector reads read-only native endpoints. It does not call people, generate transcripts, message anyone or change a CRM record. Keep both databases and the link worker separate. The n8n refresh remains off the network except for its controlled loopback endpoint. The independent collector receives the read credential from systemd and cannot use the database, the private tunnel or the GitHub account. It uses the root-owned Leo adapter supplied here. The outbound API and file hosts, allowed paths, retry behavior and matching rules are implemented in leo_http.py, collector.py and audio_collector.py.

A successful run describes a batch. It does not imply every lead or every file has been covered. The worker queues profiles, files and showings by exact native lead, with preference for changes and periodic rescans. A completed feed watermark includes individually held records. Check the private exceptions and gaps for actual coverage. File size, unsupported origin, missing lead, missing usable recording, duplicate and delayed transfer are separate conditions. No inferred links or unsupported synthetic records belong in the archive.

## Recorded foundation, 20 December 2026 UTC

1. Follow the [seed restore instructions](README.md#restore-the-seed). Recheck 36,027 history rows and 1,976 original objects before merging additions. The source snapshots have different cutoffs.
2. Retrieve the [encrypted additions](https://github.com/timmymudryak/fhb-operations/releases/tag/brain-recovered-20261220) into a fresh restricted staging directory. Decrypt the aggregate foundation manifest and confirm its plaintext SHA-256 equals `c5851d8dacaa43cd49533276c3ef835b04491d0db1c60ab7380c5434c4702955`. The manifest has 17 entries. Use the exact named encrypted SQLite parts, with seven audio parts first and ten file parts next, in ascending filename order. Never mix an index asset into the shard set.
3. On a clean replacement host only, follow [the verified importer](ops/apply-parts.py). That launcher expects the host recovery identity. Keep identities in their own secure storage. For an alternate recovery host, decrypt with the authorized recipient separately and run the isolated merge utility in the same order. Check each part against both digests and the expected row count. Keep the 17 verification receipts.
4. Before any acquisition, verify 38,631 history rows and 4,546 objects. Verify the 3,597 distinct recorded call IDs and 973 file IDs with nonempty binary references. The first independently checked child is `brain-layer-20261220T045729Z-f941c802` with ciphertext SHA-256 `b0ff4b32176ce01ed9e67c3946ba9e0c9ff055fdf0e0f1788283a95df2b0abf3`. The first database restore verified 87 historical entries. Continue from the newest verified child by walking its parent links.

## Commission

Install under the same reviewed root-owned release at /opt/fhb-brain. The application files must be readable by the ingestion account. Use Python 3.11 or newer. Confirm that the archive root is root:fhbingest 0750, cases are protected, raw and state are fhbingest:fhbingest 0700, and the root-controlled approved and events folders under /srv/fhb/brain-inbox are readable by fhbingest. The evidence database should be fhbingest:fhbingest 0600. Use a writable private /var/tmp. Confirm the host public recipient and the repository public recipient are distinct, root-owned and tamper protected. The systemd units use only the existing host key, GitHub environment file and read-only Leo credential.

Only enroll a foundation after the operator verifies all source layers and their exact merge into the live archive. The manifest must describe the actual off-host, encrypted recovery set. This step confirms integrity and counts on Oracle and binds the verified foundation digest as a parent. It does not independently verify external assets. Never advance this anchor after live changes. Preserve the checked foundation and every required member and digest off-host.

1. Keep the new timers off. Verify the original brain-evidence-20261220-041600 seed, the brain-recovered-20261220 additions, all exact digests, the prescribed deterministic import order, and the merged raw archive. See the foundation manifest for recovery prerequisites. Do not publish any source data in plaintext.
2. Store the exact already verified plaintext foundation manifest on Oracle at /var/backups/fhb-brain/layers/foundation.json under root-owned directories 0700 with file mode 0600. Install the new unit and timer files in /etc/systemd/system, including fhb-brain-credentials.service and the pgcopy.conf success hook. The credentials unit stages two files under root-only /run on demand at boot. Restart it after rotating the corresponding source credentials and before the next run. Never include those files in an evidence layer.
3. Run the following commands once. A collision with an existing post-foundation head blocks a new enrollment. For a seed-only installation, instead use the output of checkpoint.py seed as the root-owned current.json during initial commissioning and use checkpoint_ship.py prime. Never replace an active head.

```sh
sudo /opt/fhb-brain/venv/bin/python -B -s /opt/fhb-brain/checkpoint_ship.py enroll
sudo systemctl daemon-reload
sudo systemctl start fhb-brain-layer.service
sudo systemctl enable --now fhb-brain-layer.timer fhb-brain-evidence.timer
sudo systemctl start fhb-brain-evidence.service
```

Check the initial backup, a real acquisition, the next n8n execution receipt, fresh dated record references in the compact catalog, and a second backup with new bytes. Confirm timer firings separately from service starts.

## Read health

```sh
sudo systemctl list-timers 'fhb-brain-*' --all
sudo systemctl show fhb-brain-layer.service fhb-brain-evidence.service -p Id -p Result -p ExecMainStatus
sudo cat /var/lib/fhb-brain/archive/state/live-evidence.json
sudo cat /var/lib/fhb-brain/archive/state/refresh-receipt.json
sudo /opt/fhb-brain/venv/bin/python -B -s /opt/fhb-brain/learning_schedule.py verify
sudo cat /var/backups/fhb-brain/layers/current.json
```

If a receipt is stale or a unit failed, inspect restricted logs and counts. Never print personal records, expiring links, keys or source text. Both the age payload and the downloaded copy are temporary. Each independent layer is a private prerelease with a tag beginning brain-layer-, with an encrypted asset named evidence.sqlite.gz.age. Digest and restoration receipts remain under /var/backups/fhb-brain/layers. Only the last committed object count reaches the ingestion process. A failed attempt does not advance the verified cursor. After a dashboard outage compare the recorded head and chain before retrying. A release present on GitHub with no committed verification may be an orphan. Do not use it as an automatic parent.

Collection pauses before the next batch at 384 MiB of unshipped binary additions or below 4 GiB free. Each batch reserves up to 16 MiB for files and 96 MiB for audio. An archive layer refuses more than 512 MiB of new binary data, 165 MiB of new row content, any sidecar over 32 MiB, a ciphertext larger than 800 MiB or less than 3 GiB free. Repair the missing backup, space or source prerequisite. Never clear the cursor, vacuum, rebuild in place, prune or reorder the data to bypass the checks. SQLite row IDs are part of the chain.

## Restore into a private empty destination

1. Start on a separate target with enough free space. Restore and verify the foundation first, including its original exact SQLite row order. Keep all input databases and the production host unchanged. Work privately under umask 077 and never restore a live service in place.
2. Use the verified current.json digest and receipt chain to locate the latest encrypted private asset and all predecessors. Each decrypted layer also has a receipt table containing its parent tag, ciphertext SHA-256, seen row count and object count. The first parent references the SHA-256 of foundation.json or the original encrypted seed. Walk back to the foundation and then apply layers oldest first. Never rely on release sort order. Reject a missing, substituted, truncated, unverified or out-of-order asset.
3. For each verified ciphertext, compare sha256sum to the trusted head before decrypting it to a fresh unshared directory. Use either authorized recovery identity. Do not transfer private identities between hosts. Set PREV to the preceding verified raw/evidence.sqlite, PARENT to the exact four-field parent JSON, and NEXT to a new absolute path that does not yet exist. Paths must be real absolute paths. Stop on any error.

```sh
set -euo pipefail
umask 077
printf '%s  %s\n' "$DIGEST" "$CIPHER" | sha256sum -c -
age -d -i "$IDENTITY" "$CIPHER" | gzip -dc > "$LAYER"
python3.11 -B -s /opt/fhb-brain/checkpoint.py rebuild "$PARENT" "$PREV" "$LAYER" "$NEXT"
```

4. The rebuild verifies every stored record and previously saved and newly added binary, restores the matching state files into private output, and checks that all referenced objects exist. Compare the returned seen and object counts with the head for that layer. Keep the latest reconstructed database together with its collector and audio databases, private cases and approval journal. Restore inbox/event permissions from LEARNING.md. Restore the prior release code and reviewed vault separately. The PostgreSQL receipt copies use ops/archive-db.sh. This evidence layer does not contain PostgreSQL credentials or that database. Rebuild the current catalog and check a known exact case, an unrelated case and replay before allowing a production switch.
5. A successful hourly verification independently checks the retrieved incremental payload, all new object hashes, private SQLite queues and identity indexes. A full multi-layer replacement drill is a separate operation. Keep the complete foundation, full chain and protected receipt inventory.

## Stop

Disable only the two new timers and wait for in-flight acquisition and backup to finish. The separate n8n schedule, active PostgreSQL service and reader remain independent. Keep raw evidence, object indexes, cursors, original seed and sealed recovery assets intact.

## PostgreSQL receipt backup

After the isolated database is installed, install pgcopy.py, the fhb-brain-pgcopy.service unit and the fhb-brain-layer.service.d/pgcopy.conf drop-in, then reload systemd. This uses the successful hourly recovery event. There is no second timer. The first successful evidence layer must be present and the database must contain reviewed receipts. Start the pgcopy service once if the evidence layer was already verified before installing this hook. The operator can read /var/backups/fhb-brain/layers/postgres.json for the last successful external copy. The asset named knowledge-<digest>.age lives on the recorded private brain-layer release.

A run checks the PostgreSQL receipt count. New entries or 24 hours since the last independent readback trigger the database backup and a new disposable database restoration of the bytes re-downloaded from GitHub. Normal unchanged hours leave the prior verified copy in place. The database has append-only grants for ingestion. Any count regression blocks publication. The receipt seal, identity and revision checks are in ops/archive-db.sh. The worker transmits only ciphertext and a generated filename. It never sends SQL or any database credential to the repository.

Keep the existing raw layer separate from the PostgreSQL result. One can succeed while the other fails. On an isolated restore machine verify the private asset digest against the protected receipt, then use the documented archive-db.sh drill and shadow commands. Do not replace any live cluster in place.
