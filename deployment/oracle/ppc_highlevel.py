"""Single-location HighLevel reader with a single stage-only native mutation."""
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

LOCATION = "FXZL8dRea1kxuSiBF7L3"
PIPELINE = "OaWzBn5FLVyGJ0GepxOr"
ORIGIN = "https://services.leadconnectorhq.com"
QUALIFIED = {"Opportunity","Offer Made - Cold","Offer Made - Warm","Offer Made - Hot"}
PPC_SOURCES = {"home page survey", "yt survey", "ppc call"}
TARGETS = {"Not Interested","Owes Too Much","Seller Asking Retail","Listed","Offer Made - Cold","No Contact",
           "Opportunity","Bust","Spam","Wholesaler","Doesn't Own Land","Out Of Area","Offer Made - Warm","Offer Made - Hot"}

class Closed(RuntimeError):
    """Machine-readable failure safe to print without vendor payloads."""

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):
        raise Closed("official API attempted redirection")


def ident(value):
    if not isinstance(value,str) or not re.fullmatch(r"[a-zA-Z0-9-]{8,80}",value):
        raise Closed("invalid native identity")
    return value


def hash_value(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


class HighLevel:
    def __init__(self,token,write_origin=None):
        self.write_origin=write_origin
        self.token=token
        self.enrollment=hash_value(["private-ppc-token",token])
        self.http=build_opener(NoRedirect())

    def _call(self,path,*,params=None,stage=None):
        payload=None if stage is None else json.dumps({"pipelineStageId":ident(stage)}).encode()
        url=ORIGIN+path+("?" + urlencode(params) if params else "")
        req=Request(url,data=payload,method="GET" if payload is None else "PUT",
                    headers={"User-Agent":"FHB-Oracle-PPC/1.0","Version":"v3","Authorization":"Bearer "+self.token,"Content-Type":"application/json","Accept":"application/json"})
        for attempt in range(4):
            try:
                with self.http.open(req,timeout=45) as res:
                    return json.load(res)
            except HTTPError as exc:
                if payload is None and exc.code in {429,502,503,504} and attempt<3:
                    delay=exc.headers.get("Retry-After","")
                    time.sleep(min(120,int(delay)) if delay.isdigit() else 2**attempt)
                    continue
                raise Closed(f"HighLevel request returned HTTP {exc.code}") from None

    def stages(self):
        rows=self._call("/opportunities/pipelines",params={"locationId":LOCATION})["pipelines"]
        matches=[p for p in rows if p["id"]==PIPELINE and p["name"]=="Acquisitions Pipeline"]
        if len(matches)!=1:
            raise Closed("Acquisitions Pipeline identity changed")
        stages={s["name"]:ident(s["id"]) for s in matches[0]["stages"]}
        if len(stages)!=len(matches[0]["stages"]) or len(set(stages.values()))!=len(stages) or "Under Contract" not in stages:
            raise Closed("pipeline stage identities ambiguous")
        return stages

    def inventory(self,start_ms,end_ms):
        q={"locationId":LOCATION,"pipelineId":PIPELINE,"limit":100,"order":"added_asc","date":start_ms,"endDate":end_ms}
        found={}; cursors=set()
        while True:
            data=self._call("/opportunities/search",params=q)
            for row in data["opportunities"]:
                oid=ident(row["id"])
                if oid in found or row["locationId"]!=LOCATION or row["pipelineId"]!=PIPELINE:
                    raise Closed("ambiguous or out-of-location inventory record")
                found[oid]=row
            meta=data["meta"]
            if type(meta.get("total"))!=int:
                raise Closed("GHL inventory missing total")
            if len(found)==meta["total"]:
                return found
            cursor=(meta.get("startAfter"),meta.get("startAfterId"))
            if not all(cursor) or cursor in cursors or not data["opportunities"] or len(found)>meta["total"]:
                raise Closed("GHL census incomplete or changing during pagination")
            cursors.add(cursor); q.update(startAfter=cursor[0],startAfterId=ident(cursor[1]))

    def single_opportunity(self,cid,oid):
        # A contract or second property can predate the October grading cohort.
        data=self._call("/opportunities/search",params={"locationId":LOCATION,"contactId":ident(cid),"limit":2})
        rows=data.get("opportunities")
        if not isinstance(rows,list) or data.get("meta",{}).get("total")!=1 or len(rows)!=1:
            return False
        row=rows[0]
        return (row.get("id"),row.get("contactId"),row.get("locationId"),row.get("pipelineId"))==(oid,cid,LOCATION,PIPELINE)

    def opportunity(self,oid):
        row=self._call("/opportunities/"+ident(oid))["opportunity"]
        if (row["id"],row["locationId"],row["pipelineId"])!=(oid,LOCATION,PIPELINE):
            raise Closed("opportunity identity changed")
        return row

    def contact(self,cid):
        row=self._call("/contacts/"+ident(cid))["contact"]
        if row["id"]!=cid or row["locationId"]!=LOCATION:
            raise Closed("opportunity contact identity changed")
        fields=("id","locationId","phone","email","address1","city","state","postalCode","source","dateAdded")
        return {key:row.get(key) for key in fields}

    def workflows(self):
        rows=self._call("/workflows/",params={"locationId":LOCATION})["workflows"]
        if not isinstance(rows,list) or not rows or len({i["id"] for i in rows})!=len(rows):
            raise Closed("workflow census is unavailable")
        versions={}
        for row in rows:
            if row.get("locationId")!=LOCATION or row.get("status") not in {"draft","published"}:
                raise Closed("workflow state or location unknown")
            if row["status"]=="published":
                if type(row.get("version"))!=int or not row.get("updatedAt"):
                    raise Closed("published workflow revision unavailable")
                versions[ident(row["id"])]=[row["version"],row["updatedAt"]]
        return versions

    def harmless(self,versions,review,route):
        audit=json.loads(Path(__file__).with_name("ppc_workflow_audit.json").read_text())
        # Published version is the provider's monotonically incrementing save counter.
        pinned={key:row[0] for key,row in audit["workflows"].items()}
        observed_conversion=versions.get("8a0ba82a-d322-4f25-9fb4-ba7d0257a194",[])
        if observed_conversion and observed_conversion[0]==8 and route[1] in audit["destinations_with_side_effects"]:
            return False
        if ({key:value[0] for key,value in versions.items()}==pinned and
            audit["location"]==LOCATION and audit["pipeline"]==PIPELINE):
            return route[1] not in audit["destinations_with_side_effects"]
        # A signed-in reviewer can certify an exact location/revision set using
        # native trigger filters. A changed or added published workflow invalidates it.
        if (review.get("location")==LOCATION and review.get("pipeline")==PIPELINE and
            review.get("published")==versions and list(route) in review.get("cleared_stage_routes",[]) and
            review.get("reviewed_at") and re.fullmatch(r"[0-9a-f]{64}",review.get("evidence_sha256",""))):
            return True
        isolated={"form_submitted","survey_submitted","inbound_webhook","customer_replied","appointment_booked",
                  "facebook_lead_form_submitted","call_status","contact_created"}
        for wid in versions:
            data=self._call("/workflows/"+ident(wid)+"/definition",params={"locationId":LOCATION})
            if data.get("workflowId")!=wid or data.get("status")!="published" or data.get("warnings"):
                return False
            definition=data["definition"]
            triggers=definition.get("triggers")
            if definition.get("version")!=versions[wid][0] or not isinstance(triggers,list) or not triggers:
                return False
            for trigger in triggers:
                if trigger.get("type") not in isolated:
                    return False
        return True

    def set_stage(self,oid,from_id,target,stages):
        if not self.write_origin:
            raise Closed("native stage changes require the Pacific nightly timer")
        if from_id in {stages.get(name) for name in ("Under Contract","Closed","Closed & Funded")} or target not in TARGETS or target not in stages:
            raise Closed("stage change outside PPC grading scope")
        self._call("/opportunities/"+ident(oid),stage=stages[target])
