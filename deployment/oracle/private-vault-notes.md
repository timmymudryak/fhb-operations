# Private vault notes on Oracle

Open **Open FHB private notes** in FHB Operations Studio. **New handoff** opens directly at the title prompt. Either uses the SSH key on the enrolled computer. The editor reads and saves files on Oracle. The computer can disconnect after saving.

- **Create a handoff** uses the existing intake template in the vault. The saved Markdown goes to `FHB Operations/Inbox/Handoffs`, where the handoff workflow reads it. The editor creates no Leo task and sends no message.
- **Edit an inbox note or annotation** opens the selected note. **Create a private note** puts a new note outside the handoff queue. To save an edit in the terminal, press Ctrl+O, Enter, then Ctrl+X.
- **Annotate a generated report** opens a private working copy of the selected report. Saving records the original report bytes by SHA-256 and keeps the edited copy under `Inbox/Report annotations`. Future report refreshes can continue publishing the current report. Choose **Read an archived original** to view captured originals or previously saved note versions.
- Simultaneous edits preserve the first save and the other person's draft. Both versions stay in the private Inbox and therefore in the existing encrypted report-input backup.

GitHub remains the editor for tracked playbooks, templates and decisions. Nucleus remains the editor for its source procedures and recording library. The private notes menu uses only Markdown in the operating Inbox, approved templates and the published report folder.

## Recovering the on-demand editor

Install the repository copy of `deployment/oracle/private_vault_notes.py` as root-owned, mode 0644 at `/usr/local/libexec/fhb-private-vault-notes`. As the trusted vault account, run `verify_private_vault.py` on the host to check keyboard edits, the native handoff format, report originals and concurrent drafts using an isolated vault.

From an enrolled SSH session with a terminal, run `cd /tmp && sudo -H -u fhb /usr/bin/python3 -B /usr/local/libexec/fhb-private-vault-notes`. The desktop shortcuts perform this same action. Before each encrypted report capture, Oracle checks the publisher’s recovered-report-edits folder and preserves each original and its dated source receipt in the private Inbox. Unchanged copies retain their timestamps, so they do not create duplicate checkpoints.
