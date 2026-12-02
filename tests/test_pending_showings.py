import copy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"deployment/oracle"))
from pending_showings import maintain

def uid(n):
    return str(uuid.UUID(int=n))
def iso(h, m):
    return datetime(2026,12,2,h,m,tzinfo=timezone.utc).isoformat()

class Feed:
    def __init__(self):
        self.lid, self.seller, self.agent, self.tc = [uid(n) for n in range(1,5)]
        self.office, self.seller_phone, self.agent_phone = "+12025550101","+12025550102","+12025550103"
        self.address = "90 Maple Rd, Example, GA 30000"
        self.now = datetime.fromisoformat(iso(21,25))
        self.profile = {"lead_id":self.lid,"property_address":self.address,"board":{"slug":"transaction"},"stage":{"category":"active"},
                        "contact":{"id":self.seller,"contact_type":"seller","first_name":"Jo"},"phones":[{"e164":self.seller_phone,"is_primary":True}],
                        "lead":{"id":self.lid,"contact_id":self.seller,"tc_assigned_to":self.tc,"property_line1":"90 Maple Rd","property_state":"GA"},
                        "owners":{"transaction_coordinator":{"user_id":self.tc}},"related_contacts":[{"contact_id":self.agent,"role":"realtor","full_name":"Ann Doe"}]}
        self.board = {"deals":[{"lead_id":self.lid,"address":self.address,"stuck":False}]}
        self.agent_record = {"id":self.agent,"fullName":"Ann Doe","phones":[{"e164":self.agent_phone}],"contactType":"realtor"}
        self.msgs = [self.msg(10,self.agent,"inbound",iso(20,57),"Have someone asking to see maple rd friday at 12:45."),
                     self.msg(11,self.agent,"outbound",iso(21,19),"Okay checking, what type of buyer are they?"),
                     self.msg(12,self.seller,"outbound",iso(21,20),"Hey Jo, we have a walkthrough request for Friday at 12:45 PM. Can you confirm?")]
        self.rows, self.notes, self.appts, self.calls, self.tasks = [], [], [], [], []
        self.files = {}
        self.created = self.updated = 0
        self.drop_create = self.drop_patch = self.timeout_before_create = False
        self.foreign = []
    def msg(self,i,c,d,at,body):
        phone=self.agent_phone if c==self.agent else self.seller_phone
        f,t=(phone,self.office) if d=="inbound" else (self.office,phone)
        return {"id":uid(i),"leadId":self.lid,"contactId":c,"conversationId":uid(50 if c==self.agent else 51),
                "direction":d,"createdAt":at,"body":body,"status":"received" if d=="inbound" else "delivered",
                "sentBy":{"id":self.tc,"name":"Ted Coordinator"} if d=="outbound" else None,"purpose":"manual","logged":False,"isReaction":False,"isOptOut":False,
                "fromE164":f,"toE164":t,"media":[]}
    def reply(self,body="Yes",i=13,minute=23):
        self.msgs.append(self.msg(i,self.seller,"inbound",iso(21,minute),body))
    def get(self,tool,args):
        if tool=="leo_lead_get": return copy.deepcopy(self.profile)
        if tool=="leo_contact_get": return {"contact":copy.deepcopy(self.agent_record)}
        if tool=="leo_lead_showings_list":return {"showings":copy.deepcopy(self.rows)}
        if tool=="leo_messages_list":
            rr=self.msgs+self.foreign
            return {"messages":copy.deepcopy([r for r in rr if
                ("contact_id" not in args or r["contactId"]==args["contact_id"]) and
                ("lead_id" not in args or r["leadId"]==args["lead_id"]) and
                ("direction" not in args or r["direction"]==args["direction"]) and
                r["createdAt"] >= (args.get("since") or args.get("updated_since") or "")])}
        field=tool.removeprefix("leo_").removesuffix("_list")
        return {field:copy.deepcopy({"notes":self.notes,"appointments":self.appts,"calls":self.calls,"tasks":self.tasks}[field])}
    def row(self,body):
        return {"id":uid(200),"lead_id":self.lid,**body,"source":"api","created_by":None,"created_at":self.now.isoformat(),
                "proposed_by_us":False,"replaces_id":None,"platform":None,"answered_at":None,"answer_source":None,"answered_by":None,"notes":[]}
    def create(self,lid,body):
        self.created+=1
        if self.timeout_before_create:raise TimeoutError()
        self.rows.append(self.row(body))
        if self.drop_create:raise TimeoutError()
        return {"ok":True,"created":True,"lead_id":lid,"showing_id":self.rows[-1]["id"]}
    def update(self,lid,sid,body):
        self.updated+=1
        assert set(body)=={"status"}
        assert self.rows[0]["id"] == sid and self.rows[0]["lead_id"] == lid
        self.rows[0].update(**body,answered_at=self.now.isoformat(),answer_source="api")
        if self.drop_patch:raise TimeoutError()
    def run(self):
        with TemporaryDirectory() as tmp:
            return maintain(Path(tmp),self.get,self.board,self.now,
                            lambda p,d:copy.deepcopy(self.files.get(p.name,d)),lambda p,d:self.files.update({p.name:copy.deepcopy(d)}),
                            clock=lambda:self.now,create=self.create,update=self.update)
    def seed(self):
        note="Prior verified showing. Leo texts "+uid(10)+" and "+uid(12)+"."
        r=self.row({"note":note,"status":"requested","showing_at":"2026-12-04T12:45"})
        self.rows=[r]
        self.files["pending-showings-seed.json"]={self.lid:{"agent_source":uid(10),"request_source":uid(12),"row":copy.deepcopy(r),"original":copy.deepcopy(self.msgs)}}
    def saved(self):
        return self.files["pending-showings.json"]["requests"][uid(12)]

