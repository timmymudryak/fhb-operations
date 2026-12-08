import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"deployment/oracle"))
from ppc_alert import SELF,TIM,PERMALINK,Rejected,deliver,signals,Slack
from daily_evidence import atomic

TS="1790000000.123456"
LEAD="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
REASON="A rep requested Tim's decision on pursuing or grading this lead"

class Sender:
    def __init__(self):
        self.calls=[];self.fail=None
    def call(self,method,params):
        self.calls.append((method,params))
        if self.fail==method:raise TimeoutError()
        if self.fail=="reject" and method=="chat.postMessage":raise Rejected("rate_limited")
        if method=="auth.test":return {}
        if method=="chat.getPermalink":return {"channel":SELF,"permalink":PERMALINK+TS.replace(".","")}
        return {"channel":SELF,"ts":TS,"message":{"user":TIM,"ts":TS,"text":params["text"]}}
    def posts(self):return [p for method,p in self.calls if method=="chat.postMessage"]

class OwnerAlerts(unittest.TestCase):
    def test_only_genuine_conditions_fixed_destination_and_dedupe(self):
        with tempfile.TemporaryDirectory() as td:
            f=Path(td); slack=Sender();k="example"
            atomic(f/"health.json",{"state":"completed"})
            rec={"reason":REASON,"stage":"Opportunity","leo_id":LEAD,"refs":[["note","source"]]}
            def change(values,holds=None):
                atomic(f/"unresolved.json",{"open":values,"source_holds":holds or {},"signal_cases":{x:"hash" for x in values}})
            change({k:{**rec,"previous_review":True}})
            self.assertEqual(deliver(f,slack,1),{"status":"quiet"})
            change({k:rec},{k:{"technical":"ambiguous identity"}})
            self.assertEqual(signals(f),{})
            change({k:{**rec,"reason":"latest human or seller evidence needs interpretation"}})
            self.assertEqual(signals(f),{})
            change({k:rec})
            self.assertEqual(deliver(f,slack,1,True)["new_conditions"],1);self.assertEqual(slack.calls,[])
            source=lambda lid:{"notes":[{"id":"source","createdAt":"2026-12-07T21:00:00Z","body":"Tim, can you decide whether to pursue?"}]}
            self.assertEqual(deliver(f,slack,1,sources=source)["status"],"private Slack message verified")
            post=slack.posts()[0];self.assertEqual(post["channel"],SELF)
            self.assertIn(LEAD,post["text"]);self.assertIn("whether to pursue?",post["text"])
            self.assertEqual(deliver(f,slack,5),{"status":"quiet"});self.assertEqual(len(slack.posts()),1)
            ledger=json.loads((f/"slack-alerts.json").read_text())
            self.assertEqual(next(iter(ledger["confirmed"].values()))["slack_ts"],TS)
    def test_failed_readback_retries_without_second_post(self):
        with tempfile.TemporaryDirectory() as td:
            f=Path(td); slack=Sender();slack.fail="chat.getPermalink"
            atomic(f/"health.json",{"state":"failed","reason":"read unavailable","first_seen":"event1"})
            with self.assertRaises(TimeoutError):deliver(f,slack,100,sources=lambda lid:{})
            slack.fail=None
            self.assertEqual(deliver(f,slack,110)["status"],"private Slack message verified");self.assertEqual(len(slack.posts()),1)
    def test_lost_post_ack_does_not_duplicate_and_explicit_rejection_can_retry(self):
        for failure in ("chat.postMessage","reject"):
            with tempfile.TemporaryDirectory() as td:
                f=Path(td);slack=Sender();slack.fail=failure
                atomic(f/"health.json",{"state":"failed"})
                with self.assertRaises((TimeoutError,Rejected)):deliver(f,slack,100,sources=lambda lid:{})
                slack.fail=None;next_pass=deliver(f,slack,110)
                self.assertEqual(next_pass["status"],"private Slack message verified" if failure=="reject" else "delivery unconfirmed")
                self.assertEqual(len(slack.posts()),2 if failure=="reject" else 1)
    def test_wrong_destination_is_always_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            k=Path(td)/"key";k.write_text("xoxp-test-toy-only");api=Slack(k)
            with self.assertRaises(ValueError):api.call("chat.postMessage",{"channel":"D-other"})
            with self.assertRaises(ValueError):api.call("chat.update",{"channel":SELF})
if __name__=="__main__":unittest.main()
