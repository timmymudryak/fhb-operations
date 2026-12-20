"""Synthetic native envelopes. All network transports are mocked."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID

if __package__:
    from . import collector as c, raw
else:
    import collector as c, raw

L,C,F,T,B = [str(UUID(int=i)) for i in range(1,6)]

def file(fid=F):
    return dict(id=fid,size_bytes=3,
                url=f"https://{c.HOST}/tenants/{T}/leads/{L}/{fid}?X-Amz-Signature=test")


class TestCollector(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state=Path(temp.name)/"state"
        self.archive=raw.Archive(Path(temp.name)/"vault")
        self.addCleanup(self.archive.close)
        for n in ("sleep","build_opener"):
            p=patch.object(c,n)
            setattr(self,n,p.start())
            self.addCleanup(p.stop)
        self.response=self.build_opener.return_value.open.return_value.__enter__.return_value
        self.response.status=200
        self.response.geturl.return_value=file()["url"]
        self.response.headers={"Content-Length":"3"}
        self.response.read.return_value=b"abc"
        self.requests=[]
        self.pages={name:{kind+"s":[dict(id=T,lead_id=L)],"next_cursor":None}
                    for kind,(name,_) in c.FEEDS.items()}
        self.pages.update(
            leo_leads_list=dict(leads=[dict(id=L)],next_cursor=None),
            leo_messages_list=dict(messages=[dict(id=T,leadId=L,conversationId=F,logged=True,
                body="safe "+file()["url"],meta=dict(password="omit"))],next_cursor=None),
            leo_lead_get=dict(lead_id=L,lead=dict(id=L,contactId=C),contact=dict(id=C),stage="example"),
            leo_lead_files_list=dict(files=[file()]),
            leo_lead_showings_list=dict(showings=[dict(leadId=L,id=T)]))

    def read(self,name,args):
        self.requests.append((name,args))
        return self.pages[name]

    def batch(self,n=20):
        return c.collect(self.archive,self.state,self.read,max_pages=n)

    def test_native_rows_and_replay(self):
        result=self.batch()
        self.assertEqual(result["baselines"],6)
        self.assertEqual(result["open_holds"],0)
        self.assertEqual(self.archive.verify(),{k:1 for k in (*c.FEEDS,"contact","showing","file")})
        body=b" ".join(t[0] for t in self.archive.db.execute("SELECT content FROM seen"))
        self.assertIn(b'conversationId',body)
        self.assertIn(b'"stage":"example"',body)
        self.assertNotIn(b"X-Amz",body)
        self.assertNotIn(b"password",body)
        self.assertEqual(self.batch()["added"],0)
        self.assertEqual(self.build_opener.call_count,1)
        messages=[args for name,args in self.requests if name=="leo_messages_list"]
        self.assertTrue(all(x["include_logged"]=="true" for x in messages))
        self.assertIn("updated_since",messages[-1])
        self.assertFalse(any("call" in name for name,_ in self.requests))

    def test_wrong_property(self):
        self.pages["leo_lead_get"]["lead"]["id"]=B
        self.pages["leo_messages_list"]["messages"][0]["lead_id"]=B
        self.pages["leo_lead_showings_list"]["showings"][0]["leadId"]=B
        self.pages["leo_lead_files_list"]["files"][0]["lead_id"]=B
        self.assertEqual(self.batch()["open_holds"],4)
        self.assertFalse({"lead","message","file","showing","contact"} & set(self.archive.verify()))
        self.build_opener.assert_not_called()

    def test_explicitly_unassigned_text_is_private_and_replay_safe(self):
        rows = self.pages["leo_messages_list"]["messages"]
        rows.extend([dict(rows[0], id=B, leadId=None),
                     dict(id=C, lead_id=None, conversationId=F, body="unassigned"),
                     dict(id=F, lead_id=None, leadId=None, conversationId=F)])
        self.assertEqual(self.batch()["open_holds"], 3)
        self.assertEqual(self.batch()["added"], 0)
        def archived():
            return self.archive.db.execute(
                "SELECT rid,lead,content FROM seen WHERE kind='message' AND lead='' ORDER BY rid"
            ).fetchall()
        originals = archived()
        self.assertEqual([r[0] for r in originals], sorted((B,C,F)))
        self.assertEqual(json.loads(originals[-1][2])["body"], "safe [link omitted]")
        self.assertNotIn(b"password", originals[-1][2])
        projection = self.state / "locator.sqlite"
        self.archive.publish(projection)
        self.assertEqual([r["rid"] for r in raw.Catalog(projection).records(L, "message")], [T])
        rows[1]["leadId"] = L
        self.assertEqual(self.batch()["open_holds"], 2)
        self.assertEqual(archived(), originals)
        self.archive.publish(projection)
        self.assertEqual({r["rid"] for r in raw.Catalog(projection).records(L, "message")}, {T,B})

    def test_bad_message_identity_is_not_an_unassigned_text(self):
        self.pages["leo_messages_list"]["messages"] = [
            dict(id=B), dict(id=C, lead_id=""), dict(id=T, leadId=None, lead_id=L),
            dict(id="invalid", lead_id=None), dict(id=F, leadId="malformed")]
        self.assertEqual(self.batch()["open_holds"], 5)
        self.assertNotIn("message", self.archive.verify())

    def test_failed_page_replays(self):
        self.batch(1)
        with patch.object(self.archive,"add",side_effect=ValueError("example secret")):
            with self.assertRaisesRegex(RuntimeError,"interrupted in message") as err:
                self.batch(1)
        self.assertNotIn("secret",str(err.exception))
        self.assertEqual(self.batch()["open_holds"],0)
        self.assertEqual(self.archive.verify()["message"],1)

    def test_cursor_resume(self):
        self.pages["leo_leads_list"]["next_cursor"]="second"
        self.batch(1)
        self.pages["leo_leads_list"]["next_cursor"]=None
        self.batch()
        self.assertIn("second",[args.get("cursor") for _,args in self.requests])

    def test_scope_size_and_redirects(self):
        proposed=file()["url"]
        for url in (proposed.replace(c.HOST,"other.example"), proposed.replace(L,C),
                    proposed.replace(F,T),proposed.replace("https:", "http:"),"/relative",
                    proposed.replace(c.HOST,"user@"+c.HOST),proposed+"#fragment"):
            with self.assertRaises(ValueError):
                c.download(L,dict(file(),url=url))
        for size in (0,-1,c.MAX_BLOB+1,True,None):
            with self.assertRaises(ValueError):
                c.download(L,dict(file(),size_bytes=size))
        self.build_opener.assert_not_called()
        self.assertIsNone(c.NoRedirect().redirect_request())
        self.response.status=302
        self.assertEqual(self.batch()["open_holds"],1)
        self.assertFalse(self.archive.has_blob("file",F))

    def test_file_budget_resume(self):
        self.pages["leo_lead_files_list"]["files"].append(file(B))
        with patch.object(c,"MAX_GETS",1):
            result=self.batch()
        self.assertEqual((result["blobs"],result["deferred"]),(1,1))
        with sqlite3.connect(self.state/"collector.sqlite") as db:
            db.execute("UPDATE queue SET due='' WHERE kind='file'")
        self.response.geturl.return_value=file(B)["url"]
        self.assertEqual(self.batch()["blobs"],1)
        self.assertTrue(self.archive.has_blob("file",B))
        self.assertEqual(self.build_opener.call_count,2)


if __name__=="__main__":
    unittest.main()
