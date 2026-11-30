# FHB Nucleus

The administrator can compare the current procedures with their recovered Google Drive copies in **Nucleus data reconciliation**. [Procedure publication and recovery](drive-publication.md)

Open **Open FHB Nucleus.command** in Operations Studio on the operations Mac. It opens the independent application under Tim’s local account. The signed-deal desk links each action back to Leo. Use the Nucleus knowledge library in Obsidian for the underlying procedures and their source histories.

## What the replacement contains

The [function and workflow coverage register](base44-parity.md) lists the operating test and production dependencies for each original function and workflow.

The signed-in Base44 app directory for Timothy’s Workspace showed one app, **THE NUCLEUS**, on November 28. Its exported project contains 37 backend functions, five workflow definitions and 26 business tables plus the joined user roster.

| Area | Working copy and evidence |
| --- | --- |
| Knowledge | 91 procedures, including 50 live, 12 draft and 29 archived. The library has 150 script sections, 130 snippets and 363 source change records. Obsidian keeps 35 fragments with missing parents in a separate note. The evidence links point to the formatted originals, current operating rules and prior Leo project conversations. |
| Acquisitions and training | The original acquisition script, training interface, quiz scoring, prerequisite checks, recurring tasks, self-reviews and manager approval use the independent database. The migration included 80 assignments, 30 quiz attempts and 10 progress records. |
| Call library | 20 call groups and 32 audio records, totaling 478,567,174 bytes and about 25.1 hours. Two records share identical audio. Each still has its own record, parent, order and access checks. All 32 decoded locally. Eight independent Drive originals matched by exact file hash. |
| People and permissions | The export contained three joined accounts and four outstanding invitations. Only joined accounts can sign in. Department, publication status, rep ownership and manager approval govern access. An administrator can issue a short-lived individual link. Google sign-in is available after a workspace OAuth client is bound to the replacement host. |
| Daily work and revenue | The operations desk reads the n8n signed-file, task, finance, handoff, marketing and freshness reports. Source times are visible in each report. The historical Monday channel report remains available from Marketing. Current operations run in Leo. |
| Geography and ads | The November 29 production capture contained 446,666 business records across 26 tables, including four empty tables. The geography snapshots, targeting changes, local county and city maps and historical metrics transferred. The independent Ads intake authenticates the sender, queues each payload, records its receipt and applies it once. |
| Recovery | The system and recording library are sealed separately. The system package contains the source project, runnable interface, server functions, database, roster, maps and report snapshot. Live sign-ins and the legacy Ads secret are cleared from recovery copies. |

## Run and recover

The November 28 field audit compared 444,082 original records and 9,311,072 comparable fields. All source IDs matched. Three geography settings now point to the local copies. The cities and topology files matched byte for byte and all decoded county-map values matched. One retired credential was separated. The private archive retains the 26 original table exports. Twenty-five match the exported bytes and the settings copy clears the retired credential.

The dated Drive backup corroborated 713 records across six knowledge tables. Its export omitted the 35 snippets with missing parent records. The full source-table copy recovered those snippets and the source history identified all three original procedure titles. The same audit found the old new-rep management link pointed to a procedure deleted on October 6. The current assignment opens the [replacement setup playbook](../vault/FHB%20Operations/Playbooks/Rep%20setup%20and%20access%20verification.md).

The encrypted source archive also contains the acquisition training ZIP and its original manifest. All 16 original resources matched their expected byte counts and hashes. The [source reconciliation workflow](../n8n/sourceaudit.json) reports the source dates, table counts and remaining historical references in Obsidian and the administrator’s Nucleus desk.

Open **Nucleus data reconciliation → Original acquisition training files** to retrieve an individual original. Each download checks the original file's content hash. The current operating playbooks include subsequent instructions and decisions.

The procedure archive also contains all 91 linked formatted Google Docs as Word files and all 91 original Drive Markdown backups. The Word files retain 98 embedded assets across the collection. The dated source export reproduced every Markdown file byte for byte. All 6,121 normalized passages from summaries, procedure bodies, script sections and snippets appeared in their corresponding formatted copies. The downloads are available on each administrator-facing procedure and in **Nucleus data reconciliation → Original procedure copies**.

### Catch up changes made while the original app is still in use

Collect a fresh export for each business table, the table counts displayed in Base44 and the date and time of that capture. The [reconciliation tool](../nucleus/reconcile_exports.py) compares those files with the original encrypted source archive and current Nucleus records. The first pass produces a private list of changes, with the affected record, fields and reason.

```sh
python3 -B nucleus/reconcile_exports.py --system "$FHB_NUCLEUS_SYSTEM" \
  --exports "$FHB_FRESH_EXPORTS" --counts "$FHB_OBSERVED_COUNTS" \
  --captured-at "$FHB_CAPTURE_TIME" --receipt "$FHB_PRIVATE_PLAN"
```

For the actual transfer, repeat with the selected receipt’s digest in `--apply-plan`. It checks the inputs and current records again and saves eligible changes together. Separate edits to different fields can merge. A changed field with competing edits, removed record, unbound recording or changed integration setting goes to review. The original roster and invitations have their own access review. Repeating an accepted transfer returns its receipt. The November 28 rehearsal covered all 444,082 records and found zero source changes against the original capture.

