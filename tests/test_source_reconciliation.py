import csv
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nucleus"))
from migrate_assets import sha
from reconcile_exports import compare_record, synchronize
from production_snapshot import ads_delivery, verify as verify_production


class SourceReconciliation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.system = Path(tmp.name)
        self.incoming = self.system / "export"
        self.incoming.mkdir()
        (self.system / "source-archive").mkdir()
        (self.system / "import-receipt.json").write_text('{"checked":"2026-01-01T00:00:00Z"}')
        self.db_path = self.system / "nucleus.sqlite"
        self.db = sqlite3.connect(self.db_path)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE imports(entity PRIMARY KEY,record_count,source_sha256);
            CREATE TABLE records(entity,id,body,PRIMARY KEY(entity,id));
            CREATE TABLE schemas(entity PRIMARY KEY,body);
            CREATE TABLE changes(sequence INTEGER PRIMARY KEY,at,actor,entity,record_id,action);
        """)
        self.documents = [{"id":"a","title":"Original title","body":"Original text","updated_date":"2026-01-01T00:00:00Z"},
                          {"id":"b","title":"Second title","body":"Second text","updated_date":"2026-01-01T00:00:00Z"},
                          {"id":"c","title":"Retired source","body":"Text","updated_date":"2026-01-01T00:00:00Z"}]
        self.snippets = [{"id":"s","document_id":"a","body":"Snippet"}]
        self.counts = {"Document":len(self.documents),"Snippet":len(self.snippets)}
        manifest = {}
        with ZipFile(self.system / "source-archive/original-business-exports.zip", "w") as zip_file:
            for name, rows in (("Document",self.documents),("Snippet",self.snippets)):
                path = self.save(name,rows)
                proof = sha(path)
                self.db.execute("INSERT INTO imports VALUES(?,?,?)",(name,len(rows),proof))
                self.db.execute("INSERT INTO schemas VALUES(?,?)",(name,json.dumps({"name":name,"properties":{}})))
                self.db.executemany("INSERT INTO records VALUES(?,?,?)",[(name,r["id"],json.dumps(r)) for r in rows])
                zip_file.write(path,path.name)
                manifest[path.name] = {"original":proof,"archived":proof}
            zip_file.writestr("source-checksums.json",json.dumps(manifest))
        self.db.commit()

    def save(self,name,rows):
        path = self.incoming / (name+"_export.csv")
        with path.open("w", newline="") as out:
            if rows:
                writer = csv.DictWriter(out,fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
        return path

    def run_plan(self,apply=None,time="2026-01-02T00:00:00Z"):
        return synchronize(self.system,self.incoming,self.counts,time,apply)

    def get(self,name,key):
        return json.loads(self.db.execute("SELECT body FROM records WHERE entity=? AND id=?",(name,key)).fetchone()[0])

    def test_three_way_merge_retains_conflicts_deletions_local_edits_and_new_parent(self):
        self.assertEqual(self.run_plan()["action_counts"], {})
        local = {**self.documents[0],"title":"Local title","updated_date":"2026-01-01T22:00:00Z"}
        self.db.execute("UPDATE records SET body=? WHERE entity='Document' AND id='a'",(json.dumps(local),))
        self.db.execute("UPDATE records SET body=json_set(body,'$.body','Locally edited') WHERE entity='Document' AND id='b'")
        self.db.commit()
        a = {**self.documents[0],"body":"New source text","updated_date":"2026-01-01T13:00:00Z"}
        b = {**self.documents[1],"body":"Different source text"}
        d = {**a,"id":"d","title":"Another document"}
        self.save("Document",[a,b,d])
        self.snippets += [{"id":"new","document_id":"d","body":"A source snippet"},
                          {"id":"no-parent","document_id":"missing","body":"Read original evidence"}]
        self.save("Snippet",self.snippets)
        self.counts["Snippet"] = 3
        plan = self.run_plan()
        self.assertEqual(plan["action_counts"],{"Update":1,"Create":2,"Both systems changed the same field":1,
                                                "Source removal needs review":1,"Reference needs review":1})
        self.assertEqual(self.get("Document","a"),local)
        with self.assertRaisesRegex(ValueError,"reviewed plan changed"):
            self.run_plan("wrong-plan")
        result = self.run_plan(plan["plan"])
        self.assertTrue(result["applied"])
        self.assertEqual(self.get("Document","a"),{**a,"title":"Local title","updated_date":local["updated_date"]})
        self.assertEqual(self.get("Document","b")["body"],"Locally edited")
        self.assertEqual(self.get("Document","c")["title"],"Retired source")
        self.assertEqual(self.get("Snippet","new")["document_id"],"d")
        self.assertTrue(self.run_plan(plan["plan"])["already_applied"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM changes").fetchone()[0],3)
        self.assertEqual(self.run_plan()["action_counts"],{"Both systems changed the same field":1,
                                                          "Source removal needs review":1,"Reference needs review":1})
        a["body"]="Third version"; self.save("Document",[a,b,d])
        with self.assertRaisesRegex(ValueError,"last accepted"):
            self.run_plan()
        new_plan=self.run_plan(time="2026-01-03T00:00:00Z")
        self.assertEqual(new_plan["action_counts"]["Update"],1)
        self.run_plan(new_plan["plan"],time="2026-01-03T00:00:00Z")
        self.assertEqual(self.get("Document","a")["body"],"Third version")

    def test_recovery_binds_accepted_capture_to_the_exact_export_files(self):
        self.assertIsNone(verify_production(self.system))
        plan = self.run_plan()
        self.run_plan(plan["plan"])
        audit = {"checked":"2026-01-02T12:00:00Z","summary":{},
                 "tables":{e:{"export_rows":n} for e,n in self.counts.items()}}
        with patch("production_snapshot.compare",return_value=audit):
            saved = verify_production(self.system,self.incoming)
            self.assertEqual(verify_production(self.system),saved)
            self.save("Document",self.documents[:1])
            with self.assertRaisesRegex(ValueError,"differ from the accepted"):
                verify_production(self.system,self.incoming)
            self.assertEqual(verify_production(self.system)["snapshot"],plan["snapshot"])

    def test_sender_coverage_distinguishes_empty_failed_and_missing_queries(self):
        with (self.incoming/"AppSetting_export.csv").open("w",newline="") as file:
            writer=csv.writer(file)
            writer.writerow(["key","value"])
            writer.writerow(["ads_ingest_status",json.dumps({"queries":{
                "countyPerformance":{"ok":True,"rows":0},
                "changeEvents":{"ok":False,"rows":0,"error":"invalid range on change_event.change_date_time"}}})])
        queries=ads_delivery(self.incoming)["queries"]
        self.assertEqual(queries["countyPerformance"],{"ok":True,"rows":0})
        self.assertFalse(queries["changeEvents"]["ok"])
        self.assertIn("date range",queries["changeEvents"]["reason"])
        self.assertIsNone(queries["targeting"]["ok"])

    def test_truncated_or_duplicate_export_stops_the_entire_plan(self):
        self.save("Document",self.documents[:1])
        with self.assertRaisesRegex(ValueError,"expected 3"):
            self.run_plan()
        self.save("Document",[self.documents[0]]*3)
        with self.assertRaisesRegex(ValueError,"Repeated record"):
            self.run_plan()
        self.assertEqual(self.db.execute("SELECT count(*) FROM changes").fetchone()[0],0)

    def test_later_local_edit_invalidates_approval_and_integration_keys_stay_local(self):
        self.save("Document",[{**self.documents[0],"title":"New source title"},*self.documents[1:]])
        plan = self.run_plan()
        self.db.execute("UPDATE records SET body=json_set(body,'$.title','Local decision') WHERE entity='Document' AND id='a'")
        self.db.commit()
        with self.assertRaisesRegex(ValueError,"reviewed plan changed"):
            self.run_plan(plan["plan"])
        self.assertEqual(self.run_plan()["action_counts"],{"Both systems changed the same field":1})
        self.assertEqual(compare_record(None,{"key":"geo_topology_url"},None,"AppSetting")[0],"Integration setting needs review")
        self.assertEqual(compare_record(None,{"key":"ads_webhook_secret"},None,"AppSetting")[0],"Integration setting needs review")
