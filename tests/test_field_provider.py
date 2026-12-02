import copy
from io import BytesIO
from pathlib import Path
import sys
import unittest
from urllib.error import HTTPError
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"deployment/oracle"))
from field_provider import LIMITS, eligible, official_contract, write_blank

LID="84b116bc-93c4-46b9-be9e-ba7892a2d45c"
def profile(v=None):
    return {"lead_id":LID,"contact":{"id":"a","email":"seller@example.test"},"phones":[],"phone":None,
            "property_address":"14 Pine Rd, Testville, VA","lead":{"id":LID,"contact_id":"a","property_line1":"14 Pine Rd",
            "property_city":"Testville","property_state":"VA","property_beds":v,"property_edits":{}}}
def schema():
    return {"openapi":"3.1.0","paths":{"/leads/{id}":{"get":{"responses":{"200":{}}},"patch":{
        "parameters":[{"in":"header","name":"If-Match"}],"responses":{"412":{"description":"Precondition failed"}},
        "requestBody":{"content":{"application/json":{"schema":{"properties":{k:{"type":"number"} for k in LIMITS}}}}}}}}}
class API:
    def __init__(self,p,tag='"first"'):
        self.p=p;self.tag=tag;self.bad=False;self.writes=0;self.preparations=0;self.fail=False;self.doc=schema()
    def read(self,lid):return copy.deepcopy(self.p),self.tag
    def contract(self):return self.doc
    def rejects_stale_read(self,lid):return not self.bad
    def prepare(self,lid,field,value,etag):
        self.preparations+=1
        return field,value,etag
    def submit(self,req):
        self.writes+=1
        if self.fail:raise HTTPError("https://example.test",412,"stale",{},BytesIO())
        self.p["lead"][req[0]]=req[1]
class TestConditionalFieldProvider(unittest.TestCase):
    def test_unversioned_native_read_never_opens_secret_or_submits(self):
        for tag in (None,'W/"weak"',"timestamp"):
            p=profile();api=API(p,tag);s=write_blank(LID,"property_beds",3,p,api=api,pause=lambda _:None)
            self.assertEqual((s["state"],s["submitted"],api.preparations,api.writes),("held",False,0,0))
    def test_fresh_blank_proof_and_documented_precondition_required(self):
        for mode in ("no docs","stale accepted","manual","protected zero"):
            p=profile();api=API(copy.deepcopy(p))
            if mode=="no docs":api.doc={}
            if mode=="stale accepted":api.bad=True
            if mode=="manual":api.p["lead"]["property_edits"]={"bedrooms":False}
            if mode=="protected zero":api.p["lead"]["property_beds"]=0
            self.assertFalse(write_blank(LID,"property_beds",3,p,api=api)["submitted"])
            self.assertEqual(api.preparations,0)
    def test_412_never_overwrites_and_single_success_is_read_back(self):
        p=profile();api=API(copy.deepcopy(p));api.fail=True
        self.assertEqual(write_blank(LID,"property_beds",3,p,api=api)["submitted"],False)
        self.assertEqual(api.writes,1)
        api.fail=False
        self.assertEqual(write_blank(LID,"property_beds",3,p,api=api),{"state":"verified","submitted":True})
        self.assertEqual(write_blank(LID,"property_beds",3,p,api=api),{"state":"already_present","submitted":False})
        self.assertEqual(api.writes,2)
    def test_narrow_numeric_scope_only(self):
        self.assertTrue(official_contract(schema(),"list_price"))
        for field,v in [("contract_price",50000),("asking_price",40000),("property_beds",False),("property_year_built",None),("property_baths",2.75)]:
            self.assertFalse(eligible(field,v))
if __name__=="__main__":unittest.main()
