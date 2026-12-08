# Cloud editing and hourly recovery

Open the [private playbooks](https://github.com/timmymudryak/fhb-operations/tree/main/vault/FHB%20Operations) to edit the Markdown files used by the Obsidian desk. Save on the main branch or merge a reviewed change. Oracle applies incoming playbook edits at its next capture. Competing edits are held with both versions intact. The former desktop vault is a dated copy after cutover.

Use **Open FHB Nucleus** for SOPs, the training library, call recordings and the private report desk. Use **Open n8n** for the native workflow editor. These launchers open a private SSH connection from an enrolled computer. The launcher starts n8n over the enrolled SSH connection and waits for its native readiness check. A cold start on the free server can take several minutes. Oracle checks for editor connections every 30 seconds. After ten minutes without an active or recently closed connection, it releases the editor's memory. The five production workflows use their own always-running scheduler, including while the editor sleeps or every computer is closed. The editing database stays on Oracle. Its first owner chooses their login once.


## What an hourly checkpoint contains

At twelve minutes past the hour, the Oracle scheduler captures changes to playbooks, vault configuration, studio programs, onboarding materials and native workflow drafts and published versions. It also checks the report inputs, database, dated source evidence and the private Oracle decision history. The encrypted recovery index identifies every captured editing source and the separate verified Nucleus system and recording releases. Unchanged recording bytes can be recovered from the earlier release identified in that index. A fresh GitHub runner decrypts each new checkpoint, verifies its file hashes and rebuilds all six operating reports. The two original pre-cutover report sets remain available through the index.

The private repo keeps approved playbooks and working definitions in Git history. Recovery releases hold the encrypted private records. The recovery key, live app authorization and server login keys are managed separately. A replacement host needs its own credentials and permitted administrator address.

## Restore on a replacement server

1. Use the [operations recovery instructions](../../docs/recovery.md) to restore the named production checkpoint into a new directory. Run `tests/checkpoint.py` there. It checks the manifest, report inputs, evidence and both native workflow registers.
2. Read `primary/index.json` in the decrypted copy. Use the exact code commit and Nucleus tag it records. Use the [Nucleus recovery instructions](../../docs/nucleus.md) to restore the system with its referenced recording library. Check record counts and media hashes and verify private role access before making it live.
3. Use the reports and inbox under the primary checkpoint’s vault directory for the current desk. The linked Nucleus snapshot also contains the reports as they looked when that database was saved. Restore the desk drafts and published versions from the apps register. Restore the production scheduler separately from its own register. Rebind the corresponding credentials and verify schedules before enabling a replacement writer. The source definitions alone do not activate a schedule.
4. Point the private editors and the backup job at the restored vault, workflow database and Nucleus system. Check a full primary run against the independent restore before retiring the previous writer.
