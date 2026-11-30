import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "outputs/FHB Operations Studio/engine"))
from deal_evidence import changes_since_review,decision_timeline,read_decisions,record_index
from signed_desk import triage
from signed_desk import timestamp
from signed_schedule import due_time


class SignedCheckpoints(unittest.TestCase):
    def test_decision_history_keeps_original_owners_and_excludes_stale_rechecks(self):
        first={"lead_id":"a","address":"Demo","owner":"Team","route":"Routine execution","action":"Check title.",
               "reviewed_at":"2026-11-28T08:00:00-08:00","fingerprint":"v1","references":[]}
        second={**first,"reviewed_at":"2026-11-28T19:00:00Z","fingerprint":"v2","owner":"Cris",
                "route":"Cris intervention","additional":[{"owner":"Tim","route":"Tim decision","action":"Read terms."}]}
        mark={"lead_id":"a","reviewed_at":first["reviewed_at"],"fingerprint":"v1","set_at":"2026-11-28T18:00:00Z",
              "review_after":"2026-11-29T14:00:00Z","priority":"normal"}
        released={**second,"reviewed_at":"2026-11-29T20:00:00Z","monitoring":"released","release_reason":"Recorded close."}
        events=decision_timeline([second,first,second,released],[mark,{**mark,"set_at":"2026-11-29T19:00:00Z"}])["a"]["events"]
        self.assertEqual([e["kind"] for e in events],["First recorded handoff","Recheck scheduled","Handoff reviewed","Monitoring released"])
        self.assertEqual(events[0]["actions"][0]["owner"],"Team")
        self.assertEqual([a["owner"] for a in events[2]["actions"]],["Cris","Tim"])
        self.assertIn("Accountable person",events[2]["changes"])
        self.assertIsNone(events[0]["reviewer"])
        self.assertEqual(events[3]["reason"],"Recorded close.")

    def test_runner_uses_pacific_hours_and_catches_a_missed_slot_once(self):
        last={"captured_at":"2026-11-28T16:05:00Z"}
        now=timestamp("2026-11-28T22:06:00Z")
        self.assertEqual(due_time(now,last,{})[0],timestamp("2026-11-28T22:00:00Z"))
        last["captured_at"]=now.isoformat()
        self.assertEqual(due_time(now,last,{})[0],timestamp("2026-11-29T16:00:00Z"))
        summer=timestamp("2027-07-02T19:00:00Z")
        self.assertEqual(due_time(summer,{"captured_at":"2027-07-02T15:02:00Z"},{})[0],timestamp("2027-07-02T21:00:00Z"))

    def test_runner_prioritizes_case_deadlines_and_incomplete_reads(self):
        now=timestamp("2026-11-28T22:10:00Z")
        last={"captured_at":now.isoformat(),"needs_review":[]}
        cases={"a":{"review_after":"2026-11-29T00:00:00Z","priority":"immediate"},
               "b":{"review_after":"2026-11-28T22:11:00Z","monitoring":"released"}}
        self.assertEqual(due_time(now,last,cases),(timestamp("2026-11-29T00:00:00Z"),"Dated deal checkpoint"))
        last["needs_review"]=[{"lead_id":"a","source_complete":True}]
        self.assertEqual(due_time(now,last,cases)[0],timestamp("2026-11-28T22:40:00Z"))
        last["needs_review"][0]["source_complete"]=False
        self.assertEqual(due_time(now,last,cases)[0],timestamp("2026-11-28T22:25:00Z"))
        self.assertEqual(due_time(now,{},cases)[0],now)

    def test_sensitive_source_is_excluded_before_drafting(self):
        from case_drafting import make_packet
        facts={"deal":{"address":"Practice"},"texts":[{"id":"one","body":"My date of birth is in the earlier message."},
               {"id":"two","body":"Please wait until the owner approves."},{"id":"three","body":"Here is the login information."}]}
        packet=make_packet("case",facts,{},[],"New material","test")
        self.assertEqual([row["id"] for row in packet["sources"]],["two"])

    def test_legacy_record_index_only_recovers_an_exact_historical_match(self):
        from deal_evidence import fingerprint,reconstruct_previous_index
        old={"deal":{"stage":"Signed"},"texts":[{"id":"old","createdAt":"2026-11-24T15:00:00Z","body":"Original"}]}
        feeds={f:{"count":len(rows) if isinstance(rows,list) else 1,"sha256":fingerprint(rows)} for f,rows in old.items()}
        saved={"feeds":feeds,"fingerprint":fingerprint(feeds),"reviewed_at":"2026-11-27T15:00:00Z"}
        current={**old,"texts":[*old["texts"],{"id":"new","createdAt":"2026-11-28T15:00:00Z","body":"Newer"}]}
        self.assertEqual(reconstruct_previous_index(saved,current,"case"),record_index(old,"case"))
        current["texts"][0]={**current["texts"][0],"body":"Independent change"}
        self.assertIsNone(reconstruct_previous_index(saved,current,"case"))

    def test_record_changes_identify_source_terms_without_copying_messages_into_the_index(self):
        import copy
        data={"deal":{"address":"Sample","terms":{"contract_price":200000}},
              "texts":[{"id":"msg","body":"Existing private conversation","createdAt":"2026-01-01T10:00:00Z"}],
              "notes":[{"id":"old","body":"Prior note"}]}
        before=record_index(data,"case")
        self.assertNotIn("Existing private conversation",json.dumps(before))
        changed=copy.deepcopy(data)
        changed["deal"]["terms"]["contract_price"]=195000
        changed["texts"].append({"id":"new","body":"New activity","createdAt":"2026-01-02T15:30:00Z"})
        changed["notes"]=[]
        delta=changes_since_review({"record_index":before},{"complete":True,"record_index":record_index(changed,"case")})
        self.assertEqual([(r["type"],r["id"],r["change"]) for r in delta],
                         [("deal","case","edited"),("notes","old","no longer returned"),("texts","new","added")])
        self.assertEqual(delta[0]["fields"],["contract_price"])
        self.assertEqual(delta[2]["at"],"2026-01-02T15:30:00Z")
        self.assertIsNone(changes_since_review({},{"complete":True,"record_index":before}))
        self.assertIsNone(changes_since_review({"record_index":before},{"complete":False,"record_index":before}))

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
