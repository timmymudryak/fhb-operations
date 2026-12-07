import fcntl
import gzip
import json
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"deployment/oracle"))
import nightly_portfolio as nightly
import portfolio_schedule as schedule
import rehearse_backup as backup


class TestNightlyPortfolio(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cloud=Path(temp.name)
        self.now=datetime(2026,12,8,4,30,tzinfo=timezone.utc)
        self.source={"coverage":{"complete":True,"leads":1,"matched_leads":1},
                     "lead_ids":["lead"],"threads":[{"lead_id":"lead"}],"holds":[]}
        seed = self.cloud/"portfolio-write-history.json"
        seed.write_text("[]")
        expected = patch.object(nightly, "BASELINE_SHA256", nightly.sha_file(seed))
        expected.start()
        self.addCleanup(expected.stop)

    def run_job(self, id="42", now=None, status="Completed"):
        self.calls=0
        def collect(read,slack,cache,*,now,business_date):
            self.calls+=1
            self.assertEqual(business_date,nightly.business_date(now))
            return self.source
        def review(*args):
            return {**self.source,"changes":[{"status":"verified"}],"offers":[],"holds":[]},status
        return nightly.run(self.cloud,id,now or self.now,None,None,collect=collect,reconcile=review)

    def test_clock_catchup_and_duplicate(self):
        self.assertEqual(nightly.business_date(self.now.replace(minute=29)),"2026-12-06")
        receipt=self.run_job()
        self.assertEqual(receipt["business_date"],"2026-12-07")
        self.assertEqual(receipt["fields"],{"verified":1})
        self.assertEqual(self.run_job("43")["status"],"Already checked")
        self.assertEqual(self.calls,0)
        path=self.cloud/"nightly-portfolio"/receipt["artifact"]
        with gzip.open(path,"rt") as file:self.assertEqual(json.load(file)["lead_ids"],["lead"])
        self.assertIn("nightly-portfolio/"+path.name,backup.evidence_manifest(self.cloud))
        path.write_bytes(b"bad")
        with self.assertRaises(ValueError):self.run_job("44")
        with self.assertRaises(ValueError):backup.evidence_manifest(self.cloud)

    def test_write_uncertainty_retries_and_does_not_mark_complete(self):
        self.assertEqual(self.run_job(status="Needs verification")["status"],"Needs verification")
        self.assertFalse((self.cloud/"nightly-portfolio/last-complete.json").exists())
        self.assertEqual(self.run_job("43")["status"],"Completed")
        folder=self.cloud/"nightly-portfolio"
        with (folder/"run.lock").open("a") as f:
            fcntl.flock(f,fcntl.LOCK_EX)
            self.assertEqual(self.run_job("44")["status"],"Already running")

    def test_missing_baseline_fails_before_scanning(self):
        (self.cloud/"portfolio-write-history.json").unlink()
        with self.assertRaises(ValueError):self.run_job()
        self.assertEqual(self.calls,0)
        self.assertEqual(json.loads((self.cloud/"nightly-portfolio/health.json").read_text())["status"],"Incomplete")

    def test_changed_baseline_blocks_scans_and_writes(self):
        (self.cloud/"portfolio-write-history.json").write_text("[1]")
        with self.assertRaisesRegex(ValueError, "integrity check"):
            self.run_job()
        self.assertEqual(self.calls, 0)

    def test_native_offers_cannot_enter_writer(self):
        def evaluate(*args):
            return {"candidates":[{"field":"offer_amount","lead_id":"lead"}],"offers":[],"holds":[]}
        with self.assertRaisesRegex(ValueError,"Unexpected candidate"):
            nightly.assess(self.cloud,lambda *_:{},None,self.now,self.source,
                           evaluate=evaluate,recover=lambda *_:[],apply=lambda *_:self.fail("Unsafe write"))

    def test_offer_only_is_a_dated_record_and_no_write(self):
        offer={"value":123000,"field":"offer_amount","reported_at":"2026-12-03T18:00:00Z"}
        report,status=nightly.assess(self.cloud,lambda *_:{},None,self.now,self.source,
                                     evaluate=lambda *_:{"offers":[offer],"candidates":[],"holds":[]},
                                     recover=lambda *_:[],apply=lambda *_:self.fail("Unexpected write"))
        self.assertEqual(status,"Completed")
        self.assertEqual(report["offers"],[offer])
        self.assertFalse(report["changes"])

    def test_candidate_rechecks_each_thread_and_surfaces_transient_failure(self):
        candidate={"lead_id":"lead","field":"asking_price","value":180000,"sources":[{"at":self.now.isoformat()}]}
        touched=[]
        def recheck(read,slack,thread,profile):
            touched.append(thread["lead_id"])
            return thread
        def apply(cloud,read,now,c,refresh):
            self.assertEqual(refresh(read,now,c),c)
            return {"status":"retry","reason":"native editor busy"}
        report,status=nightly.assess(self.cloud,lambda *_:{},None,self.now,self.source,
            prepare=lambda _,c:c,evaluate=lambda *_:{"offers":[],"candidates":[candidate],"holds":[]},
            recover=lambda *_:[],recheck=recheck,apply=apply)
        self.assertEqual((status,touched),("Retry needed",["lead"]))
        self.assertEqual(report["original_threads"],self.source["threads"])

    def test_previous_attempts_verified_saves_survive_restart(self):
        p=self.cloud/"portfolio-writes"
        p.mkdir()
        candidate={"lead_id":"lead","field":"asking_price","value":180000,"event_at":self.now.isoformat(),"sources":[]}
        (p/"lead.asking_price.json").write_text(json.dumps({"status":"verified","at":self.now.isoformat(),"candidate":candidate}))
        self.assertEqual(nightly.saved_during_day(self.cloud,"2026-12-07"),[candidate])
        self.assertEqual(nightly.saved_during_day(self.cloud,"2026-12-06"),[])

    def test_schedule_proof_requires_published_clock_and_matching_report(self):
        now=datetime.now(timezone.utc)
        receipt=self.run_job(now=now)
        plan=schedule.PLAN
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
           create table workflow_entity(id,active,activeVersionId,versionId,settings);
           create table workflow_history(workflowId,versionId,nodes,connections);
           create table execution_entity(id,workflowId,mode,status,workflowVersionId,startedAt,stoppedAt);
           create table execution_data(executionId,data);
        """)
        db.execute("insert into workflow_entity values(?,1,'v1','v1',?)",(plan["id"],json.dumps(plan["settings"])))
        db.execute("insert into workflow_history values(?,'v1',?,?)",(plan["id"],json.dumps(plan["nodes"]),json.dumps(plan["connections"])))
        db.execute("insert into execution_entity values('42',?,'manual','success','v1',?,?)",
                   (plan["id"],receipt["started"],receipt["finished"]))
        clock=plan["nodes"][0]["name"]
        db.execute("insert into execution_data values('42',?)",(json.dumps([{"resultData":"1"},{"runData":"2"},{clock:"3"},[]]),))
        folder=self.cloud/"nightly-portfolio"
        with self.assertRaises(ValueError):schedule.proof(db,folder,now)
        db.execute("update execution_entity set mode='trigger'")
        self.assertEqual(schedule.proof(db,folder,now)["trigger"],clock)
