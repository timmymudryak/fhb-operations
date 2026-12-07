import copy
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deployment/oracle"))
from portfolio_slack_fields import evaluate, UW_CHANNEL

NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)
ROOT = "1787000000.000001"
ADDRESS = "24 Garden Rd Unit B, Testville, NC 28000"
AUTHOR = "U0AEB0ATT89"


def profile():
    return {"lead_id": "id", "property_address": ADDRESS, "contact": {"id":"c"},
            "phones":[{"e164":"+17045550111"}],
            "lead":{"id":"id","contact_id":"c","property_line1":"24 Garden Road","property_unit":"B",
                    "property_city":"Testville","property_state":"NC","list_price":None,"asking_price":None,
                    "offer_amount":None,"arv":None,"novation_mao":None,"mao":None,"rehab_costs":None,
                    "property_beds":None,"property_baths":None,"property_sqft":None,"property_year_built":None}}


def thread(*bodies):
    return {"lead_id":"id","contact_id":"c","phone":"+17045550111","address":ADDRESS,"channel":UW_CHANNEL,"thread_ts":ROOT,
            "messages":[{"ts":f"1787000000.{i:06}","text":text,"user":AUTHOR}
                        for i,text in enumerate((ADDRESS,*bodies),1)]}


class PortfolioEvidence(unittest.TestCase):
    def test_distinguishes_three_prices_and_provenance(self):
        original = thread("Seller is asking $310k.", "We listed the property on MLS at $299,900",
                          "I offered the seller $250,000")
        r=evaluate(profile(),[original],NOW)
        self.assertEqual({c["field"]:c["value"] for c in r["candidates"]},{"asking_price":310000,"list_price":299900})
        self.assertEqual(r["offers"][0]["value"],250000)
        self.assertIsNone(r["offers"][0]["delivery_date"])
        self.assertEqual(r["offers"][0]["reported_at"],"2026-08-17T20:53:20.000004+00:00")
        for c in [*r['candidates'],*r['offers']]:
            src=c["sources"][0]
            self.assertEqual((src["thread_ts"],src["author"]),(ROOT,AUTHOR))
            self.assertTrue(src['url'].endswith(src['ts'].replace('.','')))
        self.assertEqual(evaluate(profile(),[original,original],NOW),r)

    def test_qualification_and_conflicting_prices_hold(self):
        r=evaluate(profile(),[thread("Asking $300k", "Seller countered at $310k", "List it for 299k",
            "We should offer $250k", "A buyer offered the seller $290,000")],NOW)
        self.assertFalse(r['candidates'])
        self.assertFalse(r['offers'])
        self.assertEqual({h["field"] for h in r["holds"]},{"asking_price","list_price","offer_amount"})
        r=evaluate(profile(),[thread("Asking $300k","Asking $315k")],NOW)
        self.assertEqual(r['holds'][0]['evidence_values'],[300000,315000])

    def test_preserve_populated_and_protected_aliases(self):
        for val in [False,0,290000]:
            p=profile();p['lead']['asking_price']=val;p['lead']['property_edits']={'listPrice':val}
            r=evaluate(p,[thread("Asking $300k","Published list price: $320,000")],NOW)
            self.assertEqual(r['candidates'],[])
            self.assertEqual({h['field'] for h in r['holds']},{'asking_price','list_price'})

    def test_structured_facts_and_internal_limits(self):
        r=evaluate(profile(),[thread("3/2.5\n1,750 sqft\nBuilt in 1967\nARV: $325k\nCash MAO: $200k\nNovation MAO: $250k")],NOW)
        self.assertEqual({c["field"]:c["value"] for c in r['candidates']},
           {"property_beds":3,"property_baths":2.5,"property_sqft":1750,"property_year_built":1967,
            "arv":325000,"mao":200000,"novation_mao":250000})

    def test_protect_thread_context(self):
        for suffix in ("Wrong thread, sorry", "Here is the comp at 122 Oak St."):
            r=evaluate(profile(),[thread("Asking $300k",suffix)],NOW)
            self.assertFalse(r["candidates"])
        for text in ("It is listed at $299,900?", "If we go public:\nMLS list price: $200k",
                     "list for 189k", "List price: 160k-180k", "Seller is asking $200k net"):
            self.assertFalse(evaluate(profile(),[thread(text)],NOW)['candidates'])
        for txt in ("We offered the seller $200k?", "FHB offered $200k", "We sent an offer for $200k to the buyer",
                    "We never offered the seller $210k", "I offered the seller $215k for the other property"):
            self.assertFalse(evaluate(profile(),[thread(txt)],NOW)['offers'])

    def test_party_unit_and_authorship(self):
        t=thread("Seller is asking $300k"); ref=copy.deepcopy(t)
        for key,value in [('lead_id','other'),('contact_id','other'),('phone','+17045550444'),('channel','D123')]:
            t=copy.deepcopy(ref);t[key]=value
            self.assertFalse(evaluate(profile(),[t],NOW)['candidates'])
        t=copy.deepcopy(ref);t['messages'][0]['text']=ADDRESS.replace('Unit B','Unit C')
        self.assertFalse(evaluate(profile(),[t],NOW)['candidates'])
        for field,value in [('edited',{'user':AUTHOR}),('subtype','bot_message'),('user','UANOTHER')]:
            t=copy.deepcopy(ref);t['messages'][1][field]=value
            self.assertFalse(evaluate(profile(),[t],NOW)['candidates'])

    def test_acquisition_call_report_requires_same_day_same_speaker_and_seller_context(self):
        text = "made the offer at $250k , but she wanted to talk to her husband first and foremost"
        t = thread("<@U0AEB0ATT89> on the line", "asking $330k", "I'd want to list at 299k", text)
        r = evaluate(profile(), [t], NOW)
        self.assertEqual([o['value'] for o in r['offers']], [250000])
        self.assertEqual(len(r['offers'][0]['sources'][0]['seller_call_sources']), 2)
        self.assertNotIn('list_price', [c['field'] for c in r['candidates']])
        t['messages'][2]['user'] = 'U09KEPCUTB3'
        self.assertFalse(evaluate(profile(), [t], NOW)['offers'])
        for phrase in [text, 'I offered her $250k']:
            self.assertFalse(evaluate(profile(), [thread(phrase)], NOW)['offers'])

    def test_seller_report_and_official_payoff_are_distinct(self):
        p=profile()
        p['additional_details']=[{'key':key,'value':None} for key in ['reason_for_selling','property_condition','mortgage']]
        t=thread("Seller-reported mortgage balance: $120k",
                 "Seller-reported property condition: the roof leaks",
                 "Seller's reason for selling: downsizing")
        values={r['field']:r['value'] for r in evaluate(p,[t],NOW)['candidates']}
        self.assertEqual(set(values),{'custom_fields.mortgage','custom_fields.property_condition','custom_fields.reason_for_selling'})
        self.assertIn('$120,000',values['custom_fields.mortgage'])
        self.assertIn('2026-08-17',values['custom_fields.mortgage'])
        p['additional_details'][2]['value']=False
        self.assertNotIn('custom_fields.mortgage',[r['field'] for r in evaluate(p,[t],NOW)['candidates']])
        self.assertFalse(evaluate(p,[thread('Official payoff: $120,000')],NOW)['candidates'])

    def test_prior_question_resolved_later_change_held(self):
        a = "Seller is asking $300k"
        self.assertEqual(evaluate(profile(), [thread("What is the asking?",a)], NOW)['candidates'][0]['value'],300000)
        self.assertFalse(evaluate(profile(), [thread(a,"What is the asking?")], NOW)['candidates'])
        self.assertFalse(evaluate(profile(), [thread("Asking about $400k",a)], NOW)['candidates'])
        self.assertFalse(evaluate(profile(), [thread("I offered the seller $200k","We didn't actually send it")], NOW)['offers'])

    def test_generic_asking_and_shorthand_are_underwriting_only(self):
        t=thread("Asking $330k","3/2","1750 sqft")
        t["channel"]="COTHER"
        result=evaluate(profile(), [t], NOW, allowed_channels={"COTHER"})
        self.assertFalse(result["candidates"])
        t=thread("3/2")
        self.assertFalse(evaluate(profile(),[t],NOW)["candidates"])

    def test_time_date_and_cross_channel_qualification(self):
        t=thread("On 2026-01-15, we sent an offer for $125k to the seller")
        t.update(channel='COTHER',parent=t.pop('thread_ts'),records=t.pop('messages'))
        for msg in t['records']:
            msg.update(body=msg.pop('text'),author="Tim <email@example.com> ("+msg.pop('user')+")")
        self.assertEqual(evaluate(profile(),[t],NOW)['offers'],[])
        r=evaluate(profile(),[t],NOW,allowed_channels=['COTHER'])
        self.assertEqual(r['offers'][0]['delivery_date'],'2026-01-15')
        t['records'][1]['body']='On 2026-09-10, we sent an offer for $125k to the seller'
        self.assertFalse(evaluate(profile(),[t],NOW,allowed_channels=['COTHER'])['offers'])

    def test_reported_offer_is_evidence_even_if_native_already_populated(self):
        p=profile();p['lead']['offer_amount']=250000
        r=evaluate(p,[thread('FHB delivered the owner an offer of $180,000')],NOW)
        self.assertFalse(r['candidates']);self.assertEqual(r['offers'][0]['value'],180000)

    def test_changed_or_partial_thread_is_never_a_write_source(self):
        t=thread('Asking $300k');t['messages'][1]['thread_ts']='1787000000.000099'
        self.assertFalse(evaluate(profile(),[t],NOW)['candidates'])
        t=thread('Asking $300k');changed=copy.deepcopy(t);changed['messages'][1]['text']='Asking $310k'
        r=evaluate(profile(),[t,changed],NOW)
        self.assertFalse(r['candidates']);self.assertTrue(r['holds'])


if __name__ == '__main__':
    unittest.main()
