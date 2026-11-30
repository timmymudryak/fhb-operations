import json
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import UUID

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"outputs/FHB Operations Studio/engine"))
from deal_evidence import fingerprint
from linked_correspondence import apply_links, FEED


class LinkedCorrespondence(unittest.TestCase):
    def setUp(self):
        self.target,self.source,self.contact,self.conversation,self.anchor,self.counterpart,self.reply=[str(UUID(int=n)) for n in range(1,8)]
        self.at="2026-11-29T14:00:00Z"
        self.path=tempfile.TemporaryDirectory()
        self.addCleanup(self.path.cleanup)
        self.config=Path(self.path.name)/"links.json"
        self.config.write_text(json.dumps({"schema":1,"links":[{
            "target":self.target,"source":self.source,"contact":self.contact,"conversation":self.conversation,
            "since":self.at,"targetSince":self.at,"anchor":self.anchor,"counterpart":self.counterpart,
            "anchorBodyHash":fingerprint("The offer concerns the other property.")}]}))
        def entry(k,lead,body):
            return {"id":k,"leadId":lead,"contactId":self.contact,"conversationId":self.conversation,"direction":"inbound","createdAt":self.at,"body":body}
        self.first=entry(self.anchor,self.source,"The offer concerns the other property.")
        self.target_row=entry(self.counterpart,self.target,"Previous contact about this house.")
        self.last=entry(self.reply,self.source,"Is there a decision?")
        self.messages=[self.target_row,self.first,self.last]

    def read(self):
        def fetch(name,args):
            self.assertEqual(name,"leo_messages_list")
            return {"messages":[r for r in self.messages if not args.get("lead_id") or r["leadId"]==args["lead_id"]]}
        data={self.target:{"complete":True,"feeds":{},"record_index":{}},"other":{"complete":True,"feeds":{}}}
        facts={self.target:{}}
        apply_links(fetch,self.config,facts,data)
        self.assertEqual(data["other"],{"complete":True,"feeds":{}})
        return facts,data

    def test_reply_invalidates_only_the_linked_target_and_keeps_provenance(self):
        facts,first=self.read()
        self.assertEqual({r["id"] for r in facts[self.target][FEED]},{self.anchor,self.reply})
        self.assertTrue(all(r["leadId"]==self.source for r in facts[self.target][FEED]))
        self.last["body"]="The deadline was extended."
        _,second=self.read()
        self.assertNotEqual(first[self.target]["fingerprint"],second[self.target]["fingerprint"])

    def test_excludes_third_property_and_requires_manual_attribution(self):
        from case_drafting import make_packet
        from signed_operator import choices
        unrelated={**self.last,"id":str(UUID(int=24)),"leadId":str(UUID(int=25))}
        self.messages.append(unrelated)
        facts,_=self.read()
        rows=facts[self.target]
        rows["deal"]={"id":self.target,"stage":"Under Contract"}
        self.assertNotIn(unrelated["id"],{r["id"] for r in rows[FEED]})
        packet=make_packet(self.target,rows,{},[],"Review","sample")
        self.assertFalse(any(s["kind"].startswith(FEED) for s in packet["sources"]))
        matching=[s for s in choices(self.target,rows,{},[]) if s["type"]==FEED]
        self.assertEqual(len(matching),2)
        self.assertTrue(all(s["sourceLeadId"]==self.source and s["excerpt"] for s in matching))

    def test_missing_counterpart_or_edited_anchor_reopens_review(self):
        self.first["body"]="This concerns a different property."
        facts,data=self.read()
        self.assertFalse(data[self.target]["complete"])
        self.assertNotIn(self.target,facts)
        self.messages=[self.first]
        _,data=self.read()
        self.assertIn("target property's conversation",data[self.target]["reason"])
