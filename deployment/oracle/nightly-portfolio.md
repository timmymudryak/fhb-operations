# Nightly Leo portfolio review

The portfolio clock is set to **8:30 p.m. Pacific every day**. The second clock runs at minutes 8 and 38 to retry an incomplete run or catch up after a host restart. The first clock after installation checks the most recent business day due. A completed date has a private report and checksum. Subsequent checks verify that receipt before skipping the date.

The review lists current and archived Leo leads. It reads the messages and replies visible to FHB’s existing underwriting reader in `#uw`. Its coverage statement includes the actual lead count, oldest visible Slack message, thread counts, matched leads and identity holds. The December 3 desktop review included additional channels, direct messages and documents. Those sources need their own authorized external connection for nightly coverage. [December 3 review and dated offers](https://docs.google.com/spreadsheets/d/1Q9r7dmtnLEHtXMiz18c9RYEUlitUfJg1/edit)

## Prices and other fields

- **Asking price** is the seller’s stated price. A verified blank can use the native editor after the source and identity are checked again.
- **List price** requires evidence that the subject property was actually marketed at that price. A price target, comparable sale or agent recommendation stays in the evidence review. The writer requires a native route that protects a concurrent edit. A missing safeguard produces a hold with the source.
- **Last offer** is an FHB offer delivered to the seller. The dated evidence report retains the delivery date when explicit, the Slack reporting time and the message link. An offer can appear on successive daily snapshots. Leo’s standard offer field assigns current activity credit and is excluded from this writer.
- Specific property facts, underwriting values and attributed seller statements have separate evidence rules. Only supported controls can save a blank. A filled value, including zero or false, remains protected. Conflicting evidence is recorded in the private report.
- The December 3 saved-field ledger prevents a nightly pass from refilling a value staff deliberately cleared. The daily and five-minute Oracle workers share the native-write lock. The portfolio job journals each intended change before submission, reopens the native record and checks activity. An uncertain submission is reconciled before another write.
- The job produces no seller outreach, appointments, tasks or partner Slack messages.

## Evidence and recovery

Oracle stores a compressed private report under `/srv/fhb/system/runtime-state/cloud-jobs/nightly-portfolio/`, named for the business date and n8n execution. It includes the lead IDs, matched original source conversations used for decisions, offers, changed fields and holds. Read `last-complete.json` to find the latest completed report. The health file describes the latest attempt, including an incomplete first read. The Oracle backup workflow includes the completed report, historical exclusions and write receipts in the encrypted recovery package. Its GitHub Actions recovery summary shows the business date and counts when those files are present. [Private recovery runs](https://github.com/timmymudryak/fhb-operations/actions/workflows/recovery.yml)

## Deployment and verification

Prepare the private exclusions using `portfolio_seed.py` with the December 3 `final-readback.json` and an owner-only destination. The source receipt is in the [encrypted December 3 recovery release](https://github.com/timmymudryak/fhb-operations/releases/tag/leo-portfolio-20261203-04f1f8af). The installer checks the digest of the 148 field exclusions on 112 leads. Only those IDs and field names need to be copied to the server.

Deploy the reviewed revision to the existing Oracle checkout. On the server, run the following with the path to the staged exclusions. Installation publishes only the portfolio workflow, checks the other active workflow versions, and restarts the scheduler under its existing job locks.

```sh
sudo python3 -B /srv/fhb/repo/deployment/oracle/portfolio_schedule.py install /srv/fhb/seed/portfolio-write-history.json
```

After a clock run, verify the scheduler execution and private report together.

```sh
sudo -u fhb python3 -B /srv/fhb/repo/deployment/oracle/portfolio_schedule.py verify
```

Verification checks the published workflow and clock, trigger-mode execution, business date, saved report checksum and coverage counts. A manually started test or a saved workflow definition cannot pass it. The existing underwriting-reader and native-writer enrollments remain on the server. This workflow needs no ChatGPT schedule, Mac service or daily staff login.

Additional live Slack sources require a separately enrolled read-only connection on Oracle. The enrollment pins the FHB workspace, conversation ID, conversation type and reader identity. A two-person DM must also pin the other participant. The job reads only enrolled conversations. Group DMs and attachments outside the text/replies feed are outside the nightly reader’s coverage.
