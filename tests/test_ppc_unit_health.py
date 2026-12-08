"""No live Slack/CRM access. Simulate only in the test folder and an intercepted Slack receiver."""
from datetime import datetime,timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"deployment/oracle"))
import ppc_unit_health as health
import ppc_alert as alerts
from daily_evidence import atomic
from test_ppc_owner_alert import Sender


def unix(stamp):
    return int(datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc).timestamp())


def wall(ts):
    return datetime.fromtimestamp(ts,timezone.utc).strftime("%a %Y-%m-%d %H:%M:%S UTC") if ts else ""


def iso(ts):
    return datetime.fromtimestamp(ts,timezone.utc).isoformat()


DUE=unix("2026-12-08 05:00:00")


def facts(start,end=None,result="success",active="inactive",trigger=None,timer="active"):
    if end is None:end=start+30 if start else 0
    return {health.SERVICE:{"Id":health.SERVICE,"LoadState":"loaded","ActiveState":active,"Result":result,
            "ExecMainStartTimestamp":wall(start),"ExecMainExitTimestamp":wall(end),"ExecMainStatus":"0" if result=="success" else "1",
            "ExecMainCode":"1" if end else "0","StateChangeTimestamp":wall(end or start)},
            health.TIMER:{"Id":health.TIMER,"LoadState":"loaded","ActiveState":timer,
                          "LastTriggerUSec":wall(start if trigger is None else trigger)}}


class UnitAlerts(unittest.TestCase):
    def test_missing_trigger_including_new_timer_and_spring_and_autumn(self):
        yesterday=DUE-86400
        for previous in (yesterday,0):
            before=health.unit_condition(facts(previous),{"state":"completed","last_seen":iso(yesterday)},DUE+601)
            self.assertEqual(before["state"],"failed")
            self.assertIn("did not run",before["reason"])
        self.assertEqual(health.due_by(unix("2027-03-15 04:11:00")),unix("2027-03-15 04:00:00"))
        self.assertEqual(health.due_by(unix("2027-11-08 05:11:00")),unix("2027-11-08 05:00:00"))
        self.assertEqual(health.due_by(DUE+599),yesterday)

    def test_reboot_preserves_real_completion_when_unit_facts_are_empty(self):
        given={"state":"completed","last_seen":iso(DUE)}
        self.assertEqual(health.unit_condition(facts(0,0),given,DUE+3600)["state"],"completed")
        self.assertEqual(health.unit_condition(facts(0,0),given,DUE+86400+700)["state"],"failed")

    def test_corrupt_application_status_cannot_hide_a_system_failure(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);fake=Sender()
            (p/"health.json").write_text("{bad json")
            alerts.deliver(p,fake,DUE+90,units=facts(DUE,DUE+50,"signal","failed"))
            self.assertEqual(len(fake.posts()),1)
            self.assertFalse(health.health_stamp({"last_seen":"unknown"}))

    def test_queued_vs_failed_and_normal_live_run(self):
        yesterday=DUE-86400
        prior={"state":"completed","last_seen":iso(yesterday)}
        self.assertIn("did not start",health.unit_condition(facts(yesterday,trigger=DUE),prior,DUE+900)["reason"])
        self.assertEqual(health.unit_condition(facts(DUE,0,active="activating"),prior,DUE+60)["state"],"running")
        self.assertIn("time limit",health.unit_condition(facts(DUE,0,active="activating"),prior,DUE+15100)["reason"])
        for result,match in [("timeout","timed out"),("signal","signal"),("oom-kill","memory"),("exit-code","exited")]:
            record=health.unit_condition(facts(DUE,DUE+3,result,"failed"),prior,DUE+10)
            self.assertIn(match,record["reason"])
        record=health.unit_condition(facts(DUE,DUE+3,"exit-code","failed"),{"state":"failed","last_seen":iso(DUE)},DUE+10)
        self.assertEqual(record["state"],"application_failure")

    def test_full_offline_delivery_hard_kill_missed_day_then_success_then_new_failure(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);fake=Sender()
            atomic(p/"health.json",{"state":"completed","last_seen":iso(DUE-86400)})
            def run(utc,info,preview=False):
                with patch.object(alerts,"reader_for_host",side_effect=AssertionError("Health must not require CRM")):
                    return alerts.deliver(p,fake,utc,preview,units=info)
            crash=facts(DUE,DUE+20,"signal","failed")
            self.assertEqual(run(DUE+30,crash,True)["new_conditions"],1)
            self.assertFalse((p/"slack-alerts.json").exists());self.assertEqual(fake.posts(),[])
            run(DUE+30,crash)
            self.assertEqual(run(DUE+60,crash)["status"],"quiet")
            run(DUE+86400+900,facts(DUE,DUE+20,"timeout","failed"))
            self.assertEqual(len(fake.posts()),1)
            self.assertEqual(fake.posts()[0]["channel"],alerts.SELF)
            self.assertIn("system signal",fake.posts()[0]["text"])
            later=DUE+86400+1000
            atomic(p/"health.json",{"state":"completed","last_seen":iso(later)})
            self.assertEqual(run(later+30,facts(later))["status"],"quiet")
            self.assertNotIn("nightly_outage",json.loads((p/"slack-alerts.json").read_text()))
            self.assertEqual(len(fake.posts()),1)
            run(later+86400,facts(later,timer="inactive"))
            self.assertEqual(len(fake.posts()),2)
            self.assertIn("did not run",fake.posts()[1]["text"])

    def test_app_and_system_failure_are_one_outage_and_pending_stale_is_quiet(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);fake=Sender();crash=facts(DUE,DUE+10,"exit-code","failed")
            app={"state":"failed","reason":"source unavailable","first_seen":iso(DUE),"last_seen":iso(DUE)}
            atomic(p/"health.json",app)
            alerts.deliver(p,fake,DUE+15,units=crash)
            self.assertIn("source unavailable",fake.posts()[0]["text"])
            atomic(p/"health.json",{"state":"running","started":iso(DUE+120)})
            alerts.deliver(p,fake,DUE+200,units=facts(DUE+120,DUE+160,"signal","failed"))
            self.assertEqual(len(fake.posts()),1)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);fake=Sender();fake.fail="reject"
            atomic(p/"health.json",app)
            with self.assertRaises(alerts.Rejected):alerts.deliver(p,fake,DUE+15,units=crash)
            fake.fail=None
            atomic(p/"health.json",{"state":"completed","last_seen":iso(DUE+200)})
            out=alerts.deliver(p,fake,DUE+300,units=facts(DUE+200))
            self.assertEqual(out["status"],"stale unposted condition removed");self.assertEqual(len(fake.posts()),1)
