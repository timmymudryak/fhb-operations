# Base44 operating coverage

The signed-in workspace contained one app, **THE NUCLEUS**. Its retained source contains 37 named backend functions and five configured workflows. The independent application uses the original screens and business logic with a local database, protected media and n8n reports. The recovery drill uses a disposable installation. It checks the actual routes that each screen calls. The simulated services in the table receive their requests inside the test process.

## Procedure library

| Original function | Replacement and verification |
| --- | --- |
| `buildExport` | Exports all six original library collections. An unchanged recovery matched all source fields by ID and every original Markdown file. |
| `saveDocument` | Creates and edits the procedure and its snippets in one transaction. The drill checked a valid save, changelog and rollback of an incomplete save. |
| `markReviewed` | Records the review date and reviewing person. Saving a draft preserves its review date. |
| `logCopyEvent` | Records a copy against the visible procedure and its own snippet. The drill read back the copy event. |
| `deleteDocument` | Removes the selected procedure and its own sections and snippets and records the deletion in its history. Tested on a newly imported test procedure. |
| `importLibrary` | Accepts original flat exports and nested procedure imports. A replay of the full existing library retained its counts, child IDs and order. A later nested title edit retained the same script section and snippet. |
| `upsertSopShells` | Creates draft shells and missing sections. Running it twice on the restored installation added no duplicate procedures. |
| `importAcquisitionsCurriculum` | Installs the source curriculum. A second run on the disposable copy added no duplicate procedures. |
| `syncToDrive` | Compares each Markdown file and the full export to its saved copy. A test Drive service exercised updates, moves, retirement, conflicts and interrupted operations. Production publication still requires its own connection and writer cutover. |

## People, training and daily work

| Original function | Replacement and verification |
| --- | --- |
| `ensureUserDepartments` | Applies required Shared access for a joined member. |
| `updateUserDepartments` | An administrator can assign departments. The response and resulting Shared access were verified. |
| `syncManagerFlag` | Reconciles management access from actual rep assignments and the administrator role. |
| `initOnboardingAssignments` | An enrolled rep initializes the original program. Repeating the operation preserves existing tasks and creates no duplicate assignments. |
| `generateRecurringTasks` | Checks the Week 2 readiness condition and current period. Repeating the operator action in the drill created no duplicate occurrences. |
| `selectScriptVersion` | Saves a manager’s approved script format, verified by reading back the selection. |
| `submitQuiz` | Scores an actual assigned quiz using the restored scoring program. The drill checked an eligible rep’s result and ownership restrictions. |
| `updateAssignmentStatus` | Routes work through the rep and designated manager. The drill checked manager feedback and restrictions on approval by another rep. |
| `saveSelfReview` | The rep saved an owned Week 1 draft on the restored installation. Production Slack delivery on submission requires the original bot connection. |
| `saveCallReview` | The manager saved a draft, completed the scored review and the rep attached a self-assessment. |
| `saveDailyEntry` | A rep submitted a KPI and updated it for the same day. An authorized manager correction retained the rep's identity. |
| `postKpiToSlack` | Exercised a rep's post from the saved KPI and its acknowledgment using a local Slack substitute. No production message was sent. |

## Recordings and reference resources

| Original function | Replacement and verification |
| --- | --- |
| `listRecordedCalls` | Checks every visible group and part against the restored database, including publication status. |
| `getRecordingMediaUrl` | Each of 32 original references played through an authenticated stream. The drill verifies original bytes, permissions and partial playback. |
| `manageCallGroup` | Creates a recording group, adds, reorders and edits parts while preserving the related audio. |
| `manageRecordedCall` | An older standalone upload receives a group and part title. The file keeps its media reference. |
| `migrateRecordedCallLeads` | Recovered a historical ungrouped recording on the disposable database and ran the conversion twice to check duplicate handling. |
| `getLoomEmbeds` | The original video resource lookup read its duration from a local Loom substitute. Linked third-party videos still depend on their publisher and permissions. |
| `slackSearch` | A signed practice Slack request resolved a joined account and returned a private response. Production needs its bot, signing secret and workspace binding. |

## Marketing, geography and legacy reports

| Original function | Replacement and verification |
| --- | --- |
| `ingestAdsReport` | The recovered sender exercised all six fixture feeds through the private HTTP receiver. Verified stored receipts, replay, partial batches, rollback, corrected delivery and 52,338 sample targeting memberships. The live Google Ads account still uses the source installation. [Delivery and transfer](ads-delivery.md) |
| `rotateAdsSecret` | An administrator created a replacement sender credential inside the disposable installation and used it for the synthetic report. |
| `geocodeCities` | Resolved Monroe, North Carolina from the restored city dataset. |
| `getGeoTopologyUrl` | Returned the independent topology route and downloaded the saved map. |
| `getCountiesHrUrl` | Returned the independent county map and downloaded its contents. |
| `vendorCities` | Read the retained upstream city table through a local substitute and verified the replacement map route. |
| `vendorTopology` | Read the retained upstream topology through a local substitute and verified its saved resource. |
| `vendorCountiesHR` | Read the retained upstream county dataset through a local substitute and verified its saved resource. |
| `monday-performance` | Read the historical performance snapshot. The active transaction and task desks use Leo. |

## Original workflows

| Original trigger | Replacement behavior |
| --- | --- |
| Ensure User Departments on signup | The local identity service applies Shared access when an authorized joined profile is written. The recovered roster distinguishes three joined people from four pending invitations. |
| Sync Manager Flag on rep assignment change | Creating, updating or removing an assignment to a manager in RepOnboarding reconciles the manager's access in the same database transaction. |
| Sync on Document Change | The independent Drive service observes committed source revisions and verifies each published file. Production writing is currently off. |
| Sync on Snippet Change | The same service observes snippet changes and also handles script section edits. |
| Nightly Drive Sync | The replacement checks for the first available run after 2 a.m. New York time, including after downtime. An enabled writer requires renewable authorization. |

On November 29 at 9:06 p.m. Pacific the production exports contained 446,666 records across all 26 tables. The independent system added 2,214 geography records and 370 targeting events, then updated 2,929 existing records. A second comparison found zero missing, extra or differing rows across 9,369,024 comparable fields. The production user screen showed three joined accounts and four entries with no join date, including one marked for deletion. Imported business records did not change access.

Obsidian’s **Nucleus source reconciliation** report shows the latest production comparison and the original import baseline. A replacement installation can repeat the comparison using the source files included in its encrypted Nucleus release. Repeat the production export when switching hosts. Shared team access, production integration connections and the owner-reviewed domain switch remain open. [Replacement system](nucleus.md) · [Drive procedures](drive-publication.md) · [Recovery](recovery.md)

The production dashboard showed all five workflows active on November 29. Base44 recorded its latest nightly Drive run as completed in 2 minutes 5 seconds. All 91 current Markdown files in Drive matched the corresponding source-rendered procedure byte for byte. Across six knowledge tables, all 713 records in the full nightly export matched their independent counterparts. The 35 additional snippets in the Base44 table have missing parent documents and are preserved in the full business backup.

The November 28 Ads sender receipt showed five successful queries and one failure. Google Ads rejected the account change history query’s date filter. The independent report shows which queries succeeded, which returned zero rows and which have unknown coverage. Production confirmation still requires a successful sender rerun. Google documents the bounded date filter and result limit for change-event queries. [Google Ads change events](https://developers.google.com/google-ads/api/docs/change-event)
