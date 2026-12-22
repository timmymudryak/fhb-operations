# FHB Brain to Oracle

This branch contains the private importer. The working vault lives in [FHB Brain](https://github.com/timmymudryak/fhb-brain). Use that repository to edit procedures. The private imports are read-only references for the operations desk. They do not approve changes to a CRM, publish a policy, alter a deal or contact anyone.

## Check one change

1. Open the [shared history](https://github.com/timmymudryak/fhb-brain/commits/main) and copy the latest revision. A change still open only on a device must first finish uploading.
2. Compare the revision with [the requested revision](revision.txt) on this branch. The owner's cloud task **Sync FHB Brain to Oracle** checks hourly around seven minutes past the hour. It uses the GitHub connection to change just that file when needed. There is no Mac scheduler. It requires the cloud task and GitHub connection to stay active.
3. Open [the job history](https://github.com/timmymudryak/fhb-operations/actions?query=branch%3Ateam-brain-relay) and check the source, note count, digest and published commit on the last import. [The private receipt](https://github.com/timmymudryak/fhb-operations/blob/main/vault/FHB%20Operations/Playbooks/FHB%20team%20vault%20sync.md) should have the same revision and digest. If the note was just changed, allow time for the next scheduled check.
4. Oracle's existing hourly backup checks main at twelve minutes past the hour. Its [production checkpoint](https://github.com/timmymudryak/fhb-operations/releases) should include the published commit. Verify the matching restore run. The private search refresh is scheduled at minutes 01, 16, 31 and 46. Ask the FHB private knowledge connection to find the playbook **FHB team vault sync** and compare the full revision and reference digest with the receipt. A completed import alone establishes GitHub state. This last read verifies what Oracle actually indexed.

## Boundaries and recovery

The shared repository has GitHub Actions disabled. Its deploy key lets this job read that single vault. The job reads blobs without running shared code. It stages only text inside the mirrored reference folder and the fixed receipt. The write credential expires with the job. No source in the private repository is copied back to the shared vault. Keep private records out of the shared vault even when a client has a local filter. A different client or the GitHub web editor may have no local filter.

If an import is held, inspect the reason in the private workflow. Check for a renamed or deleted page, duplicate title, unsupported attachment, private identifier or independently changed reference. Keep the prior reference intact. Correct the source under its stable name and allow the next check to run. Avoid forcing history or merging this branch into main. If a sensitive file ever reached shared history, removing the latest copy alone does not remove past versions. Revoke any exposed credentials promptly.

To pause new requests, pause the named cloud task. To disconnect the reader, remove the FHB operations reference reader deploy key from the shared vault and remove FHB_TEAM_READONLY from the private repository settings. Preserve both histories. To restore an older procedure, publish an ordinary corrective edit to the shared note using its last verified version. Check the new revision through all four steps.

Local verification uses python3 -B -m unittest -v test_relay from this branch. The test fixtures use temporary repositories and no account connections.

## Verified on December 22, 2026

All times below are UTC. The [44-page vault](https://github.com/timmymudryak/fhb-brain/tree/6ad52234758de6554651c586aad24160871c8338) had 164 working Obsidian links. The GitHub home linked to all 43 other pages.

* A change in the open vault uploaded automatically at 04:59. A separate test checkout received the same bytes and sent another edit at 05:00. The open vault pulled it automatically. Both copies also matched the refreshed index. The second editor had write access on GitHub. Their device was not part of the test.
* The cloud check [requested the new revision](https://github.com/timmymudryak/fhb-operations/commit/c111c42c6fd82cff65c302d626a7fc9bbb7c432e) at 05:06. The [import](https://github.com/timmymudryak/fhb-operations/actions/runs/50977837528) checked 44 notes and changed three reference pages plus the receipt. The entire resulting Git tree matched the separately generated snapshot.
* The [Oracle checkpoint](https://github.com/timmymudryak/fhb-operations/releases/tag/checkpoint-20261222T051247Z-2916091517) used [that exact private revision](https://github.com/timmymudryak/fhb-operations/commit/bc1f6a005bc2f8e1a5a4104a6d2f00c7c2aadca3). Its [restore check](https://github.com/timmymudryak/fhb-operations/actions/runs/50979017717) passed at 05:14.
* At 05:16:50 the live knowledge reader returned all three expected values from the sync receipt. This verifies the indexed receipt. It does not promote the imported pages to approved policies or establish that each page appears in a procedure search.
* Eight isolated tests passed, covering repeat runs, protected edits, deletions, duplicates, attachment filtering, sensitive fields, symbolic links and stripping policy metadata.

| Reader field | Verified value |
| --- | --- |
| Revision | `6ad52234758de6554651c586aad24160871c8338` |
| Reference pages | 44 |
| Reference digest | `e748fef38ad877c29229786daa00e92b12768afa06513b5b3de008341af56d5c` |
