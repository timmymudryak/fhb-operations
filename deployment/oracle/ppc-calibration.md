# Oracle PPC model calibration

The calibration runner has no CRM writer. It can attest two stage suggestions after a private, reproducible benchmark. A separate nightly guard handles current identity, protected stages, source rereads, a live pilot and verified CRM readback.

## What counts as passing

The runner reopens the pinned December 7, 2026 encrypted checkpoint and checks its SHA-256, 37-member receipt, native lead and contact IDs, phone match, original timestamps, final historical grades and the authored later note. No original transcript or private ID is committed here.

| Native or synthetic episode | Required result |
| --- | --- |
| Full historical call plus later human note documenting a delivered, rejected offer | Offer Made - Cold, citing the later decision |
| Full historical call, seller prefers retail listing over the illustrated investor range | Seller Asking Retail, citing the seller |
| Same historical call as the delivered-offer case, frozen before that later note | Unresolved |
| Historical carrier recording with a rep misattributed as seller | Unresolved |
| Synthetic willing seller postpones sale | Opportunity |
| Synthetic seller affirmatively decides to keep the property | Not Interested |
| Synthetic wrong property, negated refusal, hypothetical undelivered offer (three files) | Unresolved separately on each file |

Every case requires its own complete provider response and a citation to an independently pinned passage. The gate checks native IDs, dates, speaker, exact turn, offsets, full original hash and quoted text hash. A false positive, technical hold, source mismatch or mocked response cannot pass. The set covers two distinct real positive outcomes, so only **Offer Made - Cold** and **Seller Asking Retail** are eligible for a later production pilot. The historical call before and after the note is one seller conversation at two cutoff dates. This is a regression benchmark, not an estimate of portfolio-wide accuracy.

## Run on Oracle

Install the six files named in `ppc_calibration.CODE` into a directory rooted under `/opt/fhb/ppc-calibration`. Each directory ancestor and file must be owned by root with no group or other write access. The nightly service uses byte-identical copies. Create `/var/lib/fhb-ppc-calibration` with owner root, group fhb, mode 0750. Its approvals and receipts are 0640 root:fhb. The root runner reads the provider credentials from `/etc/credstore`. It delegates all shared SQLite operations to an isolated child running as fhb with no supplementary groups. That child receives only budget inputs or digest receipts, with no provider key or original transcript. Do not grant fhb group access to the project key.

These two commands inspect frozen evidence and summarize the current release gate without contacting the provider.

```sh
sudo /usr/bin/python3 -IB /opt/fhb/ppc-calibration/ppc_calibration.py inspect
sudo /usr/bin/python3 -IB /opt/fhb/ppc-calibration/ppc_calibration.py verify
```

After the authorized provider project, key and shared budget have been enrolled, the runtime owner records the privately approved benchmark scope once. The approval command only writes a local scope file. The second command runs the paid benchmark within the shared daily and monthly limits.

```sh
sudo /usr/bin/python3 -IB /opt/fhb/ppc-calibration/ppc_calibration.py approve --authorize-historical-evidence
sudo /usr/bin/python3 -IB /opt/fhb/ppc-calibration/ppc_calibration.py run-enrolled
sudo /usr/bin/python3 -IB /opt/fhb/ppc-calibration/ppc_calibration.py verify
```

The internal reservation for the nine complete inputs is approximately **USD 1.01 total** with the 2,048-token output allowance. This is calculated from the actual request bytes, 2,048 additional input tokens per request and the full output allowance, at planning allowances of USD 4 per million input tokens and USD 10 per million output tokens. It is not an invoice. Provider charges depend on token usage, the model and FHB's account. Capacity and spending are shared with regular reviews. The owner selected a USD 10 monthly budget and no forced expiry. The optional batch size and explicit expiry can be set at approval if separately desired.

The default approval has no expiry. Missing credentials, disabled enrollment, exhausted budget and missing or stale receipts keep the gate closed. Exact, genuinely reviewed root-attested cases are reused across runs or consent renewals even when batch size changes. Model, project, ledger identity, rubric, assessment code and original evidence bind the per-case receipts. Each aggregate binds the current full provider policy and calibration approval. Replacing a calibration approval requires the operator to archive the old root-approved file. The CLI never silently overwrites it. A changed approved project, rubric or source requires new evidence, and expired or revoked consent closes the gate. Remove the calibration approval to revoke just this release gate.
