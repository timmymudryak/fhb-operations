---
status: "reference"
area: "Shared team notes"
---

Business reference only. Confirm process changes against the approved operating procedure.

# Using the team vault

Open FHB Brain to choose a job. After an edit, check the Git status in Obsidian before closing the app. Save once to the shared copy. Leave personal notes in your separate vault.

## On another desktop

1. Accept the invitation using your own GitHub account. Open the private repository in GitHub Desktop and choose Clone. Pick a new empty location outside other sync services.
2. In Obsidian, open the cloned folder as a vault. Install **Git** by Vinzent from Community plugins and enable it in this vault only. Authenticate with your own GitHub account.
3. In Git settings enable pull on startup, a one minute auto pull interval and a one minute auto commit and sync interval. Keep pull before push on. Leave force push off. Use a private no-reply address in Git. If authentication fails, fetch in GitHub Desktop and confirm the same account can access this repository.
4. Test a short procedure edit here. Confirm it appears on GitHub. Pull another editor’s change back and confirm both edits remain.

## When two edits overlap

Keep both versions. Compare the affected paragraphs with the editor, reconcile them and check the final GitHub version. Never force a push. A note that has only been saved locally cannot reach another device until the push finishes.

Use How rules change to tell a correction from a proposed policy.

## Check a save

Open the changed note on GitHub and compare the last sentence with the one in Obsidian. If the sentences differ, keep the app open and check the sync status before editing on a second device.

## Oracle reference copy

Save general procedures as plain Markdown in Team, Decisions, Reference, Playbooks or Templates. Keep note titles free of names, addresses and phone numbers. Keep a stable filename when revising a note. Deletions, renames, unexpected files or private details can hold the entire reference update for review. To retire a method, mark it superseded and direct readers to the current method.

The GitHub vault is the shared editing copy. Oracle reads validated notes for reference. Private records never need to go into this shared folder. Device settings and local checks do not travel with a clone.
