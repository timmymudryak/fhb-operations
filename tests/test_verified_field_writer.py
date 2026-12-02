from copy import deepcopy
from datetime import datetime,timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"deployment/oracle"),str(ROOT/"outputs/FHB Operations Studio/engine")]
from verified_field_writer import process, current_acquisition
from unittest.mock import patch

class SignedFieldWrites(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.p=Path(temp.name)
        self.lid="abb20c70-a933-4643-aa93-de229fef6131"
        self.case={"lead_id":self.lid,"address":"1 Example Rd","contact_id":"party","phone":"+12025550123","field":"property_beds",
                   "value":3,"sources":[{"id":"source"}],"event_at":"2026-12-01T00:00:00Z","fingerprint":"hash"}
        self.profile={"lead_id":self.lid,"property_address":"1 Example Rd","lead":{"property_beds":None,"contact_id":"party"}}
        self.writes=[]
        self.tasks=[]
    def read(self,name,args):
        if name=="leo_lead_get":
            return deepcopy(self.profile)
        if name=="leo_tasks_list":
            return {"tasks":list(self.tasks)}
        return {name.split("_")[1]:[]}
    def write(self,lid,field,value,profile):
        self.writes.append((lid,field,value))
        self.profile["lead"][field]=value
        return {"submitted":True,"state":"verified"}
    def run_one(self,**kwargs):
        def save(path,obj):
            path.write_text(json.dumps(obj))
            path.chmod(0o600)
        return process(self.p,self.p,self.read,datetime.now(timezone.utc),self.case,kwargs.get("earlier",set()),
                       kwargs.get("refresh",lambda f,n,c:c),kwargs.get("write",self.write),save)
    def test_repeated_event_creates_one_native_update(self):
        self.assertEqual(self.run_one(),"verified")
        self.profile["lead"]["property_beds"]=None
        self.assertEqual(self.run_one(),"noop")
        self.assertEqual(len(self.writes),1)
    def test_verified_pre_submit_lock_contention_can_retry(self):
        self.assertEqual(self.run_one(write=lambda *args:{"submitted":False,"state":"held","reason":"service browser is in use"}),"held")
        self.assertEqual(self.run_one(),"verified")
        self.assertEqual(self.run_one(),"noop")
        self.assertEqual(len(self.writes),1)
        self.assertEqual(len(list(self.p.glob("*.presubmit.json"))),1)

    def test_changed_thread_context_blocks_previously_confirmed_source(self):
        case={**self.case,"sources":[{"type":"slack_underwriting"}]}
        parent={"ts":"1795457366.332189","user":"party","text":"subject"}
        row={"messages":[parent],"thread_ts":parent["ts"]}
        with patch("underwriting_slack.key_from_file",return_value="alias"),patch("underwriting_slack.client"), \
             patch("underwriting_slack.for_lead",return_value=[row]),patch("underwriting_slack.all_messages",return_value=[parent,{**parent,"ts":"1795457399.332189"}]), \
             patch("field_evidence.refresh_candidate") as refresh:
            self.assertIsNone(current_acquisition(self.read,datetime.now(timezone.utc),case))
            refresh.assert_not_called()

    def test_zero_false_and_mismatched_identity(self):
        for value in [0,False,5]:
            self.profile["lead"]["property_beds"]=value
            self.assertEqual(self.run_one(),"held")
        self.profile["lead"]["property_beds"]=None
        self.profile["lead"]["contact_id"]="different"
        self.assertEqual(self.run_one(),"held")
        self.assertEqual(self.writes,[])
    def test_source_change_and_previously_written_target(self):
        self.assertEqual(self.run_one(refresh=lambda f,n,c:None),"held")
        self.assertEqual(self.run_one(earlier={(self.lid,"property_beds")}),"noop")
        self.assertEqual(self.writes,[])
    def test_uncertain_commit_gets_read_only_verification(self):
        def uncertain(*args):
            self.write(*args)
            raise TimeoutError()
        with self.assertRaises(TimeoutError): self.run_one(write=uncertain)
        self.assertEqual(self.run_one(),"verified")
        self.assertEqual(len(self.writes),1)
    def test_unexpected_task_is_preserved_and_blocks_subsequent_write(self):
        def concurrent(*args):
            result=self.write(*args);self.tasks.append({"id":"observed"});return result
        with self.assertRaises(RuntimeError): self.run_one(write=concurrent)
        self.assertEqual(self.run_one(),"held")
        self.assertEqual(len(self.writes),1)
