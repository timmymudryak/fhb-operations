from datetime import datetime,timedelta,timezone
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"deployment/oracle"))
import daily_evidence as daily

class DailyEvidence(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.system=self.base/"system"
        self.cloud=self.system/"runtime-state/cloud-jobs"
        self.folder=self.cloud/"daily-evidence"
        self.t=datetime(2026,12,2,22,40,tzinfo=timezone.utc)
        self.counts={k:0 for k in daily.SOURCES}
        self.prior={}
        self.results={}
    def clock(self):
        return self.t
    def scan(self,name,fetch,now,previous):
        self.counts[name]+=1
        self.prior[name]=previous
        # Prove the existing five-minute writer has exclusive access throughout
        # all source reads. No daily lock is held while a scanner takes time.
        with (self.cloud/"operations-dm.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if name in self.results:
            value=self.results[name]
            if isinstance(value,Exception):
                raise value
            return value
        return {"candidates":[{"private":"seller detail"}],"holds":[],"coverage":{"complete":True},"cursor":name+"1"}
    def run_scan(self,id="101",mode="trigger"):
        return daily.run(self.cloud,mode,id,None,scan=self.scan,clock=self.clock)
    def state(self):
        return json.loads((self.folder/"state.json").read_text())
    def enroll(self):
        f=self.cloud/"field-writer-enrollment.json"
        f.write_text("{}")
        f.chmod(0o600)
        return f
    def write(self,result,worker,id="101"):
        return daily.run_writer(self.cloud,result,None,id,clock=self.clock,worker=worker)
    def scheduler(self,mode="trigger",status="success",timer="Check for missed daily run"):
        spec=daily.native_workflow()
        path=self.base/"scheduler/.n8n/database.sqlite"
        path.parent.mkdir(parents=True,exist_ok=True)
        with sqlite3.connect(path) as db:
            db.executescript("""
                create table workflow_entity(id,active,activeVersionId,settings);
                create table workflow_history(workflowId,versionId,nodes,connections);
                create table execution_entity(id,workflowId,status,mode,startedAt,stoppedAt,workflowVersionId);
                create table execution_data(executionId,data);
                """)
            db.execute("insert into workflow_entity values(?,?,?,?)",(daily.WORKFLOW,1,"v1",json.dumps(spec["settings"])))
            db.execute("insert into workflow_history values(?,?,?,?)",(daily.WORKFLOW,"v1",json.dumps(spec["nodes"]),json.dumps(spec["connections"])))
            db.execute("insert into execution_entity values(?,?,?,?,?,?,?)",("101",daily.WORKFLOW,status,mode,self.t.isoformat(),self.t.isoformat(),"v1"))
            db.execute("insert into execution_data values(?,?)",("101",json.dumps([{"resultData":"1"},{"runData":"2"},{timer:"3","Read field evidence once per day":"4"},[],[]])))
        return path
    def test_initial_catchup_deduplicates_then_runs_next_due_date(self):
        first=self.run_scan()
        self.assertEqual(first["status"],"Completed")
        self.assertNotIn("seller detail",json.dumps(first))
        state=self.state()
        for name,entry in state["sources"].items():
            self.assertEqual(entry["candidates"],1)
            self.assertEqual(daily.prior_report(self.folder,name,entry)["cursor"],name+"1")
            self.assertEqual(stat.S_IMODE((self.folder/entry["artifact"]).stat().st_mode),0o600)
        self.assertEqual(self.run_scan("102")["status"],"Already checked today")
        self.t=datetime(2026,12,3,13,37,tzinfo=timezone.utc)
        self.assertEqual(self.run_scan("103")["status"],"Scheduled")
        self.t+=timedelta(minutes=1)
        self.assertEqual(self.run_scan("104")["status"],"Completed")
        self.assertEqual(self.counts,{"acquisitions":2,"transactions":2})
        self.assertEqual(self.prior["acquisitions"]["cursor"],"acquisitions1")
    def test_changed_rules_rerun_once_today_reusing_cursor_and_preserving_old_receipts(self):
        with patch.object(daily,"scan_generation",return_value="release-1"):
            self.run_scan()
            old=(self.folder/"2026-12-02.101.receipt.json").read_bytes()
        with patch.object(daily,"scan_generation",return_value="release-2"):
            with self.assertRaises(ValueError):
                daily.retained_scan(self.folder)
            self.assertEqual(self.run_scan("102")["status"],"Completed")
            self.assertEqual(self.prior["acquisitions"]["cursor"],"acquisitions1")
            self.assertEqual(self.prior["transactions"]["cursor"],"transactions1")
            self.assertEqual(self.run_scan("103")["status"],"Already checked today")
            self.assertEqual(self.state()["last_complete"]["generation"],"release-2")
            self.assertEqual(self.counts,{"acquisitions":2,"transactions":2})
            self.assertEqual((self.folder/"2026-12-02.101.receipt.json").read_bytes(),old)
            self.assertTrue((self.folder/"2026-12-02.102.receipt.json").exists())

    def test_legacy_or_changed_source_generation_cannot_skip_new_rules(self):
        self.run_scan()
        state=self.state()
        state["last_complete"].pop("generation")
        for x in state["sources"].values():
            x.pop("generation")
        (self.folder/"state.json").write_text(json.dumps(state))
        self.assertEqual(self.run_scan("102")["status"],"Completed")
        self.assertEqual(self.counts,{"acquisitions":2,"transactions":2})

    def test_new_rule_generation_does_not_inherit_previous_version_retry_delay(self):
        with patch.object(daily,"scan_generation",return_value="old"):
            self.results["transactions"]=TimeoutError()
            self.assertEqual(self.run_scan()["status"],"Incomplete")
        with patch.object(daily,"scan_generation",return_value="new"):
            self.results={}
            self.assertEqual(self.run_scan("102")["status"],"Completed")
            self.assertEqual(self.counts,{"acquisitions":2,"transactions":2})

    def test_partial_or_failed_scanner_keeps_other_cursor_and_gates_retries(self):
        self.results["acquisitions"]={"candidates":[],"holds":[{"id":"private"}],"coverage":{"complete":False},"cursor":"do-not-advance"}
        self.assertEqual(self.run_scan()["status"],"Incomplete")
        self.assertNotIn("acquisitions",self.state()["sources"])
        self.assertNotIn("last_complete",self.state())
        self.assertTrue((self.folder/"2026-12-02.101.acquisitions.json.gz").exists())
        self.assertEqual(self.run_scan("102")["status"],"Retry scheduled")
        self.t+=timedelta(minutes=16)
        self.results["acquisitions"]=ValueError("seller phone")
        fail=self.run_scan("103")
        self.assertEqual(fail["sources"]["acquisitions"],{"status":"Failed","error":"ValueError"})
        self.assertNotIn("seller phone",json.dumps(fail))
        self.t+=timedelta(minutes=16)
        self.results.pop("acquisitions")
        self.assertEqual(self.run_scan("104")["status"],"Completed")
        self.assertEqual(self.prior["acquisitions"],{})
        self.assertEqual(self.counts,{"acquisitions":3,"transactions":1})
    def test_manual_or_overlapping_run_does_no_work(self):
        self.assertEqual(self.run_scan(mode="manual")["status"],"Awaiting scheduled trigger")
        self.assertFalse(self.cloud.exists())
        self.folder.mkdir(parents=True)
        with (self.folder/"scan.lock").open("a") as l:
            fcntl.flock(l,fcntl.LOCK_EX)
            self.assertEqual(self.run_scan()["status"],"Already running")
        self.assertEqual(sum(self.counts.values()),0)
    def test_slack_refresh_is_optional_and_nonblocking(self):
        from types import SimpleNamespace
        self.cloud.mkdir(parents=True)
        data=self.cloud/"underwriting-slack";data.mkdir();(data/"index.json").write_text("{}")
        seen=[]
        def sync():
            seen.append(True)
            return {"status":"Historical archive only","threads":2,"captured_at":self.t.isoformat(),"raw":"seller"}
        with patch.dict(sys.modules,underwriting_slack=SimpleNamespace(sync=sync)):
            first=self.run_scan()
            self.run_scan("102")
        self.assertEqual(first["slack"],{"status":"Historical archive only","threads":2,"captured_at":self.t.isoformat()})
        self.assertEqual(seen,[True])
        self.t+=timedelta(days=1)
        def fail():
            raise TimeoutError("private API details")
        with patch.dict(sys.modules,underwriting_slack=SimpleNamespace(sync=fail)):
            another=self.run_scan("103")
        self.assertEqual(another["status"],"Incomplete")
        self.assertEqual(another["slack"],{"status":"Slack read incomplete","error":"TimeoutError"})
        self.assertEqual(self.prior["transactions"]["cursor"],"transactions1")

    def test_uncertain_slack_retries_without_rerunning_unchanged_leo_inputs(self):
        from types import SimpleNamespace
        self.cloud.mkdir(parents=True)
        directory=self.cloud/"underwriting-slack";directory.mkdir()
        (directory/"index.json").write_text('{"threads":{}}')
        with patch.dict(sys.modules,underwriting_slack=SimpleNamespace(sync=lambda:(_ for _ in ()).throw(TimeoutError()))):
            first=self.run_scan()
        self.assertEqual(first["status"],"Incomplete")
        self.assertNotIn("last_complete",self.state())
        self.assertIsNone(self.write(first,lambda *a:self.fail("No writer after Slack failure")))
        self.t+=timedelta(minutes=16)
        with patch.dict(sys.modules,underwriting_slack=SimpleNamespace(sync=lambda:{"status":"Current matched threads","threads":0})):
            again=self.run_scan("102")
        self.assertEqual(again["status"],"Completed")
        self.assertEqual(self.counts,{"acquisitions":1,"transactions":1})
        self.assertEqual(again["sources"]["acquisitions"]["status"],"Previously verified today")

    def test_changed_slack_content_refreshes_only_its_consuming_source(self):
        from types import SimpleNamespace
        self.cloud.mkdir(parents=True)
        directory=self.cloud/"underwriting-slack";directory.mkdir()
        index=directory/"index.json";index.write_text('{"threads":{}}')
        with patch.dict(sys.modules,underwriting_slack=SimpleNamespace(sync=lambda:(_ for _ in ()).throw(TimeoutError()))):
            self.run_scan()
        self.t+=timedelta(minutes=16)
        index.write_text('{"threads":{"123":{"sha256":"new content"}}}')
        with patch.dict(sys.modules,underwriting_slack=SimpleNamespace(sync=lambda:{"status":"Current matched threads","threads":1})):
            again=self.run_scan("102")
        self.assertEqual(again["status"],"Completed")
        self.assertEqual(self.counts,{"acquisitions":2,"transactions":1})

    def test_reader_denies_mutations_before_loading_any_key(self):
        with patch.object(daily,"direct_reader",side_effect=AssertionError):
            with self.assertRaises(ValueError):
                daily.reader_for_host()("leo_lead_update",{})
    def test_writer_defaults_off_and_never_uses_incomplete_scan(self):
        result=self.run_scan()
        def denied(*args):
            self.fail("Writer should not be invoked")
        self.assertIsNone(self.write(result,denied))
        self.enroll()
        self.assertIsNone(self.write({"status":"Incomplete"},denied))
        self.t+=timedelta(days=1)
        r=self.write(result,denied)
        self.assertEqual(r["status"],"Failed")
    def test_optional_writer_failure_retains_scan_and_retry_uses_current_digest(self):
        first=self.run_scan()
        self.enroll()
        def fail(*args):
            raise RuntimeError("a private seller name")
        fail_receipt=self.write(first,fail)
        self.assertEqual(fail_receipt["status"],"Failed")
        self.assertNotIn("a private seller name",json.dumps(fail_receipt))
        self.assertEqual(self.state()["last_complete"]["execution"],"101")
        later=self.run_scan("102")
        r=self.write(later,lambda *args:{"status":"Completed","verified":1,"held":2,"pending":0,"no-op":8,"raw":"PRIVATE"},"102")
        self.assertEqual((r["scan_execution"],r["execution"],r["noop"]),("101","102",8))
        self.assertNotIn("PRIVATE",json.dumps(r))
        entry=self.state()["sources"]["acquisitions"]
        (self.folder/entry["artifact"]).write_bytes(b"corrupt")
        self.assertEqual(self.write(later,lambda *args:self.fail("Writer must not use tampered files"),"103")["status"],"Failed")
    def test_no_writer_when_enrollment_is_visible_or_symlink(self):
        result=self.run_scan()
        f=self.enroll();f.chmod(0o644)
        self.assertEqual(self.write(result,lambda *args:self.fail())["error"],"PermissionError")
        f.unlink();target=self.cloud/"private";target.write_text("{}");target.chmod(0o600);f.symlink_to(target)
        self.assertEqual(self.write(result,lambda *args:self.fail())["error"],"PermissionError")
    def test_verified_schedule_requires_real_timer_published_version_and_readback(self):
        self.run_scan();path=self.scheduler()
        r=daily.verify(self.system,clock=self.clock)
        self.assertEqual((r["scan_execution"],r["mode"],r["trigger_node"]),("101","trigger","Check for missed daily run"))
        with sqlite3.connect(path) as db:db.execute("update execution_entity set mode='manual'")
        with self.assertRaises(ValueError):daily.verify(self.system,clock=self.clock)
        with sqlite3.connect(path) as db:db.execute("update execution_entity set mode='trigger',workflowVersionId='old'")
        with self.assertRaises(ValueError):daily.verify(self.system,clock=self.clock)
        with sqlite3.connect(path) as db:
            db.execute("update execution_entity set workflowVersionId='v1'")
            db.execute("update workflow_history set nodes='[]'")
        with self.assertRaises(ValueError):daily.verify(self.system,clock=self.clock)
    def test_verify_reports_original_failed_writer_and_its_actual_successful_retry(self):
        initial=self.run_scan();self.enroll()
        self.write(initial,lambda *args:{"status":"Failed","pending":1,"verified":0,"noop":0,"held":0})
        path=self.scheduler(status="error")
        with self.assertRaises(ValueError):daily.verify(self.system,clock=self.clock)
        self.t+=timedelta(minutes=10)
        self.write(self.run_scan("102"),lambda *args:{"status":"Completed","pending":0,"verified":1,"noop":0,"held":0},"102")
        with sqlite3.connect(path) as db:
            db.execute("insert into execution_entity values(?,?,?,?,?,?,?)",("102",daily.WORKFLOW,"success","trigger",self.t.isoformat(),self.t.isoformat(),"v1"))
            db.execute("insert into execution_data select '102',data from execution_data where executionId='101'")
        out=daily.verify(self.system,clock=self.clock)
        self.assertEqual((out["scan_n8n_status"],out["successful_execution"]),("error","102"))
if __name__=="__main__":
    unittest.main()
