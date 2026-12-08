import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deployment/oracle"))
from backup_mode import backup_mode


class BackupModeTest(unittest.TestCase):
    def test_running_scheduler_picks_up_cutover_and_rollback(self):
        with tempfile.TemporaryDirectory() as folder:
            mode = Path(folder) / "backup-mode"
            inherited = {"FHB_CLOUD_MODE": "rehearsal"}
            self.assertEqual(backup_mode(inherited, mode), "rehearsal")
            mode.write_text("primary\n")
            self.assertEqual(backup_mode(inherited, mode), "primary")
            mode.write_text("rehearsal\n")
            self.assertEqual(backup_mode({"FHB_CLOUD_MODE": "primary"}, mode), "rehearsal")
            mode.write_text("")
            with self.assertRaises(ValueError):
                backup_mode(inherited, mode)
