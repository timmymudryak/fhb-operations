import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nucleus"))
from knowledge import sync
from maintenance import check_run, checkpoint_revision


class NucleusMaintenance(unittest.TestCase):
    def test_joined_checkpoint_decouples_reports_and_still_tracks_library_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            system = Path(tmp)
            reports = system / "FHB Operations/Reports"
            library = system / "Nucleus library"
            reports.mkdir(parents=True)
            library.mkdir()
            cfg = {"vault": system, "reports_in_primary_checkpoint": True}
            with patch("maintenance.revision", side_effect=lambda s: {"system": "original"}):
                first = checkpoint_revision(system, cfg)
                independent = checkpoint_revision(system, {"vault": system})
                (reports / "Example.md").write_text("New report")
                self.assertEqual(first, checkpoint_revision(system, cfg))
                self.assertNotEqual(independent, checkpoint_revision(system, {"vault": system}))
                (library / "Procedure.md").write_text("A new procedure")
                self.assertNotEqual(first, checkpoint_revision(system, cfg))

    def test_source_edits_reach_obsidian_once_and_existing_operator_edits_are_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            system = Path(tmp)
            vault = system / "vault"
            row = {"id":"sample", "title":"Procedure", "body":"First published version", "status":"Live"}
            with sqlite3.connect(system / "nucleus.sqlite") as db:
                db.execute("CREATE TABLE records (entity, id, body)")
                db.execute("INSERT INTO records VALUES ('Document','sample',?)", (json.dumps(row),))
                db.commit()
                source = lambda: sync(system, vault, "http://127.0.0.1")
                self.assertEqual(source()["count"], 1)
                page = next((vault / "Procedures").glob("*.md"))
                self.assertIn(row["body"], page.read_text())
                row["body"] = "New approved version"
                db.execute("UPDATE records SET body=?", (json.dumps(row),))
                db.commit()
                self.assertEqual(source()["saved"], 1)
                self.assertIn(row["body"], page.read_text())
                self.assertEqual(source()["saved"], 0)
                page.write_text(page.read_text() + "\nOperator observation\n")
                row["body"] = "Later approved change"
                db.execute("UPDATE records SET body=?", (json.dumps(row),))
                db.commit()
                self.assertEqual(source()["conflicts"], [str(page.relative_to(vault))])
                self.assertIn("Operator observation", page.read_text())
                self.assertIn(row["body"], (vault / "Source versions to review" / page.relative_to(vault)).read_text())

    def test_failed_checkpoint_retries_once_and_new_source_can_recover(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            pending_file = folder / "pending.json"
            pending = {"verification":"123", "revision":{"system":"first"}}
            failure = {"status":"completed", "conclusion":"failure", "url":"https://example.test/run", "attempt":1}
            with patch("maintenance.command", side_effect=[json.dumps(failure),""]) as gh:
                self.assertEqual(check_run(pending,pending_file,folder,pending["revision"]), "waiting")
                self.assertTrue(pending["retried"])
                self.assertIn("rerun", gh.call_args_list[-1].args)
            failure["attempt"] = 2
            with patch("maintenance.command", return_value=json.dumps(failure)):
                with self.assertRaisesRegex(ValueError,"needs attention"):
                    check_run(pending,pending_file,folder,pending["revision"])
                self.assertEqual(check_run(pending,pending_file,folder,{"system":"new"}), "superseded")
                self.assertTrue((folder/"superseded.json").is_file())
                self.assertFalse(pending_file.exists())
