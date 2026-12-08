import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"deployment/oracle"))
from ppc_alert import SELF,deliver,signals,Slack
from daily_evidence import atomic

class Sender:
    def __init__(self):
        self.queue=[];self.calls=[];self.lose=False;self.reject_auth=False
    def call(self,method,params):
        self.calls.append((method,params))
        if method=="auth.test":
            if self.reject_auth:raise ValueError("scope")
            return {}
        self.queue.append({"id":"Q123456","channel_id":params["channel"],"text":params["text"],"post_at":params["post_at"]})
        if self.lose:raise TimeoutError()
        return {"channel":SELF,"scheduled_message_id":"Q123456"}
    def scheduled(self):return list(self.queue)

class OwnerAlerts(unittest.TestCase):
    def test_only_genuine_conditions_fixed_destination_and_dedupe(self):
        with tempfile.TemporaryDirectory() as td:
            f=Path(td); slack=Sender()
            k="example";lead="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
            atomic(f/"health.json",{"state":"completed"})
            rec={"reason":"unresolved","leo_id":lead,"refs":[["seller_text","example"]]}
            def change(values,holds=None):
                atomic(f/"unresolved.json",{"open":values,"source_holds":holds or {},"signal_cases":{x:"hash" for x in values}})
            change({k:{**rec,"previous_review":True}})
            self.assertEqual(deliver(f,slack,1),{"status":"quiet"})
            change({k:rec},{k:{"technical":"ambiguous identity"}})
            self.assertEqual(signals(f),{})
            change({k:{**rec,"refs":[]}})
            self.assertEqual(signals(f),{})
            change({k:rec})
            self.assertEqual(deliver(f,slack,1,True)["new_conditions"],1)
            self.assertEqual(slack.calls,[])
            self.assertEqual(deliver(f,slack,1)["status"],"private Slack schedule verified")
            self.assertEqual(slack.queue[0]["channel_id"],SELF)
            self.assertIn(lead,slack.queue[0]["text"])
            self.assertEqual(deliver(f,slack,5),{"status":"quiet"})
            self.assertEqual(len(slack.queue),1)
    def test_unknown_ack_reconciles_from_slack_without_second_post(self):
        with tempfile.TemporaryDirectory() as td:
            f=Path(td); slack=Sender();slack.lose=True
            atomic(f/"health.json",{"state":"failed","reason":"read unavailable","first_seen":"event1"})
            with self.assertRaises(TimeoutError):deliver(f,slack,100)
            self.assertEqual(deliver(f,slack,110)["status"],"private Slack schedule verified")
            self.assertEqual(len(slack.queue),1)
            self.assertEqual(deliver(f,slack,200),{"status":"quiet"})
    def test_missing_enrollment_and_wrong_destination_fail_closed(self):
        with tempfile.TemporaryDirectory() as td:
            f=Path(td);slack=Sender();slack.reject_auth=True
            atomic(f/"health.json",{"state":"failed"})
            with self.assertRaises(ValueError):deliver(f,slack,100)
            self.assertEqual(slack.queue,[])
            key=f/"key";key.write_text("xoxp-test-toy-only")
            api=Slack(key)
            with self.assertRaises(ValueError):api.call("chat.scheduleMessage",{"channel":"D-other"})
            with self.assertRaises(ValueError):api.call("chat.postMessage",{"channel":SELF})

if __name__=="__main__":unittest.main()
