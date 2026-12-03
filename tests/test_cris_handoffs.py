import sys
import unittest
from pathlib import Path
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'deployment/oracle'))
from cris_handoffs import CRIS,seller_result,visit_candidates,visit_result,signed_file

class Handoffs(unittest.TestCase):
    def test_distinguishes_introduction_attempt_and_personal_text(self):
        board={'lead_id':'test','stage':'Welcome Call'}
        start='2026-12-01T18:00:00Z'
        profile={'lead':{'stage_entered_at':start,'contact_id':'seller'},'contact':{'id':'seller'},
                 'owners':{'transaction_coordinator':{'user_id':CRIS},'acquisitions':{'user_id':'rep'}}}
        base={'leadId':'test','contactId':'seller','status':'delivered','body':'Cris can be reached at our office','direction':'outbound','purpose':'manual','createdAt':'2026-12-01T18:04:00Z'}
        messages=[{**base,'sentBy':{'id':'rep'}},{**base,'sentBy':{'id':CRIS},'contactId':'agent'}]
        call={'leadId':'test','contactId':'seller','direction':'outbound','answeredByUserId':CRIS,'status':'no-answer','startedAt':start}
        rows={'leo_lead_files_list':{'files':[]},'leo_messages_list':{'messages':messages},'leo_calls_list':{'calls':[call]},'leo_notes_list':{'notes':[]}}
        fn=lambda: seller_result(lambda name,args:rows[name],board,profile,None)
        self.assertEqual(fn()['state'],'Text not recorded');self.assertTrue(fn()['intro']);self.assertTrue(fn()['attempt'])
        call.update(status='completed',answeredAt=start,durationSec=100,voicemail=False)
        self.assertEqual(fn()['state'],'Connected call only')
        messages.append({**base,'sentBy':{'id':CRIS}})
        self.assertEqual(fn()['state'],'Text delivered')
        for recorded in ({}, {'user_id':'different-coordinator'}):
            profile['owners']['transaction_coordinator']=recorded
            rows['leo_calls_list']['calls']=[]
            result=fn()
            self.assertEqual((result['owner'],result['state'],result['connected']),('Cris','Text delivered',None))
            self.assertEqual(result['personal'],base['createdAt'])
            self.assertEqual(profile['owners']['transaction_coordinator'],recorded)
        rows['leo_notes_list']['notes']=[{'body':'Hold off until the agent approves.'}]
        self.assertEqual(fn()['state'],'Check contact hold')
    def test_slack_route_accepts_only_evidenced_tim_owner_and_preserves_optional_silence(self):
        import json
        import sqlite3
        import tempfile
        from operations_dm import workflow_state
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'system'
            root.mkdir()
            dbpath=root.parent/'scheduler/.n8n/database.sqlite'
            dbpath.parent.mkdir(parents=True)
            with sqlite3.connect(dbpath) as db:
                db.execute('create table execution_entity (id integer,workflowId text,status text,stoppedAt text)')
            out=root/'exchange/out/signed-owner-desk.json'
            out.parent.mkdir(parents=True)
            def issues(actions):
                out.write_text(json.dumps({'files':[{'id':'case','address':'Practice','state':'Reviewed',
                                          'actions':actions,'timVisibility':'Documented issue Tim may elect to review.'}]}))
                items=workflow_state(root,datetime.now(timezone.utc))[0]
                return [issue['owner'] for key,issue in items.items() if key.startswith('desk:')]
            tim={'route':'Tim decision','action':'Take the lender negotiation.'}
            self.assertEqual(issues([tim]),[])
            self.assertEqual(issues([{'route':'Waiting on third party','owner':'Seller'}]),[])
            self.assertEqual(issues([{**tim,'timOptInVerified':True}]),['Tim'])

    def test_confirmed_visit_requires_time_and_native_showing(self):
        now=datetime(2026,12,1,12,tzinfo=timezone.utc);zone=ZoneInfo('America/New_York')
        base={'id':'a','title':'Buyer showing','startAt':'2026-12-02T20:00:00Z','status':'scheduled'}
        confirmed={**base,'id':'c','title':'Confirmed buyer showing'}
        visits,uncertain=visit_candidates([base,confirmed,{**confirmed,'status':'canceled'},{**confirmed,'notes':'not yet confirmed'}],[],zone,now)
        self.assertEqual((len(visits),uncertain),(1,1))
        at=visits[0][0]
        self.assertEqual(visit_result(at,[],zone,now),'Missing showing')
        native={'id':'s','showing_at':'2026-12-02T15:00','status':'approved'}
        self.assertEqual(visit_result(at,[native],zone,now),'Time recorded')
        self.assertEqual(visit_result(at,[native,{**native,'id':'new','replaces_id':'s','showing_at':'2026-12-02T14:00'}],zone,now),'Missing showing')
    def test_buyer_and_unsigned_documents_cannot_start_clock(self):
        for name in ['Buyer Purchase Agreement signed.pdf','Seller Purchase Agreement unsigned.pdf','PSA draft signed.pdf']:
            self.assertFalse(signed_file({'name':name}))
        self.assertTrue(signed_file({'name':'PSAFHB (Example), signed 2026-12-01.pdf'}))
