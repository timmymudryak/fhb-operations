"""Offline Oracle ingestion tests with disposable synthetic cases and local IPC."""
from contextlib import closing
from http.client import HTTPConnection, HTTPMessage
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

try:
    from . import refresh as r
except ImportError:
    import refresh as r

LID="00000000-0000-4000-8000-000000000001"
OTHER="00000000-0000-4000-8000-000000000002"
T0="2025-01-01T10:00:00Z"
T1="2025-01-02T10:00:00Z"
T2="2025-01-03T10:00:00Z"
HEADERS={"Host":"127.0.0.1:8796","Content-Length":"0","X-FHB-Refresh":r.WORKFLOW,"X-FHB-Execution":"342"}


class IPC(unittest.TestCase):
    def test_validation(self):
        def check(method="POST",path="/internal/refresh",**kw):
            h=HTTPMessage()
            for k,v in {**HEADERS,**kw}.items():
                h[k]=v
            return r.validate(method,path,h)
        self.assertEqual(check(),"342")
        for p in [{"method":"GET"},{"path":"//internal/refresh"},{"path":"/internal/refresh?foo=1"},
                  {"X-FHB-Refresh":"editor"},{"X-FHB-Execution":"-1"},{"Host":"remote.test"},
                  {"host":"127.0.0.1:8796"},{"Content-Length":"1"},{"Origin":"http://host"},
                  {"Transfer-Encoding":"chunked"},{"Authorization":"fake"},{"X-Forwarded-For":"127.0.0.1"}]:
            with self.subTest(p=p),self.assertRaises(ValueError):
                check(**p)

    def test_loopback_success_and_failure(self):
        def invoke(execution):
            if execution!="342":
                raise RuntimeError("private failure")
            return {"ok":True,"learning":{"notes":7}}
        with r.Server(("127.0.0.1",0),r.Handler) as server:
            server.operation=invoke
            thread=Thread(target=server.serve_forever,kwargs={"poll_interval":0.03},daemon=True)
            thread.start()
            try:
                for p,h,code in [("/internal/refresh",{},200),("/internal/refresh",{"X-FHB-Execution":"343"},503),
                                 ("/internal/refresh",{"Host":"bad"},400),("/internal/refresh?skip=1",{},400)]:
                    with closing(HTTPConnection(*server.server_address,timeout=2)) as conn:
                        conn.request("POST",p,headers={**HEADERS,**h})
                        response=conn.getresponse()
                        self.assertEqual(response.status,code)
                        doc=json.loads(response.read())
                        self.assertEqual(doc,{"ok":True,"learning":{"notes":7}} if code==200 else {"ok":False})
            finally:
                server.shutdown()
                thread.join(timeout=2)

    def test_unit_constraints(self):
        src=Path(__file__).with_name("ops").joinpath("fhb-brain-refresh.service").read_text()
        directives=set(line for line in src.splitlines() if not line.startswith("#"))
        self.assertTrue({"User=fhbingest","Environment=BRAIN_COLLECT=0","IPAddressDeny=any",
                         "EnvironmentFile=/etc/fhb/brain-writer.env","ProtectSystem=strict"}<=directives)
        self.assertFalse(any(line.startswith("LoadCredential") for line in directives))


class FakeStore:
    def __init__(self):
        self.docs={}
    def get(self,key):
        return self.docs.get(key)
    def put(self,doc):
        previous=self.get(doc["key"])
        if previous and doc["as_of"]==previous["as_of"] and dict(doc,status=previous["status"])!=previous:
            raise ValueError("ambiguous revision")
        self.docs[doc["key"]]=doc
        return {"changed":previous!=doc}
    def sync(self,items,name,expected_count):
        assert len(items)==expected_count
        return {"inserted":sum(self.put(doc)["changed"] for doc in items),"updated":0,"removed":0}


