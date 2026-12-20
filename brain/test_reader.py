"""Private owner only. Synthetic records, zero network or CRM access."""
import json, os, tempfile, unittest, uuid
from pathlib import Path
from datetime import datetime,timezone
if __package__:
    from . import raw,reader
else:
    import raw,reader

class Fake:
    def __init__(self,lid):
        self.lid=lid
    def search(self,task,limit):
        return [dict(title="Verified",key="one",body="Evidence before price.",as_of="2026-11-10T12:00:00Z",source="test",kind="playbook",status="verified")]
    def get(self,key,lid):
        if key=='case:'+self.lid and lid==self.lid:
            return dict(lead_id=lid,kind="deal",status="verified",title="Synthetic",key=key,
                        body="Reviewed case",source="test",as_of="2026-12-01T12:00:00Z",meta={"contract_price":"79000"})
class TestReader(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.lead,self.other=str(uuid.uuid4()),str(uuid.uuid4())
        self.where={'lookup':'12 Testing Road, Example, ZZ','task':'prepare a call'}
        self.archive=raw.Archive(root/'raw')
        self.addCleanup(self.archive.close)
        self.index=root/'public'/'index.sqlite'
        self.when="2026-10-30T00:00:00Z"
        for lid,city in ((self.lead,'Example'),(self.other,'Different')):
            row=dict(id=lid,propertyLine1='12 Testing Rd',propertyCity=city,propertyState='ZZ',contractPrice="79000")
            self.archive.add('lead',row,self.when)
        self.record=dict(id="one",leadId=self.lead,contactId="test",body='DO NOT EXPORT THIS DATA',
                 conversationId='one',fromE164='+12025550101',toE164='+12025550100',direction='inbound',
                 url='temporary',authorization='secret')
        self.archive.add('message',self.record,self.when)
        self.archive.publish(self.index)
        self.reader=reader.Reader(Fake(self.lead),raw.Catalog(self.index))
    def test_aliases_and_clipping(self):
        self.assertEqual(self.reader.call('deal_brief',self.where)['case']['text'],'Reviewed case')
        ambiguous=self.reader.call('deal_brief',dict(self.where,lookup='12 testing road'))
        self.assertEqual(ambiguous['status'],'ambiguous')
        for s in ('(202) 555-0101','202-555-0100','other name',self.other):
            self.assertNotIn('case',self.reader.call('deal_brief',dict(self.where,lookup=s)))
        self.assertEqual(self.reader.call('resolve_lead',{'lookup':'202-555-0101'})['matches'][0]['lead'],self.lead)
        data=self.index.read_bytes()
        for word in (b'DO NOT EXPORT',b'temporary',b'secret',b'2025550101'):
            self.assertNotIn(word,data)
        self.assertEqual(len(self.reader.call('find_records',{"lead_id":self.lead})['records']),2)
    def test_newer_terms_hold(self):
        self.archive.add('file',dict(id='later',leadId=self.lead),"2026-12-02T00:00:00Z")
        self.archive.publish(self.index)
        self.assertEqual(self.reader.call('deal_brief',self.where)['case_state'],'held_new_terms')
        self.assertNotIn('case',self.reader.call('deal_brief',self.where))
    def test_read_only_errors(self):
        def call(m,p):
            return reader.handle(self.reader,{"method":m,"jsonrpc":"2.0","id":0,"params":p})
        self.assertEqual(len(call("tools/list",{})['result']['tools']),4)
        self.assertTrue(all(t['annotations']['readOnlyHint'] for t in reader.TOOLS))
        for a in (dict(name="update",arguments={"password":"do not echo"}),dict(name="find_records",arguments={"lead_id":self.lead,"limit":True}),dict(name="deal_brief",arguments=dict(self.where,execute=True))):
            result=call("tools/call",a)['result']
            self.assertTrue(result['isError'])
            self.assertNotIn("do not echo",json.dumps(result))
    def test_replay_and_tamper(self):
        self.assertFalse(self.archive.add('message',self.record,self.when))
        self.assertTrue(self.archive.add('message',dict(self.record,status='delivered'),"2026-10-30T00:00:01Z"))
        self.assertEqual(self.archive.verify()['message'],1)
        self.assertEqual(self.archive.db.execute("SELECT count(*) FROM seen WHERE kind='message'").fetchone()[0],2)
        self.archive.db.execute("UPDATE seen SET content=x'01' WHERE kind='message'")
        with self.assertRaises(ValueError):self.archive.verify()
    def test_orphan_and_collision(self):
        with self.assertRaises(ValueError):self.archive.add('message',self.record,self.when,lead_id=self.other)
        self.archive.add('message',dict(self.record,leadId=None,id='unbound'),self.when)
        self.archive.publish(self.index)
        self.assertEqual(len(self.reader.call('find_records',{"lead_id":self.lead,"kind":"message"})['records']),1)
        self.assertEqual(self.archive.verify()['message'],2)
