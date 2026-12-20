import unittest, tempfile, os, json, uuid, sqlite3
from pathlib import Path
from contextlib import closing
import raw
from merge_delta import merge,digest

class Shard(unittest.TestCase):
 def setUp(self):
    self.mask=os.umask(0o077); self.work=tempfile.TemporaryDirectory(dir='.')
    self.inp=Path(self.work.name)/'source';self.out=Path(self.work.name)/'target'
    self.lid=str(uuid.uuid4())
    self.stamp='2026-12-01T01:02:03Z'
    self.a=b'FAKE_CONTENT'
    self.cid=[str(uuid.uuid4()) for _ in range(2)]
    with closing(raw.Archive(self.out)) as a:
        a.add('lead',dict(id=self.lid),self.stamp)
        for cid,lead in zip(self.cid,(self.lid,None)):
            a.add('call',dict(id=cid,leadId=lead,startedAt=self.stamp),self.stamp)
 def tearDown(self):
    self.work.cleanup();os.umask(self.mask)
 def run_shard(self,kind='file',hash=None):
    return merge(self.inp/'evidence.sqlite',self.out/'evidence.sqlite',kind,hash)
 def files(self,lead=None):
    with closing(raw.Archive(self.inp)) as a:
        for rid in self.cid:
            a.add('file',dict(id=rid,size_bytes=len(self.a),created_at=self.stamp),self.stamp,lead_id=lead or self.lid,blob=self.a)
 def recordings(self,bad=False):
    with closing(raw.Archive(self.inp)) as a:
        for cid,lead in zip(self.cid,(self.lid,None)):
            at='2026-12-01T01:02:03+00:00' if lead or not bad else '2026-12-01T01:02:04Z'
            a.add('recording',dict(id=cid,leadId=lead,startedAt=at,size_bytes=len(self.a),sha256=raw.sha(self.a)),self.stamp,lead_id=lead,blob=self.a)
 def test_file(self):
    self.files(); self.assertEqual(self.run_shard(hash=digest(self.inp/'evidence.sqlite'))['added_bytes'],len(self.a))
    self.assertEqual(self.run_shard()['existing'],2)
    with closing(raw.Archive(self.out)) as a:
        self.assertEqual(a.verify()['file'],2)
        self.assertEqual(a.blob('file',self.cid[0],self.lid),self.a)
 def test_recordings(self):
    self.recordings()
    self.assertEqual(self.run_shard('recording')['unbound'],1)
    self.assertEqual(self.run_shard('recording')['existing'],2)
 def test_rollback(self):
    self.recordings(True)
    with self.assertRaises(ValueError):self.run_shard('recording')
    with closing(raw.Archive(self.out)) as a:
        self.assertNotIn('recording',a.verify())
        self.assertEqual(a.db.execute('select count(*) from objects').fetchone(),(0,))
 def test_invalid_lead(self):
    self.files(str(uuid.uuid4()))
    with self.assertRaises(ValueError):self.run_shard()
 def test_wrong_checksum(self):
    self.files()
    with self.assertRaises(ValueError):self.run_shard(hash='0'*64)
 def test_corrupt_copy(self):
    self.files()
    with closing(raw.Archive(self.inp)) as a:
        a.db.execute("UPDATE objects SET bytes=?",(self.a[::-1],))
    with self.assertRaises(ValueError):self.run_shard()
 def test_conflict(self):
    self.files()
    with closing(raw.Archive(self.out)) as a:
        a.add('file',dict(id=self.cid[1],size_bytes=len(self.a)),self.stamp,lead_id=self.lid,blob=self.a[::-1])
    with self.assertRaises(ValueError):self.run_shard()
    with closing(raw.Archive(self.out)) as a:
        self.assertEqual(a.verify()['file'],1)
        self.assertEqual(a.blob('file',self.cid[1],self.lid),self.a[::-1])

if __name__=='__main__':unittest.main()
