from datetime import datetime, timezone
from io import BytesIO
import json
import os
from unittest.mock import patch
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deployment/oracle"))
import portfolio_sources as sources

LID, CID, ARCHIVED = (str(UUID(int=i)) for i in (1, 2, 3))
TS = "1796660000.000100"
REPLY = "1796660000.000200"
NOW = datetime(2026, 12, 7, 23, tzinfo=timezone.utc)
ADDR = "14 Test Street, Charlotte, NC 28202"


class PortfolioSources(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.scratch = Path(self.temp.name) / "night"
        self.seeds = Path(self.temp.name) / "uw"
        self.seeds.mkdir()
        self.row = {"id":LID, "contactId":CID, "propertyLine1":"14 Test Street", "propertyCity":"Charlotte",
                    "propertyState":"NC", "propertyZip":"28202", "archivedAt":None}
        self.profile = {"lead_id":LID, "property_address":ADDR, "contact":{"id":CID,"email":"seller@example.com"},
                        "lead":{"id":LID,"contact_id":CID,"property_line1":"14 Test Street","property_city":"Charlotte",
                                "property_state":"NC","property_zip":"28202"}, "phones":[{"e164":"+17045550101"}]}
        self.other = {**self.row,"id":ARCHIVED,"propertyLine1":"12 Separate Dr","archivedAt":"2026-11-01"}
        self.parent = {"ts":TS,"text":ADDR,"user":"staff","reply_count":1,"latest_reply":REPLY}
        self.reply = {"ts":REPLY,"text":"Seller phone 704-555-0101, seller asking $250k.","thread_ts":TS,"user":"staff"}
        self.reply_reads = 0
        self.other_parents = []

    def leo(self, method, args):
        if method=="leo_lead_get":
            self.assertEqual(args["id"],LID)
            return self.profile
        self.assertEqual((method,args["archived"]),("leo_leads_list","any"))
        if args.get("cursor")=="2":
            return {"leads":[self.other],"next_cursor":None}
        return {"leads":[self.row],"next_cursor":"2"}

    def slack(self, method, args):
        if method=="auth.test":
            return {"team_id":sources.uw.WORKSPACE,"bot_id":"bot"}
        self.assertEqual(args["channel"],sources.uw.CHANNEL)
        if method=="conversations.history":
            parents=[self.parent] if args.get("oldest")==TS else [self.parent,*self.other_parents]
            return {"messages":parents}
        self.assertEqual(method,"conversations.replies")
        self.reply_reads+=1
        return {"messages":[self.parent,self.reply]}

    def collect(self):
        return sources.collect(self.leo,self.slack,self.scratch,now=NOW,seed_dir=self.seeds)

    def test_all_pages_including_archived_and_unlinked(self):
        self.other_parents=[{"ts":"1796660001.000000","text":"Seller wants 400k","user":"staff"}]
        result=self.collect()
        cov=result["coverage"]
        self.assertEqual((cov["leads"],cov["archived_leads"],cov["pages"],cov["final_pages"]),(2,1,2,2))
        self.assertEqual((cov["matched_leads"],cov["leads_without_bound_thread"],cov["messages"]),(1,1,3))
        self.assertEqual(result["lead_ids"],[LID,ARCHIVED])
        t=result["threads"][0]
        self.assertEqual((t["contact_id"],t["phone"],t["thread_ts"]),(CID,"+17045550101",TS))
        self.assertEqual(len(result["holds"]),1)
        self.assertEqual(sources.refresh_thread(self.leo,self.slack,t),t)
        self.reply["text"]="Seller changed the asking price"
        with self.assertRaisesRegex(ValueError,"changed"):sources.refresh_thread(self.leo,self.slack,t)

    def test_bad_phone_unit_zip_and_ambiguous_address_hold(self):
        self.profile["phones"][0]["bad_at"]="2026-12-01"
        self.assertFalse(self.collect()["threads"])
        del self.profile["phones"][0]["bad_at"]
        self.profile["lead"]["property_unit"]="2"
        self.assertFalse(self.collect()["threads"])
        del self.profile["lead"]["property_unit"]
        self.profile["lead"]["property_zip"]="28201"
        self.assertFalse(self.collect()["threads"])
        self.profile["lead"]["property_zip"]="28202"
        self.other["propertyLine1"]="14 Test Street"
        self.assertFalse(self.collect()["threads"])

    def test_census_repeated_id_or_cursor_or_truncation_fails(self):
        for page in ({"leads":[self.row],"next_cursor":"repeat"},{"leads":[self.row]},
                     {"leads":[],"next_cursor":"A"},{"leads":[self.row],"next_cursor":None,"has_more":True}):
            with self.subTest(page=page), self.assertRaises(ValueError):
                sources.census(lambda *unused:page)

    def test_unbound_thread_with_same_property_blocks_older_sibling(self):
        self.other_parents=[{"ts":"1796660001.000000","text":ADDR,"user":"staff"}]
        result=self.collect()
        self.assertFalse(result["threads"])
        self.assertEqual(result["write_blocked_lead_ids"],[LID])
        self.assertEqual(len(result["holds"]),2)

    def test_archived_inaccessible_profile_counted_and_held(self):
        self.row["archivedAt"]="2026-11-20"
        def reader(method,args):
            if method=="leo_lead_get":
                raise RuntimeError("Leo returned HTTP 404 for leo_lead_get.")
            return self.leo(method,args)
        result=sources.collect(reader,self.slack,self.scratch,now=NOW,seed_dir=self.seeds)
        self.assertFalse(result["threads"])
        self.assertEqual(result["coverage"]["archived_leads"],2)
        self.assertEqual(result["write_blocked_lead_ids"],[LID])
        self.row["archivedAt"]=None
        with self.assertRaisesRegex(RuntimeError, "404"):
            sources.collect(reader,self.slack,self.scratch,now=NOW,seed_dir=self.seeds)

    def test_replies_mixed_with_other_leo_id_held(self):
        self.reply["text"]+=" https://leo.sm3marketing.com/leads/"+ARCHIVED
        self.assertFalse(self.collect()["threads"])

    def test_new_same_calendar_day_scan_includes_new_roots_and_reply_edits(self):
        self.collect()
        self.reply["text"]="Seller phone 704-555-0101, seller asking $200k."
        from datetime import timedelta
        changed=sources.collect(self.leo,self.slack,self.scratch, now=NOW+timedelta(hours=1),
                                business_date="2026-12-07",seed_dir=self.seeds)
        self.assertEqual(changed["threads"][0]["messages"][-1]["text"],self.reply["text"])
        self.assertEqual(self.reply_reads,2)
        self.assertFalse((self.scratch/"history-cutoff.json").exists())

    def test_complete_reply_set_required(self):
        self.parent["reply_count"]=2
        with self.assertRaises(sources.uw.ThreadMismatch):
            self.collect()

    def test_transport_failure_is_not_negative_evidence(self):
        def fail(method,args):
            if method=="conversations.replies":raise sources.uw.RateLimited(60)
            return self.slack(method,args)
        with self.assertRaises(sources.uw.RateLimited):
            sources.collect(self.leo,fail,self.scratch,now=NOW,seed_dir=self.seeds)

    def test_previously_verified_seed_rechecked_without_name_or_phone_in_text(self):
        self.reply["text"]="Seller wants 250k"
        seed={k:self.parent[k] for k in ("text","ts")}
        seed={"channel":sources.uw.CHANNEL,"lead_id":LID,"contact_id":CID,"phone":"+17045550101",
              "address":ADDR,"thread_ts":TS,"root_text":seed["text"],"messages":[self.parent,self.reply]}
        (self.seeds/"threads").mkdir()
        ref=sources.uw.save_thread(self.seeds,seed)
        sources.atomic(self.seeds/"index.json",{"channel":sources.uw.CHANNEL,"threads":{TS:ref},"by_lead":{LID:[TS]}})
        self.assertEqual(self.collect()["coverage"]["matched_threads"],1)
        self.profile["lead"]["contact_id"]=ARCHIVED
        self.assertEqual(self.collect()["coverage"]["matched_threads"],0)

    def test_resume_preserves_full_verified_thread(self):
        t2="1796660001.000000"
        self.other_parents=[{"ts":t2,"text":"123 Another St","latest_reply":"1796660001.000100","reply_count":1}]
        def fail(method,args):
            if method=="conversations.replies" and args["ts"]==t2:raise sources.uw.RateLimited(80)
            return self.slack(method,args)
        for _ in range(2):
            with self.assertRaises(sources.uw.RateLimited):
                sources.collect(self.leo,fail,self.scratch,now=NOW,seed_dir=self.seeds)
        self.assertEqual(self.reply_reads,1)

    def test_enrolled_extra_multiline_thread_and_isolated_equal_timestamp(self):
        cid="C1234567890"
        parent={**self.parent,"text":"Property: "+ADDR+"\nSeller phone 704-555-0101"}
        def additional(method,args):
            if method=="auth.test":return {"team_id":sources.uw.WORKSPACE,"user_id":"U1234567890"}
            self.assertEqual(args["channel"],cid)
            return {"messages":[parent, self.reply]} if method=="conversations.replies" else {"messages":[parent]}
        readers={sources.uw.CHANNEL:self.slack,cid:additional}
        result=sources.collect(self.leo,readers,self.scratch,now=NOW,seed_dir=self.seeds)
        self.assertEqual(result["coverage"]["matched_threads"],2)
        self.assertEqual(result["coverage"]["matched_leads"],1)
        self.assertEqual(set(result["coverage"]["channels"]),set(readers))
        optional=next(t for t in result["threads"] if t["channel"]==cid)
        self.assertIn(cid,optional["permalink"])
        self.assertEqual(sources.refresh_thread(self.leo,readers,optional),optional)
        with self.assertRaisesRegex(ValueError,"Unenrolled"):
            sources.refresh_thread(self.leo,self.slack,optional)
        self.assertTrue((self.scratch/cid/"threads"/(TS+".json.gz")).is_file())


class EnrolledSlack(unittest.TestCase):
    PRINCIPAL="U1234567890"
    PEER="U2345678901"
    def setUp(self):
        self.spec={"kind":"im","channel":"D1234567890","principal":self.PRINCIPAL,"peer":self.PEER}
        self.auth={"ok":True,"team_id":sources.uw.WORKSPACE,"user_id":self.PRINCIPAL}
        self.details={"id":self.spec["channel"],"user":self.PEER,"is_im":True}
        self.scopes={"im:history","im:read"}

    def test_scope_principal_workspace_peer_private_membership(self):
        sources.verified_grant(self.spec,self.auth,self.scopes,self.details)
        for auth,scope,details in ((dict(self.auth,user_id=self.PEER),self.scopes,self.details),
                                   (dict(self.auth,team_id="other"),self.scopes,self.details),
                                   (self.auth,self.scopes|{"chat:write"},self.details),
                                   (self.auth,self.scopes,dict(self.details,user="U9999999999")),
                                   (self.auth,self.scopes,dict(self.details,is_mpim=True)),
                                   (self.auth,self.scopes,dict(self.details,is_ext_shared=True))):
            with self.assertRaises(ValueError):sources.verified_grant(self.spec,auth,scope,details)
        spec={"kind":"private","channel":"G1234567890","principal":self.PRINCIPAL}
        info={"id":spec["channel"],"is_group":True,"is_private":True,"is_member":True}
        scopes={"groups:read","groups:history"}
        sources.verified_grant(spec,self.auth,scopes,info)
        for name in ("is_member","is_private"):
            with self.assertRaises(ValueError):sources.verified_grant(spec,self.auth,scopes,{**info,name:False})

    def test_transport_never_reads_other_conversation_or_calls_write_method(self):
        calls=[]
        outer=self
        class Fake:
            def open(self,req,timeout):
                from urllib.parse import urlsplit,parse_qs
                url=urlsplit(req.full_url)
                selfargs=parse_qs(url.query)
                method=url.path.split("/")[-1]
                calls.append(method)
                if method=="auth.test":body=outer.auth
                elif method=="conversations.info":
                    outer.assertEqual(selfargs["channel"],[outer.spec["channel"]])
                    body={"ok":True,"channel":outer.details}
                else:body={"ok":True,"messages":[]}
                reply=BytesIO(json.dumps(body).encode())
                reply.headers={"x-oauth-scopes":",".join(sorted(outer.scopes))}
                return reply
        reader=sources.extra_reader(self.spec,"xoxp-fake",transport=Fake(),sleep=lambda _:None)
        reader("conversations.history",{"channel":self.spec["channel"]})
        self.assertEqual(calls,["auth.test","conversations.info","conversations.history"])
        for method,channel in (("conversations.join",self.spec["channel"]),("conversations.history","D1111111111")):
            with self.assertRaises(ValueError):reader(method,{"channel":channel})
        self.assertEqual(len(calls),3)

    def test_host_enrollment_optional_pinned_and_readonly(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(sources.uw,"key_from_file",return_value="xoxb-fake") as read_key:
            cloud=Path(temp)
            self.assertEqual(set(sources.host_readers(cloud)),{sources.uw.CHANNEL})
            enrollment=cloud/"portfolio-slack-enrollment.json"
            enrollment.write_text(json.dumps({"workspace":sources.uw.WORKSPACE,"sources":[self.spec]}))
            enrollment.chmod(0o600)
            self.assertEqual(set(sources.host_readers(cloud)),{sources.uw.CHANNEL,self.spec["channel"]})
            self.assertEqual(read_key.call_args.args[0].name,"slack-portfolio-read-"+self.spec["channel"])
            enrollment.chmod(0o644)
            with self.assertRaises(ValueError):sources.host_readers(cloud)
            enrollment.unlink()
            enrollment.symlink_to(cloud/"outside")
            with self.assertRaises(OSError):sources.host_readers(cloud)

if __name__=="__main__":
    unittest.main()
