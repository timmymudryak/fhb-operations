import unittest, tempfile, json, datetime as dt, sqlite3, concurrent.futures, hashlib, os
from pathlib import Path
import route as r

class TestRoute(unittest.TestCase):
    def setUp(self):
        self.avail=[v['model'] for v in r.LANES.values()]
        self.kw=dict(available=self.avail,remaining=10,reserve=2,guaranteed=True)
    def pick(self,task='extraction',q='routine',data='synthetic',n=200,**kw):
        return r.decision(task,q,data,n,**dict(self.kw,**kw))
    def test_surfaces(self):
        for s in ('oracle','codex','n8n'):
            for task,lane in r.P['tasks'].items():
                p=self.pick(task,surface=s)
                self.assertEqual(lane,p['lane'])
                self.assertEqual(0,p['provider_calls']+p['business_writes']+p['billed_usd'])
                self.assertEqual(p['eligible'],lane=='rules')
    def test_hold_actions(self):
        for x in ('update_crm','post','send','financial','grade_ppc','title_write'):
            self.assertIsNone(self.pick(x)['selection'])
        for x in ('raw','credentials','secret','private','contacts'):
            self.assertIsNone(self.pick(data=x)['selection'])
        self.assertIsNone(self.pick('monitor',data='private')['selection'])
    def test_ceiling_quality(self):
        self.assertEqual(self.pick(n=240001)['lane'],'work')
        self.assertEqual(self.pick(q='review')['lane'],'work')
        self.assertEqual(self.pick(q='critical')['lane'],'complex')
        self.assertIsNone(self.pick('complex_title',n=272001)['selection'])
        self.assertIsNone(self.pick('underwriting',n=300000,prior=dict(status='validation_failure',lane='work',attempts=1))['selection'])
        self.assertIsNone(self.pick(n=490000)['selection'])
    def test_limits(self):
        for kw in [dict(remaining=0),dict(reserve=0),dict(remaining=None),dict(remaining=True),dict(guaranteed=False),dict(available=())]:
            self.assertIsNone(self.pick(**kw)['selection'])
    def test_fallback(self):
        self.assertEqual(self.pick(available=self.avail[1:])['selection'],self.avail[1])
        self.assertIsNone(self.pick(available=self.avail[2:])['selection'])
        for state in ('validation_failure','unavailable'):
            self.assertEqual(self.pick(prior=dict(status=state,lane='read',attempts=1))['selection'],self.avail[1])
        self.assertEqual(self.pick('underwriting',prior=dict(status='validation_failure',lane='work',attempts=1))['selection'],self.avail[2])
        for state in ('timeout','quota','partial','exception','sent','rate_limited'):
            self.assertIsNone(self.pick(prior=dict(status=state,lane='read',attempts=1))['selection'])
        for attempts in (2,True,1.0,'1',None):
            self.assertIsNone(self.pick(prior=dict(status='validation_failure',lane='read',attempts=attempts))['selection'])
        self.assertIsNone(self.pick(prior=dict(status='unavailable',lane='work',attempts=1))['selection'])
        self.assertIsNone(self.pick('architecture',prior=dict(status='unavailable',lane='complex',attempts=1))['selection'])
    def fixture(self):
        now=dt.datetime.now(dt.timezone.utc)
        iso=lambda n:(now-dt.timedelta(seconds=n)).isoformat().replace('+00:00','Z')
        d=dict(started=iso(10),finished=iso(1),ok=True)
        q=dict(open_holds=0,added=27,blobs=2,held=0,deferred=0)
        return now,dict(d,execution='902',learning=dict(notes=7,procedures=2,events=2,verified_events=2,pending_events=0,conflicts=0,changed=0)),dict(d,general=q,audio=dict(q,missing_audio=1),file_queue_due=0)
    def test_shapes(self):
        now,n,o=self.fixture()
        native=dict(o,started=o['started'].replace('Z','+00:00'),finished=o['finished'].replace('Z','+00:00'))
        self.assertEqual(r.classify('oracle',native,now)[1],'holds_or_queue')
        self.assertEqual(r.classify('oracle',o,now)[1],'holds_or_queue')
        self.assertEqual(r.classify('n8n',n,now)[1],'unchanged')
        for k,v in [('execution','../oops'),('ok',1),('finished',o['started'][:-1]+'+04:00')]:
            with self.assertRaises(ValueError):r.classify('n8n',dict(n,**{k:v}),now)
        with self.assertRaises(ValueError):r.classify('oracle',dict(o,general_failed=True),now)
        with self.assertRaises(ValueError):r.classify('oracle',o,now+dt.timedelta(seconds=600))
        with self.assertRaises(ValueError):r.classify('n8n',n,now-dt.timedelta(seconds=2))
        for v in [False,-1,1.0,'1']:
            with self.assertRaises(ValueError):r.classify('n8n',dict(n,learning=dict(n['learning'],notes=v)),now)
    def test_minimal_receipt(self):
        now,n,o=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            db=root/'d'
            src=root/'src'
            note=root/'note'
            cfg=r.SOURCES['n8n']
            old=cfg['sha256']
            try:
                note.write_text(cfg['anchor']);cfg['sha256']=hashlib.sha256(note.read_bytes()).hexdigest()
                src.write_text(json.dumps(dict(n,extra='SHOULD_NOT_COPY')))
                def work(_):return r.observe('n8n',src,note,db,now)['result']
                with concurrent.futures.ThreadPoolExecutor(4) as pool:
                    results=list(pool.map(work,range(8)))
                self.assertEqual(results.count('replay_suppressed'),7)
                self.assertNotIn(b'SHOULD_NOT_COPY',db.read_bytes())
                src.write_text(json.dumps(n))
                with self.assertRaises(ValueError):work(0)
                src.write_text(json.dumps(dict(n,execution='901')))
                with self.assertRaises(ValueError):work(0)
                note.write_text('different')
                with self.assertRaises(ValueError):work(0)
                note.unlink();note.symlink_to(src)
                with self.assertRaises(OSError):work(0)
            finally:cfg['sha256']=old
    def test_bad_inputs(self):
        with self.assertRaises(ValueError):r.unique([('x',0),('x',1)])
        self.assertEqual(r.decision('extraction','routine','aggregate',0)['reason'],'model_availability_unverified')
        self.assertEqual(r.decision('monitor','routine','aggregate',0)['selection'],'local-rules')

if __name__=='__main__':unittest.main()
