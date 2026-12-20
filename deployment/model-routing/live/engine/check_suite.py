import unittest,sys,json,hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from unittest.mock import patch
import auto,pick,feed,worker
class Check(unittest.TestCase):
 def test_scope(self):
  for req in ['send an email to the seller','fix the deal','use Astra and underwrite this','extract the terms [A1] see abc@example.com','extract prices [A1] 816-555-0100','extract names [A1] https://example.com/', 'check off the milestone','pull the asking price [A1] '+'X'*5900]:
   self.assertEqual(pick.choose(req),('hold','hold'))
 def test_strict(self):
  for raw in ['{"b":0}', '{"b":false}', '{"b":null,"b":null}', 'bad','{}']:
   self.assertFalse(worker.score(raw,dict(b=None))[0])
 def test_fallback(self):
  q='Extract the seller ask [A1] Seller states 70000.'
  for status,tries in [('ambiguous',1),('pending',1),('disabled',1),('provider_hold',1),('allowance_reserved',1),('invalid_response',2)]:
   with patch.object(auto,'call',return_value=({'status':status},None)) as m:
    self.assertEqual(auto.draft(q)['status'],'held')
    self.assertEqual(m.call_count,tries)
  bad='{"answer":"Seller asks 80000","proof":[{"id":"A1","quote":"80000"}],"missing":""}'
  good='{"answer":"Seller asks 70000","proof":[{"id":"A1","quote":"70000"}],"missing":""}'
  with patch.object(auto,'call',side_effect=[({'status':'received'},bad),({'status':'received'},good)]) as m:
   o=auto.draft(q)
   self.assertEqual([o['selected'],o['used'],o['status']],['read','work','draft_quotes_checked'])
   self.assertEqual(m.call_count,2)
 def test_ledger(self):
  q,e=feed.build(dict(oracle=dict(counts=dict(general_open_holds=3,missing_audio=0,file_queue_due=7)),n8n=dict(counts=dict(conflicts=0,pending_events=2))))
  self.assertIsNone(e['lost_file_count'])
  self.assertEqual(pick.choose(q),('extraction','read'))
 def test_keep_local(self):
  with patch.object(auto,'call',side_effect=AssertionError):
   self.assertEqual(auto.route("Check the backup status for today")['status'],'local_only')
   self.assertEqual(auto.draft("Review this title file with no attached documents.")['status'],'held')
if __name__=="__main__":unittest.main()
