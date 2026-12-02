import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deployment/oracle"))
import rehearse_backup as backup


class RehearsalTest(unittest.TestCase):
    def test_retry_restores_the_same_release_and_skips_verified_inputs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "cloud-jobs").mkdir()
            calls = []
            watched = []

            def fake_gh(*args):
                calls.append(args)
                if args[0] == "repo":
                    return json.dumps({"visibility": "PRIVATE", "nameWithOwner": backup.REPO})
                if args[0] == "workflow":
                    return "https://github.com/timmymudryak/fhb-operations/actions/runs/123"
                if args == ("api", f"repos/{backup.REPO}/actions/runs/123"):
                    watched.append(args)
                    if len(watched) == 1:
                        raise subprocess.CalledProcessError(1, "gh")
                    return json.dumps({"id": 123, "path": ".github/workflows/recovery.yml",
                                       "event": "workflow_dispatch", "head_branch": "main",
                                       "status": "completed", "conclusion": "success"})
                if args == ("api", f"repos/{backup.REPO}/actions/runs/123/jobs"):
                    return json.dumps({"jobs": [{"name": "recover", "conclusion": "success", "steps": [
                        {"name": "Verify every recovered input and report", "conclusion": "success"}]}]})
                if args[:2] == ("release", "create"):
                    return ""
                self.fail(f"Unexpected GitHub request: {args}")

            with patch.object(backup, "load_config", return_value={"runtime": root}), \
                 patch.object(backup, "saved_inputs_stamp", return_value=[["example", 1, 4]]), \
                 patch.object(backup, "seal", side_effect=lambda p: p.write_bytes(b"example")), \
                 patch.object(backup, "gh", side_effect=fake_gh), contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(subprocess.CalledProcessError):
                    backup.main()
                backup.main()
                backup.main()
            releases = [a for a in calls if a[:2] == ("release", "create")]
            self.assertEqual(len(releases), 1)
            self.assertRegex(releases[0][2], r"^oracle-test-\d{8}T\d{6}Z-[a-f0-9]{8}$")
            self.assertIn("--prerelease", releases[0])
            self.assertIn("--latest=false", releases[0])
            self.assertEqual(len(watched), 2)
            self.assertEqual(len([a for a in calls if a[0] == "workflow"]), 1)
            receipt = json.loads((root / "cloud-jobs/rehearsal.json").read_text())
            self.assertTrue(receipt["verified"])
            self.assertEqual(receipt["tag"], releases[0][2])

    def test_dispatch_visibility_retry_requires_verified_restore_step(self):
        run={"id":123,"path":".github/workflows/recovery.yml","event":"workflow_dispatch",
             "head_branch":"main","status":"completed","conclusion":"success"}
        jobs={"jobs":[{"name":"recover","conclusion":"success","steps":[{"name":"Verify every recovered input and report","conclusion":"success"}]}]}
        pending=subprocess.CalledProcessError(1,["gh","api"],stderr="gh: Not Found (HTTP 404)")
        with patch.object(backup,"gh",side_effect=[pending,json.dumps(run),json.dumps(jobs)]), patch.object(backup.time,"sleep") as sleep:
            self.assertTrue(backup.restored("123"))
            sleep.assert_called_once()

    def test_skipped_recovery_job_is_not_a_verified_restore(self):
        run = {"id": 123, "path": ".github/workflows/recovery.yml", "event": "workflow_dispatch",
               "head_branch": "main", "status": "completed", "conclusion": "success"}
        skipped = {"jobs": [{"name": "recover", "conclusion": "skipped", "steps": []}]}
        with patch.object(backup, "gh", side_effect=[json.dumps(run), json.dumps(skipped)]):
            self.assertFalse(backup.restored("123"))


if __name__ == "__main__":
    unittest.main()
