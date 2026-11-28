"""Exercise real Git trees and a separate mock vault for round trips, conflicts and deletions."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pull_notes
from restore import configure


class NoteSyncTests(unittest.TestCase):
    note = "vault/FHB Operations/Playbooks/Example.md"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.repo = self.root / "checkout"
        self.repo.mkdir()
        self.cfg = configure(self.root / "restored", sys.executable)
        self.local = self.cfg["vault"] / Path(self.note).relative_to("vault")
        self.store(self.local, "Original\n")
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Example author")
        self.git("config", "user.email", "fixture@example.invalid")
        self.store(self.repo / self.note, "Original\n")
        self.commit("Original")
        self.base = {self.note: hashlib.sha256(b"Original\n").hexdigest()}

    @staticmethod
    def store(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def git(self, *args, check=True):
        return subprocess.run(["git", *args], cwd=self.repo, check=check, capture_output=True, text=True)

    def commit(self, name):
        self.git("add", "-A")
        self.git("commit", "-m", name)

    def publish(self):
        self.commit("Incoming edit")
        revision = self.git("rev-parse", "HEAD").stdout.strip()
        self.git("update-ref", "refs/remotes/origin/main", revision)
        self.git("checkout", "--detach", "HEAD^")
        return revision

    def sync(self):
        with patch.object(pull_notes, "STATE", self.root / "state"):
            pull_notes.fast_forward(self.git, self.cfg, self.base)

    def test_updated_note_and_resume_after_local_write(self):
        self.store(self.repo / self.note, "Revised\n")
        target = self.publish()
        self.local.write_text("Revised\n")
        self.sync()
        self.assertEqual(self.git("rev-parse", "HEAD").stdout.strip(), target)
        self.assertEqual(self.local.read_text(), "Revised\n")

    def test_concurrent_edits_preserve_both_versions(self):
        self.store(self.repo / self.note, "New GitHub wording\n")
        self.publish()
        self.local.write_text("New local wording\n")
        before = self.git("rev-parse", "HEAD").stdout
        with self.assertRaisesRegex(ValueError, "Both versions"):
            self.sync()
        self.assertEqual(self.git("rev-parse", "HEAD").stdout, before)
        self.assertEqual(self.local.read_text(), "New local wording\n")

    def test_renamed_note_moves_to_new_name_and_preserves_recovery_copy(self):
        renamed = self.note.replace("Example", "Renamed")
        (self.repo / self.note).rename(self.repo / renamed)
        target = self.publish()
        self.sync()
        self.assertFalse(self.local.exists())
        self.assertEqual(self.local.with_name("Renamed.md").read_text(), "Original\n")
        archived = self.root / "state/recovered-vault-notes" / target / Path(self.note).relative_to("vault")
        self.assertEqual(archived.read_text(), "Original\n")

    def test_program_change_stops_the_whole_batch(self):
        self.store(self.repo / self.note, "Incoming note\n")
        self.store(self.repo / "workflows/local.py", "# example\n")
        self.publish()
        with self.assertRaisesRegex(ValueError, "workflow, setting or program"):
            self.sync()
        self.assertEqual(self.local.read_text(), "Original\n")


if __name__ == "__main__":
    unittest.main()
