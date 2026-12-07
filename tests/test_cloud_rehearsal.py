import contextlib
import gzip
import hashlib
import shutil
import sqlite3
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
    def test_native_condition_and_pre_submit_receipts_in_encrypted_recovery(self):
        name="01234567-89ab-4cde-8abc-0123456789ab.custom_fields.property_condition"
        self.assertIsNotNone(backup.JOURNAL.fullmatch(name+".json"))
        self.assertIsNotNone(backup.JOURNAL.fullmatch(name+".2026-12-02T23-20-06.123456+00-00.presubmit.json"))
        self.assertIsNone(backup.JOURNAL.fullmatch(name+".credentials.json"))
        self.assertTrue(backup.REVIEWED_IMPORT.fullmatch("a"*64+".receipt.json"))
        self.assertTrue(backup.REVIEWED_IMPORT.fullmatch("reviewed-six-native-text-fields.json"))
        self.assertFalse(backup.REVIEWED_IMPORT.fullmatch("field-writer-enrollment.json"))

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

            fixture = b"Report note with original CRLF\r\n"
            source = root / backup.annotations.RECOVERED / "20261207T233212Z-fixture-training.md"
            source.parent.mkdir(parents=True)
            source.write_bytes(fixture)
            vault = root / "vault"

            def stamped_inputs(cfg):
                folder = vault / backup.annotations.DESTINATION
                archived = folder / (hashlib.sha256(fixture).hexdigest() + ".md")
                self.assertEqual(archived.read_bytes(), fixture)
                self.assertEqual(len(list(folder.glob("*.md"))), 2)
                return [[p.name, p.stat().st_mtime_ns, p.stat().st_size] for p in sorted(folder.glob("*.md"))]

            with patch.object(backup, "load_config", return_value={"runtime": root, "vault": vault}), \
                 patch.object(backup, "saved_inputs_stamp", side_effect=stamped_inputs), \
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

    def source_fixture(self,cloud):
        daily=cloud/"daily-evidence";daily.mkdir(parents=True)
        fname="2026-12-02.101.acquisitions.json.gz"
        (daily/fname).write_bytes(gzip.compress(b'{"candidates":[],"holds":[]}'))
        scan={"sources":{"acquisitions":{"artifact":fname,"sha256":backup.file_hash(daily/fname)}},
              "last_complete":{"receipt":"2026-12-02.101.receipt.json"}}
        (daily/"state.json").write_text(json.dumps(scan))
        (daily/"2026-12-02.101.receipt.json").write_text("{}")
        slack=cloud/"underwriting-slack";(slack/"threads").mkdir(parents=True)
        ts="1780958925.919059"
        thread='threads/'+ts+'.'+'a'*64+'.json.gz'
        (slack/thread).write_bytes(gzip.compress(b'{"text":"private test evidence"}'))
        (slack/"index.json").write_text(json.dumps({"threads":{ts:{"artifact":thread,"sha256":backup.file_hash(slack/thread)}}}))
        (cloud/"field-writes").mkdir()
        (cloud/"field-writes/review-required.json").write_text("{}")
        coverage={"eligible_threads":1,"properties":1,"messages":3,"source_holds":0,"ambiguous_or_unmatched":0}
        (slack/"seed-coverage.json").write_text(json.dumps(coverage))
        uuid="00000000-0000-0000-0000-000000000001"
        (cloud/"historical-field-receipts.json").write_text(json.dumps([[uuid,"asking_price"]]))
        originals=cloud/"original-evidence";originals.mkdir()
        catalog=originals/"catalog.json"
        catalog.write_text(json.dumps({"schema":1,"counts":{"references":1,"original_reviews":1},
                                     "records":{uuid:{"file_id":uuid,"reviewed":True,"sha256":"a"*64}}}))
        (originals/"catalog.json.sha256").write_text(backup.file_hash(catalog)+"\n")
        (originals/"unverified.pdf").write_bytes(b"unverified cache bytes")
        (cloud/"field-writer-enrollment.json").write_text('{"private":"do not export"}')
        (cloud/"daily-evidence/scan.lock").touch()
        (slack/"credentials.json").write_text("do not export")
        return daily

    def test_daily_coverage_uses_allowlisted_private_sources_and_stable_digests(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);cloud=root/"cloud-jobs";daily=self.source_fixture(cloud)
            captured=backup.evidence_manifest(cloud)
            self.assertEqual(len(captured),10)
            self.assertNotIn("original-evidence/unverified.pdf",captured)
            self.assertFalse(any("enrollment" in k or "credentials" in k or "lock" in k for k in captured))
            with patch.object(backup,"saved_inputs_stamp",return_value=[]):
                start,_=backup.evidence_stamp({"runtime":root})
                (daily/"health.json").write_text('{"status":"Complete"}')
                changed,_=backup.evidence_stamp({"runtime":root})
                self.assertNotEqual(start,changed)
            (daily/"2026-12-02.101.acquisitions.json.gz").write_bytes(b"wrong")
            with self.assertRaises(ValueError):backup.evidence_manifest(cloud)

    def test_no_readthrough_symlink_or_dangling_source_pointer(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);cloud=root/"cloud-jobs";daily=self.source_fixture(cloud)
            (daily/"health.json").symlink_to(cloud/"field-writer-enrollment.json")
            with self.assertRaises(ValueError):backup.evidence_manifest(cloud)
            (daily/"health.json").unlink()
            (cloud/"underwriting-slack/index.json").write_text(json.dumps({"threads":{"1780958925.919059":{"artifact":"../elsewhere","sha256":"invalid"}}}))
            with self.assertRaises(ValueError):backup.evidence_manifest(cloud)

    def test_catalog_sidecar_and_historical_exclusion_schema_are_verified(self):
        with tempfile.TemporaryDirectory() as td:
            cloud=Path(td)/"cloud-jobs";self.source_fixture(cloud)
            catalog=cloud/"original-evidence/catalog.json"
            sidecar=cloud/"original-evidence/catalog.json.sha256"
            original=catalog.read_bytes()
            catalog.write_bytes(b"{}")
            with self.assertRaises(ValueError):backup.evidence_manifest(cloud)
            catalog.write_bytes(original)
            sidecar.unlink()
            with self.assertRaises(ValueError):backup.evidence_manifest(cloud)
            sidecar.write_text(backup.file_hash(catalog))
            (cloud/"historical-field-receipts.json").write_text(json.dumps([["seller details","password"]]))
            with self.assertRaises(ValueError):backup.evidence_manifest(cloud)

    def test_actual_age_roundtrip_recovers_source_files_without_credentials(self):
        age=shutil.which("age") or str(Path.home()/".local/bin/age")
        keygen=shutil.which("age-keygen") or str(Path.home()/".local/bin/age-keygen")
        if not Path(age).is_file() or not Path(keygen).is_file():
            self.skipTest("Real age binary unavailable")
        from backup import unpack
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);cloud=root/"runtime/cloud-jobs";self.source_fixture(cloud)
            expected=backup.evidence_manifest(cloud)
            def base(cfg,stage):
                f=stage/"foundation";f.mkdir()
                with sqlite3.connect(f/"FHB.sqlite") as db:db.execute("create table demo(id)")
                (stage/"manifest.json").write_text(json.dumps({"schema":1,"leo_at":"2026-12-02T20:00:00Z","files":{"foundation/FHB.sqlite":backup.file_hash(f/"FHB.sqlite")}}))
            identity=root/"test.key"
            subprocess.run([keygen,"-o",str(identity)],capture_output=True,check=True)
            public=subprocess.check_output([keygen,"-y",str(identity)],text=True).strip()
            (root/"recovery-recipient.txt").write_text(public)
            target=root/"packed.age"
            with patch.object(backup,"ROOT",root), patch.object(backup,"assemble",side_effect=base):
                with contextlib.redirect_stdout(io.StringIO()):
                    backup.seal_host(target,{"runtime":root/"runtime"},expected)
            self.assertTrue(target.read_bytes().startswith(b"age-encryption.org/"))
            plain=root/"plain.tgz"
            subprocess.run([age,"-d","-i",str(identity),"-o",str(plain),str(target)],capture_output=True,check=True)
            checked=root/"verified"
            with contextlib.redirect_stdout(io.StringIO()):unpack(plain,checked)
            restored=root/"replacement-state"
            self.assertEqual(backup.recover_evidence(checked,restored),len(expected))
            self.assertEqual(backup.evidence_manifest(restored),expected)
            self.assertFalse((restored/"field-writer-enrollment.json").exists())
            self.assertEqual((restored/"original-evidence").stat().st_mode & 0o777,0o700)
            self.assertEqual((restored/"original-evidence/catalog.json").stat().st_mode & 0o777,0o600)
            with self.assertRaises(ValueError):backup.recover_evidence(checked,restored)

    def test_skipped_recovery_job_is_not_a_verified_restore(self):
        run = {"id": 123, "path": ".github/workflows/recovery.yml", "event": "workflow_dispatch",
               "head_branch": "main", "status": "completed", "conclusion": "success"}
        skipped = {"jobs": [{"name": "recover", "conclusion": "skipped", "steps": []}]}
        with patch.object(backup, "gh", side_effect=[json.dumps(run), json.dumps(skipped)]):
            self.assertFalse(backup.restored("123"))


if __name__ == "__main__":
    unittest.main()
