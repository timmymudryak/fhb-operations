"""Use Leo's official single-field PATCH only with verified, server-enforced concurrency control.

An Oracle lock excludes other FHB automation, but does not exclude edits by staff in Leo.
A fresh read and a strong HTTP If-Match on the same representation are both required.
The currently observed Leo API does not return a strong ETag. In that case the adapter
only reads stock fields and never opens the optional write credential or issues a PATCH.
"""
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, build_opener
from uuid import UUID

from field_evidence import field_values, same_number

ENGINE=Path(__file__).resolve().parents[2]/"outputs/FHB Operations Studio/engine"
sys.path.insert(0,str(ENGINE))
from leo_http import BASE, SameOriginOnly, endpoint, key_from_file

LIMITS={"property_beds":(1,30),"property_baths":(.5,30),"property_sqft":(150,65000),
        "property_year_built":(1700,2200),"list_price":(1,100000000)}
WRITE_KEY=Path("/srv/fhb/keys/leo-field-writer")
SCHEMA_URL=BASE+"/openapi.json"
MISSING='"fhb-no-match-read-validation-9ec7883c"'


def reply(state,submitted=False,reason=None):
    return {"state":state,"submitted":submitted,**({"reason":reason} if reason else {})}


def eligible(field,value):
    if field not in LIMITS or type(value) not in (int,float):
        return False
    d=Decimal(str(value))
    if not d.is_finite() or not LIMITS[field][0]<=d<=LIMITS[field][1]:
        return False
    if field=="list_price":return d.as_tuple().exponent>=-2
    if field=="property_baths":return d*2==(d*2).to_integral_value()
    return d==d.to_integral_value()


def identity(profile,lid):
    lead=profile["lead"]
    cid=profile["contact"]["id"]
    address=profile["property_address"]
    phones={s.get("e164") for s in profile.get("phones",[]) if not s.get("bad_at")}
    phone=profile.get("phone")
    good_phone=phone if phone in phones and re.fullmatch(r"\+[1-9]\d{7,14}",phone or "") else None
    email=profile["contact"].get("email")
    email=email.strip().lower() if isinstance(email,str) and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",email.strip()) else None
    if (str(UUID(lid))!=lid or profile["lead_id"]!=lid or lead["id"]!=lid or not cid or lead["contact_id"]!=cid
            or not address or not all(lead.get(k) for k in ("property_line1","property_city","property_state"))
            or not (good_phone or email)):
        raise ValueError("Incomplete native record identity")
    return (lid,cid,address,lead["property_line1"],lead.get("property_unit"),lead["property_city"],lead["property_state"],good_phone,email)


def field_state(profile,field,value):
    values=field_values(profile,field)
    if values is None or field not in profile["lead"]:return "unavailable"
    if field=="list_price":
        edits=profile["lead"].get("property_edits") or {}
        values.extend(edits.get(k) for k in ("listPrice","listingPrice","listing_price"))
    occupied=[v for v in values if v is not None and v!=""]
    if not occupied:return "blank"
    if all(same_number(v,value) for v in occupied) and same_number(profile["lead"][field],value):
        return "matches"
    return "protected"


def resolve(doc, item):
    """Resolve local OpenAPI object references only. Remote and recursive schemas cannot permit a write."""
    seen=set()
    while isinstance(item,dict) and "$ref" in item:
        ref=item["$ref"]
        if not isinstance(ref,str) or not ref.startswith("#/") or ref in seen:
            return {}
        seen.add(ref);item=doc
        for key in ref[2:].split("/"):
            if not isinstance(item,dict):return {}
            item=item.get(key.replace("~1","/").replace("~0","~"))
    return item if isinstance(item,dict) else {}


def official_contract(doc,field):
    if field not in LIMITS or not str(doc.get("openapi","")).startswith("3."):return False
    for path in ("/v1/leads/{id}","/leads/{id}","/v1/leads/{lead_id}","/leads/{lead_id}"):
        route=resolve(doc,doc.get("paths",{}).get(path))
        patch=resolve(doc,route.get("patch"))
        ger=resolve(doc,route.get("get"))
        if not patch or not ger:continue
        params=[resolve(doc,p) for p in route.get("parameters",[])+patch.get("parameters",[])]
        conditional=any(p.get("in")=="header" and str(p.get("name","")).lower()=="if-match" for p in params)
        precondition=resolve(doc,patch.get("responses",{}).get("412"))
        if not conditional or not precondition or not precondition.get("description"):continue
        request=resolve(doc,patch.get("requestBody"))
        schema=resolve(doc,request.get("content",{}).get("application/json",{}).get("schema"))
        prop=resolve(doc,schema.get("properties",{}).get(field))
        if prop and not prop.get("readOnly") and prop.get("type") in ("integer","number"):return True
    return False


