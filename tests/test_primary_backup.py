import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deployment/oracle"))
from primary_backup import add_primary, verify_primary


class CloudSourceTest(unittest.TestCase):
    def test_sealing_checks_the_same_source_configuration_as_the_verified_database(self):
        import primary_backup as primary
        with patch.object(primary, "load_config", return_value={"vault": Path("/example")}), \
             patch.object(primary.subprocess, "run"), \
             patch.object(primary, "select_nucleus", return_value={"tag":"tag","media_tag":"media","run":"1"}) as select, \
             patch.object(primary, "build", return_value={"index": {}}) as build, \
             patch.object(primary.rehearse_backup, "main", return_value={"tag":"backup","run":"2"}) as seal:
            primary.main()
            cfg = select.call_args.args[0]
            self.assertTrue(cfg["reports_in_primary_checkpoint"])
            self.assertIs(cfg, build.call_args.args[0])
            self.assertIs(cfg, seal.call_args.args[1])

    def test_recovery_validates_both_native_registers_and_source_bytes(self):
        sources = {}
        for lane in ("apps", "scheduler"):
            name = "n8n/" + lane + ".json"
            sources[lane + "/" + name] = json.dumps({"id": lane})
            sources[lane + "/deployment/workflows.json"] = json.dumps([
                {"id": lane, "definition": name, "published_definition": name}])
        sources["apps/vault/FHB Home.md"] = "# Desk\n"
        index = {"schema": 1, "commit": "e" * 40,
                 "files": {k: hashlib.sha256(v.encode()).hexdigest() for k, v in sources.items()},
                 "nucleus": {"tag": "nucleus-system-20261207T200000Z",
                             "media_tag": "nucleus-system-20261201T200000Z"}}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "manifest.json").write_text('{"files":{}}')
            add_primary(root, {"index": index, "sources": sources})
            self.assertEqual(verify_primary(root), index)
            (root / "primary/sources/apps/vault/FHB Home.md").write_text("# Changed\n")
            with self.assertRaisesRegex(ValueError, "contents differ"):
                verify_primary(root)
