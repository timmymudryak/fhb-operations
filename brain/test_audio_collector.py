"""Synthetic tests for bounded Leo audio ingestion. No network needed."""
import email.message
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID

if __package__:
    from . import audio_collector as a, raw
else:
    import audio_collector as a, raw

L,C,T,D=[str(UUID(int=i)) for i in range(1,5)]
B=b"\xff\xf3\x40\xc4"+b"\x00"*128


def row(rid=C,lead_id=L):
    return dict(id=rid,leadId=lead_id,startedAt="2026-12-12T01:00:00.000Z",
        hasRecording=True,direction="inbound",recordingDurationSec=1,
        recordingUrl=f"https://{a.collector.HOST}/tenants/{T}/calls/{rid}/RE{'a'*32}.mp3"
                    f"?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Signature={'0'*64}")


class TestAudio(unittest.TestCase):
    def setUp(self):
        self.root=tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.state=Path(self.root.name)/"state"
        self.arc=raw.Archive(Path(self.root.name)/"raw")
        self.addCleanup(self.arc.close)
        self.requests=[]
        self.pages=[dict(calls=[row()],next_cursor=None)]
        for key in ("build_opener","sleep"):
            p=patch.object(a,key)
            setattr(self,key,p.start())
            self.addCleanup(p.stop)
        opener=self.build_opener.return_value
        self.res=opener.open.return_value.__enter__.return_value
        self.res.status=200
        self.res.headers=email.message.Message()
        self.res.headers["Content-Length"]=str(len(B))
        self.res.headers["Content-Type"]="audio/mpeg"
        self.res.read.return_value=B
        self.res.geturl.side_effect=lambda:opener.open.call_args.args[0].full_url

    def read(self,tool,args):
        self.requests.append((tool,args))
        return self.pages[0]

    def tick(self,pages=2,blobs=8):
        return a.collect_audio(self.arc,self.state,self.read,max_pages=pages,max_blobs=blobs)

    def test_replay_and_sanitized_metadata(self):
        first=self.tick()
        self.assertEqual((first['added'],first['blobs'],first["missing_audio"]),(2,1,0))
        self.assertEqual(self.tick()['added'],0)
        self.assertEqual(self.build_opener.call_count,1)
        self.assertTrue(all(tool=="leo_calls_list" and args['include']=='transcript'
                            for tool,args in self.requests))
        self.assertEqual(self.arc.blob("recording",C,L),B)
        self.assertEqual(self.arc.verify(),dict(call=1,recording=1))
        self.assertNotIn(b"X-Amz-",b"".join(r[0] for r in self.arc.db.execute("select content from seen")))
        self.assertEqual(self.build_opener.return_value.open.call_args.args[0].headers,{})

    def test_hold_invalid_identity(self):
        self.pages[0]["calls"]=[dict(row(),lead_id=T),dict(row(),id="no")]
        self.assertEqual(self.tick()['open_holds'],2)
        self.assertEqual(self.arc.verify(),{})
        self.assertFalse(self.build_opener.called)

    def test_unknown_lead_not_inferred(self):
        self.pages[0]["calls"]=[row(lead_id=None)]
        self.assertEqual(self.tick()['blobs'],1)
        self.assertEqual(self.arc.blob("recording",C,None),B)
        self.assertRaises(KeyError,self.arc.blob,"recording",C,L)

    def test_conflicting_property_or_time(self):
        self.arc.add("call",row(lead_id=T),raw.iso())
        self.assertEqual(self.tick()['open_holds'],1)
        self.assertFalse(self.build_opener.called)
        self.assertEqual(self.arc.verify(),dict(call=1))

    def test_missing_copy_later_ready(self):
        self.pages[0]["calls"]=[dict(row(),recordingUrl=None)]
        s=self.tick()
        self.assertEqual((s['blobs'],s['missing_audio'],s['open_holds']),(0,1,1))
        with sqlite3.connect(self.state/'audio.sqlite') as db:
            db.execute("UPDATE audio_holds SET retry_after=''")
        self.pages[0]["calls"]=[row()]
        s=self.tick()
        self.assertEqual((s['blobs'],s['missing_audio'],s['open_holds']),(1,0,0))

    def test_limited_budget_preserves_page(self):
        self.pages[0]["calls"]=[row(),row(rid=D)]
        first=self.tick(pages=1,blobs=1)
        self.assertEqual((first['blobs'],first['deferred']),(1,1))
        self.assertFalse(self.arc.db.execute('SELECT * FROM checks').fetchall())
        self.assertEqual(self.tick(pages=1,blobs=1)['blobs'],1)
        self.assertEqual(self.tick(pages=2)['added'],0)
        self.assertEqual(self.arc.verify(),dict(call=2,recording=2))
        self.assertEqual(self.arc.db.execute("select count(*) from objects").fetchone()[0],1)

    def test_no_recording_and_previous_transcript(self):
        base=dict(row(),hasRecording=False,recordingUrl=None)
        self.arc.add("call",dict(base,transcript="Prior evidence"),raw.iso())
        self.pages[0]["calls"]=[base]
        self.assertEqual(self.tick()['blobs'],0)
        self.assertFalse(self.build_opener.called)
        doc=json.loads(self.arc.db.execute("select content from latest").fetchone()[0])
        self.assertEqual(doc['transcript'],"Prior evidence")

    def test_forbid_unsafe_origin_and_different_id(self):
        link=row()['recordingUrl']
        for url in (link.replace(C,D),link.replace('https','http'),link+'#frag',
                    link.replace(a.collector.HOST,'example.com'),link.split('?')[0],link+'\n'):
            self.assertRaises(ValueError,a.fetch_audio,dict(row(),recordingUrl=url))
        self.assertFalse(self.build_opener.called)

    def test_forbid_partial_or_non_audio(self):
        for value in (B[:3],b'<html>'+B[6:]):
            self.res.read.return_value=value
            self.assertRaises(ValueError,a.fetch_audio,row())
        self.res.status=302
        self.assertRaises(ValueError,a.fetch_audio,row())

    def test_no_secret_exception_or_cursor_skip(self):
        self.pages[0]['next_cursor']='abc'
        self.tick(pages=2)
        with self.assertRaisesRegex(RuntimeError,"cursor retained"):
            self.tick(pages=1)
        self.assertEqual(self.requests[-1][1]['cursor'],'abc')
        self.assertFalse(self.arc.db.execute('SELECT * FROM checks').fetchall())
        self.pages[0]['next_cursor']=None
        self.assertEqual(self.tick()['complete_traversals'],1)
        self.assertEqual(self.tick()['open_holds'],0)

    def test_no_checkpoint_from_disjoint_recent_page(self):
        self.tick(pages=1)
        self.assertFalse(self.arc.db.execute('SELECT * FROM checks').fetchall())
        self.tick(pages=1)
        self.assertTrue(self.arc.db.execute('SELECT * FROM checks').fetchall())

    def test_no_state_symlinks(self):
        self.state.mkdir(mode=0o700)
        (self.state/'audio.sqlite').symlink_to(self.state/'bad')
        with self.assertRaises(OSError):
            self.tick()
        self.assertFalse((self.state/'bad').exists())