def strong(tag):
    return isinstance(tag,str) and len(tag)<=256 and tag!=MISSING and bool(re.fullmatch(r'"[!#-~]+"',tag))


class OfficialLeo:
    def __init__(self):
        self.http=build_opener(SameOriginOnly())
        self.read_file=Path(os.environ.get("FHB_LEO_READ_KEY_FILE","/srv/fhb/keys/leo-read"))

    def read(self,lid,validator=None):
        headers={"Accept":"application/json","X-Leo-Api-Key":key_from_file(self.read_file)}
        if validator:headers["If-Match"]=validator
        req=Request(endpoint("leo_lead_get",{"id":lid}),method="GET",headers=headers)
        with self.http.open(req,timeout=55) as response:
            if response.status!=200:raise ValueError("Unexpected native deal response")
            return json.load(response),response.headers.get("ETag")

    def contract(self):
        req=Request(SCHEMA_URL,method="GET",headers={"Accept":"application/json"})
        with self.http.open(req,timeout=30) as res:
            if res.status!=200 or "json" not in res.headers.get("Content-Type","").lower():return {}
            raw=res.read(8*1024*1024+1)
            if len(raw)>8*1024*1024:return {}
            return json.loads(raw)

    def rejects_stale_read(self,lid):
        try:self.read(lid,MISSING)
        except HTTPError as error:
            code=error.code;error.close()
            return code==412
        return False

    def prepare(self,lid,field,value,etag):
        if field not in LIMITS or not eligible(field,value) or not strong(etag):raise ValueError("Unsafe field request")
        headers={"Accept":"application/json","Content-Type":"application/json","If-Match":etag,
                 "X-Leo-Api-Key":key_from_file(WRITE_KEY)}
        return Request(endpoint("leo_lead_get",{"id":lid}),method="PATCH",headers=headers,
                       data=json.dumps({field:value},allow_nan=False).encode("utf-8"))

    def submit(self,request):
        with self.http.open(request,timeout=55) as res:
            if res.status not in (200,204):raise RuntimeError("Unexpected conditional update response")
            res.read(1024*1024)


def write_blank(lid,field,value,before,*,api=None,pause=time.sleep):
    """Never retry a possibly submitted update. The outer record journal verifies side effects separately."""
    if not eligible(field,value):return reply("held",reason="field or value outside conditional update contract")
    api=api or OfficialLeo()
    try:
        expected=identity(before,lid)
        live,tag=api.read(lid)
        if identity(live,lid)!=expected:return reply("held",reason="native deal identity changed")
        state=field_state(live,field,value)
        if state=="matches":return reply("already_present")
        if state!="blank" or field_state(before,field,value)!="blank":return reply("held",reason="native field is protected or unavailable")
        if not strong(tag):return reply("held",reason="Leo returned no strong record version for a conditional write")
        if not official_contract(api.contract(),field) or not api.rejects_stale_read(lid):
            return reply("held",reason="Leo conditional mutation contract could not be verified")
        # Obtain the version and the exact blank in one response immediately before preparing any write.
        ready,etag=api.read(lid)
        if etag!=tag or identity(ready,lid)!=expected or field_state(ready,field,value)!="blank":
            return reply("held",reason="native value or version changed before conditional write")
        request=api.prepare(lid,field,value,etag)
    except (KeyError,TypeError,ValueError,OSError,RuntimeError,InvalidOperation):
        return reply("held",reason="native identity, version, contract or credential unavailable")
    try:
        api.submit(request)
    except HTTPError as error:
        code=error.code;error.close()
        if code==412:return reply("held",reason="Leo refused a concurrent edit")
    except (OSError,ValueError,RuntimeError):
        pass
    for i in range(3):
        if i:pause(1.5)
        try:
            saved,_=api.read(lid)
            if identity(saved,lid)==expected and field_state(saved,field,value)=="matches":return reply("verified",True)
        except (KeyError,TypeError,ValueError,OSError,RuntimeError):pass
    return reply("unverified",True,"conditional submission could not be confirmed by independent native readback")