class Refresh(unittest.TestCase):
    def setUp(self):
        tree=TemporaryDirectory()
        self.addCleanup(tree.cleanup)
        self.root=Path(tree.name)
        self.archive=self.root/"archive"
        self.cases=self.archive/"cases"
        self.catalog=self.root/"catalog/index.sqlite"
        self.vault=self.root/"vault"
        self.inbox=self.root/"inbox"
        for path in [self.archive,self.archive/"raw",self.archive/"state",self.cases,self.catalog.parent,self.inbox]:
            path.mkdir(mode=0o700)
        for section in ["Playbooks","Decisions","Reference"]:
            folder=self.vault/"FHB Operations"/section
            folder.mkdir(parents=True)
            (folder/"Rule.md").write_text("---\nstatus: confirmed\n---\nInternal synthetic rule")
        self.brain=FakeStore()
        self.doc={"key":"case:"+LID,"lead_id":LID,"kind":"deal","status":"verified","title":"SYNTHETIC TITLE",
                  "body":"A private synthetic observation","source":"fixture:deal","as_of":T1,"meta":{"contract_price":"999"}}
        self.casefile=self.cases/(LID+".json")
        self.card()
        self.original="SECRET NOTE"
        self.lead={"id":LID,"contractPrice":"999.00","propertyLine1":"100 Fiction St","createdAt":T0}
        self.add("lead",self.lead,T0)
        self.add("note",{"id":OTHER,"leadId":LID,"body":self.original,"createdAt":T0},T0)

    def card(self,**changes):
        self.casefile.write_text(json.dumps({**self.doc,**changes}))
        self.casefile.chmod(0o600)

    def add(self,kind,row,date):
        with closing(r.raw.Archive(self.archive/"raw")) as archive:
            archive.add(kind,row,date)

    def invoke(self,exe="1",enabled=False):
        return r.run(self.brain,exe,vault=self.vault,inbox=self.inbox,archive=self.archive,
                     catalog=self.catalog,collect_enabled=enabled)

    def test_refresh_minimized_and_replay(self):
        with patch.object(r.collector,"oracle_reader",side_effect=AssertionError("no outbound read")):
            counts=self.invoke()
            self.assertTrue(counts["ok"])
            self.assertEqual(counts["learning"]["notes"],3)
            self.assertEqual(counts["catalog_leads"],1)
            self.assertEqual(counts["cases"]["changed"],1)
            self.assertEqual(self.invoke(),counts)
            self.assertEqual(self.invoke("2")["cases"]["unchanged"],1)
        data=self.catalog.read_bytes()
        for text in (self.original,self.doc["body"],self.doc["title"]):
            self.assertNotIn(text.encode(),data)
            self.assertNotIn(text,json.dumps(counts))
        self.assertNotIn(LID,json.dumps(counts))
        self.assertEqual(self.catalog.stat().st_mode&0o777,0o640)
        self.assertEqual(r.raw.Catalog(self.catalog).resolve("100 Fiction Street")[0]["lead"],LID)

    def test_malformed_held(self):
        for index,change in enumerate([{"key":"unrelated"},{"lead_id":OTHER},{"status":"pending"},
                                       {"as_of":"2099-01-01T00:00:00Z"},{"body":"bad https://example.invalid/?token=abc"},
                                       {"meta":{"contract_price":500}},{"meta":{"contract_price":"998"}},
                                       {"source":"file:///temp/source.pdf"}]):
            with self.subTest(change=change):
                self.card(**change)
                self.assertEqual(self.invoke(str(index+1))["cases"]["held"],1)
                self.assertFalse(self.brain.get("case:"+LID))
        self.casefile.write_text("{")
        self.assertEqual(self.invoke("10")["cases"]["held"],1)

    def test_no_regression_or_conflict(self):
        self.invoke()
        self.card(body="Ambiguous")
        self.assertEqual(self.invoke("2")["cases"]["held"],1)
        self.card(as_of=T0)
        self.assertEqual(self.invoke("3")["cases"]["held"],1)
        self.assertEqual(self.brain.get("case:"+LID),self.doc)

    def test_conflicting_newer_deal_value_withholds_old_card(self):
        self.invoke()
        self.add("lead",dict(self.lead,contractPrice="1001"),T2)
        result=self.invoke("2")
        self.assertEqual(result["cases"]["unconfirmed"],1)
        self.assertEqual(self.brain.get("case:"+LID)["status"],"pending")
        self.assertEqual(self.invoke("3")["cases"]["held"],1)
        self.card(as_of=T2,meta={"contract_price":"1001"})
        self.assertEqual(self.invoke("4")["cases"]["changed"],1)

    def test_new_retrade_holds_before_exposing(self):
        self.add("retrade",{"id":OTHER,"leadId":LID,"createdAt":T2},T2)
        self.assertEqual(self.invoke()["cases"]["held"],1)
        self.assertIsNone(self.brain.get("case:"+LID))

    def test_bad_replacement_cannot_hide_new_file(self):
        self.invoke()
        self.casefile.write_text("{")
        self.add("file",{"id":OTHER,"leadId":LID,"createdAt":T0,"updatedAt":T2},T2)
        self.assertEqual(self.invoke("2")["cases"]["held"],1)
        self.assertEqual(self.brain.get("case:"+LID)["status"],"pending")
        self.card(as_of=T2)
        self.assertEqual(self.invoke("3")["cases"]["changed"],1)
        self.assertEqual(self.brain.get("case:"+LID)["status"],"verified")

    def test_read_only_collector_opt_in(self):
        with patch.object(r.collector,"oracle_reader",return_value=object()), patch.object(
                r.collector,"collect",return_value={"pages":3,"open_holds":1,"hidden":77,"body":self.original}) as poll:
            result=self.invoke(enabled=True)
            self.assertEqual(result["collector"],{"pages":3,"open_holds":1})
            self.assertEqual(self.invoke(enabled=True),result)
            self.assertEqual(poll.call_count,1)
            self.assertEqual(poll.call_args.kwargs,{"max_pages":8})

    def test_interruption_does_not_publish_false_success(self):
        self.invoke()
        prior=self.catalog.read_bytes()
        marker=self.archive/"state/refresh-receipt.json"
        with patch.object(r.collector,"oracle_reader",side_effect=RuntimeError("connection failed")):
            with self.assertRaises(RuntimeError):
                self.invoke("2",enabled=True)
        self.assertEqual(json.loads(marker.read_text())["execution"],"1")
        self.assertEqual(self.catalog.read_bytes(),prior)
