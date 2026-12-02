# Daily native field evidence on Oracle

The private n8n scheduler runs the Acquisitions and Transaction evidence scans at 5:38 a.m. Pacific. A second clock on the same workflow checks at minutes 4, 14, 24, 34, 44 and 54. It starts a new installation, catches a missed daily time, and retries incomplete coverage. A durable gate permits each successfully verified scan once per Pacific date. Normal retries preserve the cursor for a failed source and reuse the same day's verified result from the other source.

The scanners receive the existing read-only Leo connection. Long reads have a dedicated duplicate-run lock. Publishing receipts takes the short shared handoff lock so five-minute showing and TC work can continue during the scan.

Each source result is a private gzip file in `/srv/fhb/system/runtime-state/cloud-jobs/daily-evidence/`. Its SHA-256, protected publication timestamp, successful readback, candidate count and hold count appear in the dated execution receipt. The last fully verified cursor for each source is in `state.json`. A partial source is archived for review and does not advance its cursor. `health.json` and the failed n8n execution report a source failure. Source messages, addresses and candidate values stay out of scheduler logs.

When a retained Underwriting Slack index exists, an actual new scan checks its separately enrolled read connection before reading Leo. The receipt reports new Slack coverage, its capture date, unmatched threads or historical-only availability. An incomplete Slack refresh leaves the Leo scan and its cursors intact. Routine catch-up clock checks reuse the completed scan.

An independently validated native writer can be enabled with a service-owned, owner-only `field-writer-enrollment.json` in `cloud-jobs`. The runner requires both current-day scans to have complete coverage and verified checksums before calling the enrolled writer. Its result and counts are in `daily-evidence/writer-health.json` and its private dated receipt. On writer failure the scheduler reports failure, preserves both source results and checks the writer again on the next clock. The enrollment format and permitted fields belong to the writer implementation.

## Install this workflow on the existing private scheduler

Use the merged checkout, pinned n8n 2.49.8, existing `fhb` service user, existing two scan modules and read credential. Leave the other workflow definitions intact. Keep the enrollment absent until the writer, its credential and its field protections have passed separate verification.

1. Export only the daily workflow to the private scheduler directory.

   ```sh
   sudo -u fhb sh -c '
   umask 077
   python3 -B /srv/fhb/repo/deployment/oracle/daily_evidence.py --export-workflow > /srv/fhb/scheduler/daily-evidence-import.json
   '
   ```

2. From an administrator shell, use this helper for the same loopback scheduler, database, environment file and service identity as the installed jobs.

   ```sh
   fhb_daily_n8n() {
     systemd-run --quiet --wait --collect \
       -p User=fhb -p Group=fhb -p UMask=0077 \
       -p WorkingDirectory=/srv/fhb/repo \
       -p EnvironmentFile=/etc/fhb/n8n-host.env \
       --setenv=N8N_USER_FOLDER=/srv/fhb/scheduler \
       --setenv=N8N_CUSTOM_EXTENSIONS=/srv/fhb/repo/deployment/oracle \
       --setenv=GENERIC_TIMEZONE=America/Los_Angeles \
       --setenv=N8N_LISTEN_ADDRESS=127.0.0.1 \
       --setenv=N8N_RUNNERS_BROKER_PORT=5691 --setenv=N8N_PORT=5692 \
       --setenv=N8N_DIAGNOSTICS_ENABLED=false \
       /usr/bin/env node /srv/fhb/repo/runtime/node_modules/n8n/bin/n8n "$@"
   }
   fhb_daily_check() {
     sudo -u fhb env FHB_CLOUD_SYSTEM=/srv/fhb/system \
       python3 -B /srv/fhb/repo/deployment/oracle/daily_evidence.py "$@"
   }
   ```

3. A matching draft allows a repeat deployment to reuse its exact version. If the draft check reports no match, import the single exported definition. Publish the checked draft version.

   ```sh
   if ! fhb_daily_check --draft-version >/dev/null 2>&1
   then
     fhb_daily_n8n import:workflow --input=/srv/fhb/scheduler/daily-evidence-import.json
   fi
   daily_version=$(fhb_daily_check --draft-version) || exit 1
   fhb_daily_n8n publish:workflow --id=FHBOCIEvidence01 --versionId="$daily_version"
   flock /srv/fhb/system/runtime-state/cloud-jobs/operations-dm.lock \
     flock /srv/fhb/system/runtime-state/cloud-jobs/execution.lock \
     systemctl restart fhb-n8n
   ```

4. Wait for the next clock and completion of both source scans. Check the independent verification.

   ```sh
   fhb_daily_check --verify-schedule
   ```

   This matches the published nodes and settings, version ID, actual n8n clock node, trigger mode, execution ID, timestamps, source SHA-256 hashes and counts. A manual execution does not consume the daily gate or satisfy this check. The first verified run may name the catch-up clock. On a normal day the 5:38 a.m. clock starts the scan. Recovery requires restoring the private evidence directory, cursor receipts, keys and any validated writer enrollment.