The [private releases](https://github.com/timmymudryak/fhb-operations/releases) hold the encrypted recovery packages. The [Nucleus recovery workflow](https://github.com/timmymudryak/fhb-operations/actions/workflows/nucleus-recovery.yml) downloads a matched system and recording library, verifies both digests, starts the restored application and exercises the real operator screens’ underlying requests.

### On a replacement computer

Sign in to the GitHub CLI as the repository owner, clone the private repository, and select the Nucleus release you want. Run the following command with its release tag and a new destination folder. It requests both packages encrypted to a temporary key created on the new computer. GitHub verifies the restoration before delivering them. The destination appears after both packages pass local verification.

```sh
python3 nucleus/remote_restore.py --tag "$NUCLEUS_RELEASE_TAG" --to "$HOME/FHB-restored/Nucleus"
python3 nucleus/manage.py open --system "$HOME/FHB-restored/Nucleus"
```

With an existing authorized age identity, add `--identity-file "$FHB_RECOVERY_IDENTITY_FILE"` to the first command to download and verify the sealed releases directly. Node 24 runs the restored application. The helper installs the pinned age tools when needed.

On November 28 the owner recovery path delivered a separate copy encrypted to a new computer key. The restored application attached all 32 audio references. [Private recovery test](https://github.com/timmymudryak/fhb-operations/actions/runs/46187274355)

### Manual recovery

1. On the destination use Node 24, Python 3 and age. Clone the private repository. Download the system asset and receipt from the selected Nucleus release. The receipt identifies the release containing its matching recording asset.
2. Restore both packages into new directories using the authorized recovery identity. Attach the verified recordings to the system. The following example assumes the encrypted assets are in the current folder and `FHB_RECOVERY_IDENTITY_FILE` points to the authorized identity file.

```sh
python3 nucleus/recovery.py restore nucleus-system.tar.gz.age "$FHB_RECOVERY_IDENTITY_FILE" "$HOME/FHB-restored/Nucleus"
python3 nucleus/recovery.py restore nucleus-recordings.tar.gz.age "$FHB_RECOVERY_IDENTITY_FILE" "$HOME/FHB-restored/Recordings"
python3 nucleus/recovery.py attach-media "$HOME/FHB-restored/Nucleus" "$HOME/FHB-restored/Recordings"
python3 nucleus/manage.py open --system "$HOME/FHB-restored/Nucleus"
```

3. Open the signed-deal report, a known procedure and a recording. The included report is a saved snapshot. Restore the [operations studio](recovery.md) and its authorized Leo connection to run a new check.
4. To rebuild the owner’s Obsidian library, run `python3 nucleus/knowledge.py "$HOME/FHB-restored/Nucleus" "$FHB_VAULT/Nucleus library"` from the checkout. Local edits produce a separate source version for review.

## Training handoffs

Run **Refresh training.command** in Operations Studio. The Training handoffs report in Obsidian and the administrator’s Nucleus operations desk reads each joined rep’s current assignments, recorded submissions, passing knowledge checks and approved script selection. Links open the assignment in the training workspace. The assignment’s recorded status, program version and required earlier stages determine who acts next. Older program assignments remain visible for reconciliation. The report includes the original import time and the time of any later independent training edit.

## Procedure changes and recovery checks

On the operations Mac, **Save changes to GitHub** also checks Nucleus. New procedure, section, snippet and source-history edits refresh the owner’s Obsidian library. A competing edit in Obsidian gets a separate source copy to review. A change to rep assignments, approvals, quizzes or the program refreshes the n8n Training handoffs report.

Where source passages reference the retired tools or earlier buyer-marketing terms, the procedure displays its reviewed current instructions and links to the original passage. The full-document copy includes this context. Rep setup, access tests and the contract self-review point to Leo.

The first available check after 2 a.m. Eastern seals a daily system checkpoint. Material system changes also trigger a checkpoint. The system package includes the private Obsidian SOP mirror and any preserved edits. The recording library gets a fresh encrypted copy when its contents or record mappings change. Other releases point to the already verified audio package. A checkpoint becomes the verified recovery point after GitHub has restored it and streamed its recordings.

Each installation opts in by setting its local machine configuration’s `nucleus` path to the independent system folder. The first save on a new installation checks all files. Fresh source checks and vault updates run while the operations Mac is available. GitHub’s scheduled restoration independently checks the saved release.

## Production handoff

Use the production table counts in the Base44 dashboard to check every CSV before reconciliation. The source reconciliation tool takes a complete export folder, a JSON map of the observed table counts and a capture time with a time zone. Review its proposed changes and use the returned plan identifier when applying them. The independent copy preserves competing local edits and reports source deletions for review.

After applying the plan, run `python3 nucleus/production_snapshot.py --system "$FHB_NUCLEUS_SYSTEM" --exports "$FHB_PRODUCTION_EXPORTS"` with the same export folder. It verifies that the files match the accepted import, retains the credential-cleared archive, and rereads every comparable field. The current result appears in the n8n reconciliation report. The GitHub restoration repeats the comparison and checks it against the result saved with that backup.

The current custom domain still serves the Base44 production app. The independent system listens on the operations Mac. The [team-host installation](team-host.md) provides the Linux service, HTTPS proxy and staging acceptance steps. Shared team access requires a continuously running host and approved sign-in configuration. Pending invitations need their own enrollment decisions. Slack delivery and search, Google Drive publication and the Google Ads sender each need their production connection rebound and tested before the original can be retired.

Retain the source system during the comparison. Check the newest updates since the export by original ID, including changes and deletions. Confirm the roster, owner desk, SOP edits, rep training, authorized recording playback, Ads delivery and reporting against the intended host. Verify a complete new recovery checkpoint before changing the production domain.

[Signed-deal desk](signed-deal-desk.md) · [Source register](../sources/README.md) · [Original procedure inventory](../sources/nucleus.md)
