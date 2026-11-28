import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "outputs/FHB Operations Studio/engine"))
from deal_evidence import read_decisions
from signed_desk import triage


class SignedCheckpoints(unittest.TestCase):
    def test_only_matching_review_can_set_a_checkpoint_and_due_override_survives_equal_evidence(self):
        checked = "2026-11-28T18:00:00+00:00"
        due = "2026-11-28T14:00:00-08:00"
        row = {"lead_id": "sample", "reviewed_at": checked, "schema": 1, "fingerprint": "current",
               "route": "Cris intervention", "feeds": {"deal": {"sha256": "v1"}}}
        mark = {"lead_id": "sample", "reviewed_at": checked, "fingerprint": "current", "review_after": due,
                "priority": "immediate", "set_at": checked}
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "history.json"
            source.write_text(json.dumps({"decisions": [row], "checkpoints": [
                mark, {**mark, "set_at": "2026-11-29T00:00:00Z", "fingerprint": "older", "review_after": None},
                {**mark, "set_at": "2026-11-30T00:00:00Z", "reviewed_at": "2026-11-25T00:00:00Z", "review_after": None}]}))
            decisions = read_decisions(source.parent)
        proof = {"complete": True, "schema": 1, "fingerprint": "current", "feeds": row["feeds"]}
        census = {"deals": [{"id": "sample", "address": "Example", "parked": False}],
                  "tasks": [{"lead_id": "sample", "title": "Follow up with seller/agent"}],
                  "deal_evidence": {"sample": proof}, "captured_at": "2026-11-28T21:59:59Z"}
        self.assertTrue(triage(census, decisions)[0]["verified"])
        census["captured_at"] = "2026-11-28T22:00:00Z"
        at_deadline = triage(census, decisions)[0]
        self.assertTrue(at_deadline["evidence_matches"])
        self.assertTrue(at_deadline["checkpoint_due"])
        self.assertFalse(at_deadline["verified"])
        self.assertEqual(at_deadline["route"], "Cris intervention")
        proof["fingerprint"] = "changed"
        changed = triage(census, decisions)[0]
        self.assertFalse(changed["checkpoint_due"])
        self.assertFalse(changed["verified"])
        self.assertEqual(changed["route"], "Evidence review")

        census["tasks"]=[{"lead_id":"sample","title":"Obtain dated clearance from the responsible professional"}]
        row_after_task_change=triage(census,decisions)[0]
        self.assertFalse(row_after_task_change["generic"])
        self.assertFalse(row_after_task_change["verified"])
        moved={**census["deals"][0],"outside_signed_desk":True}
        census.update(deals=[],previously_reviewed_outside=[moved])
        outside=triage(census,decisions)[0]
        self.assertTrue(outside["outside_signed_desk"])
        self.assertFalse(outside["generic"])
        decisions["sample"]["monitoring"]="released"
        self.assertEqual(triage(census,decisions),[])