class Pending(unittest.TestCase):
    def test_create_retry_and_new_explicit_answer(self):
        f=Feed()
        self.assertEqual(f.run()["awaiting_seller"],1)
        self.assertEqual(f.run()["awaiting_seller"],1)
        self.assertEqual(f.created,1);self.assertEqual(f.updated,0)
        f.reply()
        self.assertEqual(f.run()["answers_verified"],1)
        self.assertEqual((f.run()["answers_verified"],f.created,f.updated),(1,1,1))
        e=f.saved()
        self.assertEqual(e["history"][-1]["reply"]["row"]["id"],uid(13))
        self.assertEqual(e["history"][-1]["before"][0]["status"],"requested")
        self.assertEqual(e["history"][-1]["after"][0]["status"],"approved")
        self.assertEqual(e["history"][-1]["after"][0]["note"],e["history"][-1]["before"][0]["note"])
    def test_seeded_request_uses_original_id_sources_and_preserves_note(self):
        f=Feed();f.seed()
        f.msgs[2]["body"]=f.msgs[2]["body"].replace("Hey Jo","Hey Joe")
        self.assertEqual((f.run()["awaiting_seller"],f.run()["awaiting_seller"],f.created,f.updated),(1,1,0,0))
        f.reply("No, that doesn't work")
        f.run()
        self.assertEqual((f.created,f.updated,f.saved()["baseline"]["status"]),(0,1,"declined"))
    def test_reply_already_arrived(self):
        f=Feed();f.reply()
        self.assertEqual((f.run()["answers_verified"],f.created,f.updated),(1,1,1))
    def test_unknown_create_and_patch_recover_by_readback_only(self):
        f=Feed();f.drop_create=True
        self.assertEqual(f.run()["unverified_writes"],1)
        self.assertEqual((f.run()["awaiting_seller"],f.created),(1,1))
        f.reply();f.drop_patch=True
        self.assertEqual(f.run()["unverified_writes"],1)
        self.assertEqual((f.run()["answers_verified"],f.updated),(1,1))
    def test_unknown_create_never_reposted_if_server_outcome_unknown(self):
        f=Feed();f.timeout_before_create=True;f.run();f.run()
        self.assertEqual((f.created,len(f.rows),f.saved()["state"]),(1,0,"Write awaiting readback"))
    def test_explicit_buyer_does_not_need_an_extra_relay(self):
        f=Feed();f.msgs.pop(1);f.msgs[0]["body"]="I have a buyer asking to tour 90 Maple Road Friday at 12:45 PM."
        self.assertEqual((f.run()["awaiting_seller"],f.created),(1,1))
    def test_holds_question_time_party_route_and_context(self):
        cases = [
            ("agent contact mismatch",lambda f:f.agent_record.update(id=uid(33))),
            ("wrong seller phone",lambda f:f.msgs[-1].update(toE164="+12025550000")),
            ("wrong address",lambda f:f.msgs[0].update(body=f.msgs[0]["body"].replace("maple","oak"))),
            ("same street active twice",lambda f:f.board["deals"].append({"lead_id":uid(88),"address":"550 Maple Road, Elsewhere, GA"})),
            ("seller question not delivered",lambda f:f.msgs[-1].update(status="queued")),
            ("wrong sender",lambda f:f.msgs[-1].update(sentBy={"id":uid(777)})),
            ("mismatched time",lambda f:f.msgs[-1].update(body=f.msgs[-1]["body"].replace("12:45","12:15"))),
            ("timezone unspecified",lambda f:f.profile["lead"].update(property_state="TX")),
            ("conflicting meridian",lambda f:f.msgs[0].update(body=f.msgs[0]["body"].replace("12:45","12:45 am"))),
            ("non buyer",lambda f:f.msgs.pop(1)),("human contact optout",lambda f:f.msgs[0].update(isOptOut=True)),
            ("nearby visit",lambda f:f.rows.append(f.row({"status":"approved","showing_at":"2026-12-04T13:00","note":"other"}))),
            ("agent reported different activity",lambda f:f.msgs.append(f.msg(28,f.agent,"inbound",iso(21,21),"This is for the inspector."))),
            ("call changed context",lambda f:f.calls.append({"id":uid(60),"leadId":f.lid,"contactId":f.agent})),
            ("units",lambda f:f.profile["lead"].update(property_unit="2B")),
            ("another appointment",lambda f:f.appts.append({"id":uid(66),"leadId":f.lid,"startAt":"2026-12-04T18:00:00Z"})),
            ("prior related topic",lambda f:f.msgs.append(f.msg(27,f.seller,"outbound",iso(20,45),"Final walkthrough tomorrow?"))),
            ("different conversation on exact lead",lambda f:f.msgs.append({**f.msg(26,f.seller,"inbound",iso(21,21),"who?"),"conversationId":uid(99)})),
            ("other deal same phone thread",lambda f:f.foreign.append({**f.msg(25,f.seller,"inbound",iso(21,21),"Yes"),"leadId":uid(99)})),
            ("mixed fields",lambda f:f.notes.append({"id":uid(41),"leadId":f.lid,"body":"Inspection instead"})),
        ]
        for title,mutate in cases:
            with self.subTest(title):
                f=Feed();mutate(f);f.run();self.assertEqual((f.created,f.updated),(0,0))
    def test_answers_and_native_protections(self):
        for name,edit in [
            ("prior local date",lambda f:setattr(f,"now",f.now+timedelta(hours=12))),
            ("contradiction",lambda f:f.reply("No",14,24)),
            ("another question",lambda f:f.msgs.insert(3,f.msg(18,f.seller,"outbound",iso(21,21),"Did you get my offer?"))),
            ("reaction",lambda f:f.msgs[-1].update(isReaction=True)),
            ("wrong reverse phone",lambda f:f.msgs[-1].update(toE164="+12025550109")),
            ("protected answer",lambda f:f.rows[0].update(answer_source=False)),
            ("human note",lambda f:f.rows[0].update(note="Native edited note")),
            ("competing reschedule",lambda f:f.rows.append({**f.rows[0],"id":uid(300),"showing_at":"2026-12-05T13:12","replaces_id":f.rows[0]["id"]})),
            ("protected reused slot",lambda f:f.rows[0].update(id=uid(500))),
            ("date passed",lambda f:setattr(f,"now",f.now+timedelta(days=3))),
            ("no explicit acceptance",lambda f:f.msgs[-1].update(body="Maybe, let me ask my husband.")),
            ("conditional",lambda f:f.msgs[-1].update(body="Yes if we can change the time.")),
        ]:
            with self.subTest(name):
                f=Feed();f.seed();f.run();f.reply();edit(f);f.run()
                self.assertEqual((f.created,f.updated),(0,0))
    def report_thread(self,f):
        f.reply("Hi Ted, yes that would be fine, question what was wrong with the chimney? Is there a possibility I can get a copy of the inspection report?",13,23)
        f.msgs.extend((f.msg(14,f.seller,"inbound",iso(21,24),"And I'll give you a call in a little bit"),
                       f.msg(15,f.seller,"outbound",iso(21,25),"Yes let me look at my email and retrieve it"),
                       f.msg(16,f.seller,"inbound",iso(21,26),"Great thanks")))
        f.now=datetime.fromisoformat(iso(21,30))

    def foreign_thread(self,f):
        other=uid(77)
        f.board["deals"].append({"lead_id":other,"address":"40 Birch Dr, Example, GA 30000","stuck":False})
        f.foreign=[{**f.msg(20,f.agent,"outbound",iso(21,21),"Yes on Maple Rd.\n\nWe are getting payoffs on Birch Dr. Did you change all the locks?"),"leadId":other},
                   {**f.msg(21,f.agent,"inbound",iso(21,22),"The locks changed. These are the kitchen and bathroom photos."),
                    "leadId":other,"media":[{"kind":"image","contentType":"image/jpeg","name":"image.jpg"}]}]

    def test_cross_property_acknowledgement_cannot_answer_seller_then_true_assent_can(self):
        f=Feed();f.seed();self.foreign_thread(f)
        self.assertEqual((f.run()["awaiting_seller"],f.created,f.updated),(1,0,0))
        self.report_thread(f)
        self.assertEqual((f.run()["answers_verified"],f.created,f.updated),(1,0,1))
        e=f.saved()["history"][-1]
        self.assertEqual(e["reply"]["row"]["id"],uid(13))
        self.assertEqual([r["id"] for r in e["separate_report_discussion"]],[uid(14),uid(15),uid(16)])
        self.assertEqual([r["leadId"] for r in e["other_file_context"]],[uid(77),uid(77)])

    def test_ambiguous_foreign_or_seller_followup_stays_held(self):
        for name,mutate in [
            ("new time on other file",lambda f:f.foreign[1].update(body="The locks changed but Friday at noon should work.")),
            ("unidentified followup",lambda f:f.foreign[1].update(body="Yes")),
            ("pending or reschedule",lambda f:f.msgs[3].update(body="Yes but Friday will not work. Could we do Saturday?")),
            ("later reversal",lambda f:f.msgs.append(f.msg(33,f.seller,"inbound",iso(21,27),"Actually this won't work."))),
            ("newly proposed inspection",lambda f:f.msgs[3].update(body="Yes that would be fine for the inspection and can the inspector come?")),
            ("wrong document author",lambda f:f.msgs[-2].update(sentBy={"id":uid(99)})),
            ("unverified file",lambda f:f.board["deals"].pop()),
            ("competing street",lambda f:f.board["deals"].append({"lead_id":uid(99),"address":"50 Birch Drive, Example, GA","stuck":False})),
            ("different primary",lambda f:f.msgs[3].update(fromE164=f.agent_phone)),
        ]:
            with self.subTest(name):
                f=Feed();f.seed();self.foreign_thread(f);self.report_thread(f);mutate(f);f.run()
                self.assertEqual(f.updated,0)
                self.assertEqual(f.rows[0]["status"],"requested")
    def test_current_local_day_answer_after_route_delay(self):
        f=Feed();f.seed();f.reply();f.now=f.now+timedelta(hours=2)
        self.assertEqual(f.run()["answers_verified"],1)

    def test_extra_activity_is_held_and_writes_never_repeat(self):
        f=Feed()
        create=f.create
        def noisy(lid,body):
            result=create(lid,body);f.tasks.append({"id":uid(222)});return result
        f.create=noisy;f.run();f.run()
        self.assertEqual((f.created,f.saved()["state"]),(1,"Activity requires review"))
if __name__=="__main__":
    unittest.main()
