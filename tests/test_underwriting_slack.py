from datetime import datetime,timedelta,timezone
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
import unittest
from uuid import UUID

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"deployment/oracle"))
from daily_evidence import atomic
import underwriting_slack as uw

def ts(i):
    return "1796000000."+str(i).zfill(6)
def msg(t,body,thread=None):
    m={"ts":t,"text":body,"user":"speaker"}
    if thread:m["thread_ts"]=thread
    return m

class SlackReader(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.p=Path(self.tmp.name);(self.p/"threads").mkdir()
        self.data={"channel":uw.CHANNEL,"by_lead":{},"threads":{},"seed_at":"2026-12-02T15:00:00Z"}
        self.parents=[];self.threads={};self.requested=[]
        self.now=datetime(2026,12,2,22,tzinfo=timezone.utc)
    def seed(self,n=45):
        for i in range(n):
            t=ts(10*i);lid=str(UUID(int=i+1))
            requested=msg(t,str(100+i)+" Maple Road, Charlotte, NC 28202")
            reply=msg(ts(10*i+1),"Seller needs time.",t)
            self.threads[t]=[requested,reply]
            self.parents.append({**requested,"latest_reply":reply["ts"],"reply_count":1})
            own={"lead_id":lid,"channel":uw.CHANNEL,"thread_ts":t,"root_text":requested["text"],"messages":[requested,reply]}
            self.data["threads"][t]=uw.save_thread(self.p,own)
            self.data["by_lead"][lid]=[t]
        atomic(self.p/"index.json",self.data)
    def fetch(self,method,args):
        if method=="conversations.history":return {"messages":self.parents}
        t=args["ts"];self.requested.append(t)
        return {"messages":self.threads[t]}
    def run_index(self,fetch=None):
        return uw.refresh_index(self.p,json.loads((self.p/"index.json").read_text()),fetch or self.fetch,lambda *v:self.fail("No Leo profile needed"),self.now)
    def test_unchanged_archive_skips_full_reads_and_rotates_oldest(self):
        self.seed()
        initial=self.run_index()
        self.assertEqual((initial["threads"],initial["refreshed"],initial["unchanged"]),(45,16,29))
        first=set(self.requested);self.requested=[];self.now+=timedelta(days=1)
        self.run_index()
        self.assertEqual(len(self.requested),16)
        self.assertFalse(first & set(self.requested))
    def test_deltas_and_changed_root_remain_separate(self):
        self.seed();self.run_index();self.requested=[]
        t=self.parents[40]["ts"]
        extra=msg(ts(402),"Changed amount",t)
        self.threads[t].append(extra);self.parents[40].update(latest_reply=extra["ts"],reply_count=2)
        self.parents[38]["text"]="Another address entirely"
        out=self.run_index()
        self.assertEqual(self.requested,[t])
        self.assertEqual((out["threads"],out["excluded"]),(44,1))
        index=json.loads((self.p/"index.json").read_text())
        self.assertIn("excluded",index["threads"][self.parents[38]["ts"]])
    def test_duplicate_parent_on_each_page_is_verified_and_counted_once(self):
        t=ts(10);head=msg(t,"120 Maple Rd",t)
        pages={None:{"messages":[head,msg(ts(11),"One",t)],"has_more":True,"response_metadata":{"next_cursor":"A"}},
               "A":{"messages":[head,msg(ts(12),"Two",t)],"has_more":True,"response_metadata":{"next_cursor":"B"}},
               "B":{"messages":[head,msg(ts(13),"Three",t)],"has_more":False}}
        rows=uw.all_messages(lambda m,a:pages[a.get("cursor")],"conversations.replies",{"ts":t})
        self.assertEqual([r["ts"] for r in rows],[t,ts(11),ts(12),ts(13)])
        pages["A"]["messages"][0]={**head,"text":"Different house"}
        with self.assertRaises(uw.ThreadMismatch):
            uw.all_messages(lambda m,a:pages[a.get("cursor")],"conversations.replies",{"ts":t})
    def test_long_thread_resumes_its_saved_page_after_rate_limit(self):
        t=ts(10);head=msg(t,"120 Maple Rd",t);cp=self.p/"pages"/"a.json"
        def request(m,a):
            if not a.get("cursor"):
                return {"messages":[head,msg(ts(11),"A",t)],"response_metadata":{"next_cursor":"A"}}
            raise uw.RateLimited(130)
        with self.assertRaises(uw.RateLimited):
            uw.all_messages(request,"conversations.replies",{"ts":t},checkpoint=cp,marker=["1"])
        def resume(m,a):
            self.assertEqual(a.get("cursor"),"A")
            return {"messages":[head,msg(ts(12),"B",t)],"has_more":False}
        rows=uw.all_messages(resume,"conversations.replies",{"ts":t},checkpoint=cp,marker=["1"])
        self.assertEqual(len(rows),3)
    def test_mixed_complete_thread_is_excluded_without_disabling_healthy_siblings(self):
        self.seed(4);t=self.parents[0]["ts"]
        self.threads[t][1]["thread_ts"]=ts(40)
        result=self.run_index()
        self.assertEqual(result["status"],"Current matched threads")
        self.assertEqual((result["threads"],result["excluded"],result["refreshed"]),(3,1,3))
        self.assertIn("excluded",json.loads((self.p/"index.json").read_text())["threads"][t])
    def test_interrupted_rotation_reuses_completed_roots_on_retry(self):
        self.seed()
        def limited(m,a):
            if m=="conversations.replies" and a["ts"]==ts(50):raise uw.RateLimited(90)
            return self.fetch(m,a)
        with self.assertRaises(uw.RateLimited):self.run_index(limited)
        self.assertEqual(len(self.requested),5)
        prior=set(self.requested);self.requested=[]
        self.run_index()
        self.assertEqual(len(self.requested),11)
        self.assertFalse(prior & set(self.requested))
    def test_nested_flat_and_formatted_address_types(self):
        expected="122 meadow rd charlotte nc 28202"
        values=[{"propertyLine1":"122 Meadow Road","propertyCity":"Charlotte","propertyState":"NC","propertyZip":"28202"},
                {"address":{"line1":"122 Meadow Road","city":"Charlotte","state":"NC","postalCode":28202}},
                {"property_address":"122 Meadow Rd, Charlotte, NC 28202"}]
        for item in values:self.assertIn(expected,uw.address_aliases(item))
        unit=uw.address_aliases({**values[0],"propertyUnit":"2B"})
        self.assertNotIn(expected,unit)
        self.assertFalse(uw.address_aliases({"propertyAddress":{"other":42}}))

    def test_new_mapping_requires_the_same_deal_and_secondary_identifier(self):
        lid,cid=str(UUID(int=1)),str(UUID(int=2))
        profile={"lead_id":lid,"lead":{"id":lid,"property_line1":"122 Meadow Road","property_city":"Charlotte","property_state":"NC",
                                       "property_zip":"28202","contact_id":cid},"contact":{"id":cid,"email":"seller@example.com"},
                 "phones":[{"e164":"+12025550101"}],"property_address":"122 Meadow Rd, Charlotte, NC 28202"}
        roots=uw.property_roots(lambda *args:{"leads":[{"id":lid,"propertyLine1":"122 Meadow Road","propertyCity":"Charlotte",
                                                        "propertyState":"NC","propertyZip":"28202"}],"next_cursor":None})
        root=msg(ts(1),"122 Meadow Rd, Charlotte, NC 28202")
        self.assertIsNone(uw.new_link([root],roots,{},lambda *a:profile))
        self.assertEqual(uw.new_link([root,msg(ts(2),"Seller phone 202-555-0101")],roots,{},lambda *a:profile)["contact_id"],cid)
        self.assertIsNone(uw.new_link([{**root,"text":"122 Meadow Rd, Charlotte, NC 28888"},
                                       msg(ts(2),"https://leo.sm3marketing.com/leads/"+lid)],roots,{},lambda *a:profile))
    def test_duplicate_cross_deal_binding_is_excluded(self):
        self.seed(2)
        self.data["by_lead"][str(UUID(int=90))]=[self.parents[0]["ts"]]
        atomic(self.p/"index.json",self.data)
        self.assertEqual(self.run_index()["excluded"],1)

    def test_http429_obeys_retry_after_and_does_not_wait_beyond_budget(self):
        class Response(BytesIO):
            headers={}
        class Transport:
            def __init__(self):self.calls=0
            def open(self,req,timeout):
                self.calls+=1
                if self.calls==1:raise HTTPError(req.full_url,429,"limited",{"Retry-After":"3"},BytesIO(b""))
                return Response(b'{"ok":true,"messages":[]}')
        t=Transport();delays=[]
        fetch=uw.client("xoxb-test",transport=t,retry_budget=4,sleep=delays.append)
        self.assertTrue(fetch("conversations.history",{"channel":uw.CHANNEL})["ok"])
        self.assertEqual((t.calls,delays),(2,[3]))
        t=Transport();delays=[]
        with self.assertRaises(uw.RateLimited) as e:
            uw.client("xoxb-test",transport=t,retry_budget=2,sleep=delays.append)("conversations.history",{"channel":uw.CHANNEL})
        self.assertEqual((e.exception.seconds,t.calls,delays),(3,1,[]))
if __name__=="__main__":unittest.main()
