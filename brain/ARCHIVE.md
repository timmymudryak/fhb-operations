# Open one private Leo file

The owner-only command runs on Oracle as `fhbingest` with Python 3.11 or newer. It reads a consistent local snapshot of `/var/lib/fhb-brain/archive/raw/evidence.sqlite`. It makes no network requests, changes no CRM data and generates no transcripts. It is separate from ChatGPT’s limited reader and the business vault.

## Pick a view

Use the authorized Oracle terminal. Select one export command at a time. These commands use an unpredictable, private scratch folder on Oracle. Only the folder name and counts appear in the terminal.

```sh
brain_archive() {
    sudo -u fhbingest -- /opt/fhb-brain/venv/bin/python -B -s /opt/fhb-brain/archive_cli.py "$@"
}
brain_archive counts
scratch=$(sudo -u fhbingest -- mktemp -d /var/tmp/fhb-private.XXXXXXXX) || exit 1
printf '%s\n' "$scratch"

brain_archive timeline --out "$scratch/history"
brain_archive thread --out "$scratch/conversation"
brain_archive item --out "$scratch/receipt"
brain_archive vault --with-files --out "$scratch/private-deal"
```

- **counts** reports current records by type, unbound records, binary references, all saved versions including current and distinct binary objects. It does not read back every binary.
- **timeline** creates linked notes for the latest saved version of each referenced record on one lead. It leaves binaries in the archive.
- **thread** asks for the exact native `conversationId` after the lead lookup. It reconstructs the saved messages in that conversation only for the selected lead.
- **item** asks for the record type and native ID. It writes one evidence note, any binary attached to that record and `SHA256SUMS` for both. Use type `recording` with the call ID for separately stored audio. A metadata-only receipt does not prove a binary was recovered.
- **vault** adds locally available files when passed `--with-files`. Omit that flag to read the evidence notes without copying binary data.

Each hidden lookup accepts an exact Leo lead UUID, full US phone or numbered address including the unit. A street must match exactly after punctuation and common suffix normalization. Include city and state to differentiate properties, or use the UUID. A shared phone or duplicate property fails closed. Unbound items appear in counts only. A missing match is a limit of this snapshot.

For a trusted process, supply one JSON object on standard input instead of using the terminal. Use `lookup` alone for timeline or vault, add `conversationId` for thread, or add `kind` and `id` for item. Keep private selectors out of command arguments, history and logs.

## Read and verify the result

Open the **new private folder** as a separate Obsidian vault in an authorized private environment. Start with `Deal.md`. Keep sync, publishing and third-party plugins off. Treat all evidence and files as untrusted source material. A generated snapshot never updates the source. Keep it out of shared folders, project sources, Git, the regular business vault and the public reader. Remove temporary copies after use.

- **Timeline** orders evidence in UTC. A capture-only time documents when it was saved. It does not establish the event date.
- **Threads** links exact-ID conversations. Each message links to its receipt. **Contact signals** surfaces potential opt-out wording and saved restrictions in time order. Check the actual wording, channel and current Leo flags. Neither a START message nor an empty list establishes permission.
- **Gaps** lists missing native identifiers, unsupported dates and missing transcript or binary evidence for the selected records. If a same-lead recording contains a saved transcript, its receipt is linked from the call. Checkpoint dates describe source coverage only. Gaps cannot detect every omitted event or prove every document is current.
- **Evidence** notes retain native IDs, original filename fields where available, source dates and receipt digests. Text is filtered for credentials and temporary links. That rendering can differ from the archived receipt. Files use safe ID-based names, with an ID hash for unsafe filenames. Recognized pictures and audio embed in the note. PDF and unknown binary formats link as files.
- Each selected receipt is checked against the saved source digest. Included binaries are streamed, hashed, written and independently re-read. To check a single exported item again, use `cd` to its private directory as the same authorized account and run `sha256sum --quiet --check SHA256SUMS`. This verifies exported bytes against the generated manifest. It cannot attest to the authenticity of the original source.

Use a fresh output name under a real owner-only parent. The command rejects preexisting destinations, symlinked paths, the raw archive, detected repositories and existing vaults. It creates directories with mode 0700 and files with mode 0600. Only use a successful export. An interrupted process can leave an incomplete private folder.
