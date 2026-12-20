from contextlib import closing
from pathlib import Path
import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID

if __package__:
    from . import checkpoint, collector, live_refresh, raw
else:
    import checkpoint, collector, live_refresh, raw

L,C,F,T=map(lambda i:str(UUID(int=i)),range(1,5))


class LiveTest(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.temp=Path(folder.name).resolve()
        root=self.root=self.temp/'archive'
        root.mkdir(mode=0o700)
        for d in ('cases','state','inbox/events','inbox/approved'):
            (root/d).mkdir(mode=0o700,parents=True)
        with closing(raw.Archive(root/'raw')) as a:
            a.add('lead',{'id':L,'contractPrice':123,'propertyLine1':'777 Sample Road'},raw.iso())
            a.add('file',{'id':F},raw.iso(),lead_id=L,blob=b'example')
        db=root/'raw'/'evidence.sqlite'
        (root/'manifest.json').write_bytes(raw.stable({'raw/evidence.sqlite':checkpoint.checksum(db)}))
        (root/'cases'/(L+'.json')).write_bytes(raw.stable({'lead_id':L}))
        self.origin=checkpoint.seed(root)
        (self.temp/'seed.sqlite').write_bytes(db.read_bytes())
        self.pages={name:{kind+'s':[],'next_cursor':None} for kind,(name,_) in collector.FEEDS.items()}
        self.pages.update(leo_leads_list=dict(leads=[dict(id=L)],next_cursor=None),
             leo_messages_list=dict(messages=[dict(id=T,leadId=L)],next_cursor=None),
             leo_lead_get=dict(lead_id=L,lead=dict(id=L,contactId=C,property_line1='777 Sample Road',contract_price=123),contact=dict(id=C)),
             leo_lead_files_list=dict(files=[]), leo_lead_showings_list=dict(showings=[]))
        pause=patch.object(collector,'sleep')
        pause.start();self.addCleanup(pause.stop)
        space=patch.object(live_refresh.shutil,'disk_usage')
        space.start().return_value.free=5*1024**3
        self.addCleanup(space.stop)

    def invoke(self,fail=False):
        def audio(archive,state,read,**kwargs):
            if fail: raise RuntimeError('do not echo')
            return {'pages':2,'missing_audio':3,'secret':'never print'}
        return live_refresh.run(self.root,lambda key,args:self.pages[key],audio)

    def test_shared_refresh_guard(self):
        import fcntl
        state=self.root/'state'
        with live_refresh.index_guard(state):
            with (state/'refresh.lock').open('rb') as other:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(other,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with (state/'refresh.lock').open('rb') as other:
            fcntl.flock(other,fcntl.LOCK_EX|fcntl.LOCK_NB)

    def test_retry_and_redaction(self):
        one=self.invoke(True)
        self.assertFalse(one['ok'])
        self.assertTrue(one['audio_failed'])
        self.assertEqual(one['general']['baselines'],6)
        self.assertNotIn('do not echo',str(one))
        report=self.invoke()
        self.assertTrue(report['ok'])
        self.assertNotIn('secret',str(report))
        self.assertEqual(report['general']['added'],0)
        with closing(raw.Archive(self.root/'raw')) as a:
            a.publish(self.temp/'index.sqlite')
        self.assertEqual(raw.Catalog(self.temp/'index.sqlite').records(L,'message')[0]['rid'],T)

    def test_hold_after_failed_feed(self):
        self.pages.pop('leo_leads_list')
        report=self.invoke()
        self.assertFalse(report['ok'])
        self.assertTrue(report['general_failed'])
        self.assertEqual(report['audio']['pages'],2)

    def test_reconstruct(self):
        self.invoke()
        with closing(raw.Archive(self.root/'raw')) as a:
            a.add('recording',{'id':C},raw.iso(),lead_id=L,blob=b'new')
            a.add('file',{'id':T},raw.iso(),lead_id=L,blob=b'example')
        layer=self.temp/'layer'
        checkpoint.pack(self.root,self.root/'inbox',self.origin,layer)
        output=self.temp/'restore'
        check=checkpoint.restore(layer,self.origin,full=self.temp/'seed.sqlite',out=output)
        self.assertEqual(check['new_objects'],1)
        self.assertTrue((output/'state'/'collector.sqlite').exists())
        with closing(raw.Archive(output/'raw')) as a:
            self.assertEqual(a.blob('file',T,L),b'example')
            self.assertEqual(a.blob('recording',C,L),b'new')
        with self.assertRaises(ValueError):
            checkpoint.restore(layer,dict(self.origin,objects=9))
        with sqlite3.connect(layer) as db:
            db.execute('UPDATE additions SET bytes=?',(b'changed',))
        with self.assertRaises(ValueError):
            checkpoint.restore(layer,self.origin)

if __name__=='__main__':unittest.main()
