# Google Ads reporting in Nucleus

## What runs today

Fast Home Buyer had one enabled Google Ads script on November 29. Google showed a daily 7–8 a.m. schedule and a 7:51 a.m. run that day. Its label was “Finished with no changes.” The stored Base44 receipt for the November 28 reporting date recorded five successful queries and one failure.

| Feed | Source result for November 28 |
| --- | --- |
| County performance | Successful query, zero rows. November 27 was the latest date with data. |
| County conversions by action | Successful query, zero rows. |
| Campaign targeting | 52,338 campaign and geographic criterion memberships. |
| Geographic targets | 2,881 geographic identities. |
| Conversion actions | 44 definitions. |
| Account changes | Google rejected the date range. Coverage for the date is unknown. |

The previously exported Base44 template differs from the script in the Ads account. The encrypted Nucleus system archive contains a credential-cleared copy taken from the account and a dated observation with its SHA-256 checksum. The private restore checks those bytes. The working replacement is downloadable in Nucleus under **Settings → Locations → Download the Google Ads reporting script**. A new private sender credential belongs in the Google Ads account editor. [Replacement script](../nucleus/server/google-ads-sender.gs)

## Reading the report

Open **FHB Operations → Reports → Nucleus source reconciliation** in Obsidian. The original sender section gives the production source’s date and result for each feed. The independent delivery section shows stored deliveries, pending submissions, rolled-back submissions, incomplete batches and the latest daily county result. Pending and failed entries carry a receipt and attempt count. Open the current signed-deal handoff separately for property decisions.

| Operator sees | What to do |
| --- | --- |
| No completed independent delivery | Check the scheduled script's destination. Before transferring it, verify the approved HTTPS host and the administrator's replacement sender credential. |
| Pending | Check the same receipt again. A report can take several parts. A daily result is published when all parts have committed. |
| Rolled back | Check the private installation log and correct the affected source or payload. Resubmit. Previously stored records keep their identities. |
| Incomplete batch | Identify the missing part. Redeliver the original batch. A repeated stored part returns its original receipt. |
| Failed query | Treat the affected feed as unknown. Review the named query and verify a corrected run for the affected report date. The other available feeds can still be stored. |
| Third consecutive zero day | Check the Google account's county performance report for all three dates. Repeated delivery of one date counts once. Location coverage and actual campaign spend can differ. |
| Change with incomplete details | A location change stays in the observation history until its operation and targeting direction can be established. An update alone cannot establish that targeting began or ended. |

The account-change query uses up to 30 account-local calendar dates. At Google's 10,000-result limit the reader divides the interval and retries. It flags an interval that still exceeds the limit at one-second resolution. The receipt preserves the unresolved status. [Google Ads change events](https://developers.google.com/google-ads/api/docs/change-event) · [Google Ads resource change operations](https://developers.google.com/google-ads/api/reference/rpc/v26/ResourceChangeOperationEnum.ResourceChangeOperation)

## Transfer and acceptance

1. Use the approved continuously running HTTPS installation. An administrator downloads the replacement and configures its intake address and sender credential in a separate private script. Keep the daily production schedule on the current sender during acceptance.
2. Manually send yesterday’s data to the independent installation. Compare the report date in the Ads account time zone, the six query results and county totals with the source for that date. Check both the stored receipt and the visible report. Compare campaign targeting memberships, the source change-event IDs and the count of unresolved locations.
3. When checking conversion leads, look at the action selections in Locations settings. The November 29 capture had 44 definitions and zero selected. Its 276 stored conversion breakdown rows used full Google resource names. The replacement recognizes the equivalent action ID for filtering. Any change to which actions count is a separate business decision.
4. After owner approval, transfer the schedule to the tested sender. Verify the first scheduled receipt against Google and take a new encrypted system checkpoint. If that check fails, return the schedule to the prior script and keep its original source and credential available in the private account.
5. For past dates, set both backfill dates in the private editor, run the range manually and review any failed dates listed in the run. A single date works by entering the same date twice. Backfill reads historical performance and conversion rows. Live targeting and account changes have their own collection dates. Clear both backfill fields when returning to daily reporting.

The recovery exercise runs the downloadable script against six controlled source feeds and the actual receiver. It checks county identities across states, conversion IDs, uncertain changes, repeat submissions, reversed parts, a rolled-back write and a corrected delivery. A separate volume check preserves 52,338 sample campaign memberships. Production acceptance still requires a real delivery to the approved host. [Team host](team-host.md) · [Recovery](recovery.md)
