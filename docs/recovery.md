# Restore on another computer

The private Git repository contains the vault’s operating notes, native n8n definitions, launchers, source library and the dependency lock for n8n 2.49.8. GitHub Actions can build the system and reconstruct the saved reports while the original Mac is offline. Use a new directory so an existing vault or n8n installation keeps its data.

## Restore the tools

1. Sign into GitHub on the new computer and clone this private repository. Install Python 3.9 or later, Node 24.22.3 with npm, and Obsidian. GitHub CLI is used for private release downloads.
2. From the checkout run the following commands.

```sh
npm ci --prefix runtime --no-audit --no-fund
python3 -B scripts/restore.py --to "$HOME/FHB-recovered"
```

3. In Obsidian, open `$HOME/FHB-recovered/YIMMY FHB3M` as a vault. Open **FHB Home**. The restoration localizes the desk links, creates a new n8n database, imports all saved workflows as inactive and installs the real working notes.
4. On macOS use the studio’s launchers. On Linux or macOS use the command below to rebuild all six operational reports from the recovered inputs.

```sh
python3 -B scripts/run_recovered.py --system "$HOME/FHB-recovered" desk --saved
```

 Use **Open n8n.command** for the editor. The first editor login belongs to the person setting up the new instance.

## Recover the report inputs without the original Mac

For the complete restore in one command, install the pinned runtime, then run the command below from the checkout. It creates a temporary recipient, verifies the GitHub run, decrypts the checkpoint and imports the system into an empty folder.

```sh
python3 -B scripts/recover.py --tag CHECKPOINT_TAG --to "$HOME/FHB-recovered"
```

For the manual route, choose a checkpoint under [Releases](https://github.com/timmymudryak/fhb-operations/releases). Make a one-time recipient key on the new machine. The private key stays there.

```sh
python3 scripts/install_age.py "$HOME/.local/bin"
mkdir -m 700 "$HOME/fhb-recovery-keys"
"$HOME/.local/bin/age-keygen" -o "$HOME/fhb-recovery-keys/new-machine"
"$HOME/.local/bin/age-keygen" -y "$HOME/fhb-recovery-keys/new-machine"
```

Open [Verify or recover encrypted report inputs](https://github.com/timmymudryak/fhb-operations/actions/workflows/recovery.yml), select **Run workflow**, paste the release tag and the new public key beginning with `age1`. The owner-only job checks every file, rebuilds six reports, and produces **recovered-inputs** encrypted to the new machine. Download and unzip the one-day artifact into an empty working folder. Then run these commands from the checkout, substituting the path of the downloaded file.

```sh
umask 077
"$HOME/.local/bin/age" -d -i "$HOME/fhb-recovery-keys/new-machine" -o "$HOME/fhb-recovery-keys/inputs.tgz" /path/to/recovery.age
python3 -B scripts/backup.py unpack "$HOME/fhb-recovery-keys/inputs.tgz" "$HOME/fhb-recovery-keys/verified"
python3 -B scripts/activate_inputs.py "$HOME/fhb-recovery-keys/verified" "$HOME/FHB-recovered"
```

The restored snapshot includes the saved Leo census, report-specific financial and marketing fields, reviewed case decisions, handoff notes, seven prepared inputs and seven generated reports. Underlying bank statements, signed contracts, native n8n credentials and live account sessions remain with their original systems. Historical drill-down links into the old foundation can require original access. Use the restored operations desk for offline review.

## Live services

When a recovered Mac takes over daily tracking, close the old Mac’s capture automation. From the clean, current GitHub checkout, run `python3 -B scripts/enroll.py --system "$HOME/FHB-recovered"` before editing the recovered vault or workflows. Enrollment compares the restored notes, settings and native workflows with GitHub and creates the new machine’s baseline. Any differences are listed for review. Use **Save changes to GitHub.command** in the recovered studio for immediate capture. Point the desktop hourly save at this recovered command when transferring the schedule. The fresh install also needs the GitHub CLI signed in and age available to seal new checkpoints.

For fresh Leo reads, connect the new machine’s Codex app to Leo. A run with a saved source preserves its original date. The local drafting workflow also needs the inference runtime and model described in [local AI setup](local-ai.md). To run the model without the desktop interface, use the studio’s **Start local AI.command**. Existing report outputs and the on-demand GitHub recovery drill work independently of that service.

## Recovery key custody

Each checkpoint is encrypted on the uploading machine with age before it reaches GitHub. The repository holds only the public recipient. The private recovery identity is stored as a GitHub Actions secret and also under the original Mac user’s protected FHB GitHub folder. Repository administrators who can change trusted workflows have the ability to use that secret. The on-demand job accepts only the owner on main and delivers an encrypted artifact. [GitHub Actions secrets](https://docs.github.com/en/actions/concepts/security/secrets)

## Hosted verification

GitHub verifies the latest encrypted checkpoint at 02:17 and 14:17 UTC each day and after a new checkpoint is uploaded. The run summary gives the underlying Leo capture time and its age. The check also works on demand by leaving both inputs blank. [Hosted recovery checks](https://github.com/timmymudryak/fhb-operations/actions/workflows/recovery.yml)
