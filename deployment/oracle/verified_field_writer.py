"""Apply a verified blank acquisition field with a dedicated Oracle credential."""
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal, InvalidOperation
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from urllib.request import Request, build_opener
from uuid import UUID

from cris_handoffs import pages
from leo_http import BASE, SameOriginOnly, key_from_file

LIMITS = {"property_beds": (1, 30), "property_baths": (.5, 30),
          "property_sqft": (150, 65000), "property_year_built": (1700, 2200),
          "asking_price": (1, 100000000)}
CUSTOM = "custom_fields.mortgage"
KEY = Path("/srv/fhb/keys/leo-field-writer")
ALIASES = {"property_beds":"bedrooms","property_baths":"bathrooms",
           "property_year_built":"yearBuilt","property_sqft":"livingArea"}

def present(value):
    return value is not None and value != ""

def same(a,b):
    if a is None or b is None or isinstance(a,bool) or isinstance(b,bool):
        return type(a) is type(b) and a == b
    try:
        return Decimal(str(a)) == Decimal(str(b))
    except InvalidOperation:
        return a == b

def valid_value(field,value):
    if field == CUSTOM:
        return isinstance(value,str) and 0 < len(value.strip()) <= 1600
    if field not in LIMITS or type(value) not in (int,float):
        return False
    low, high=LIMITS[field]
    return low <= value <= high and (field in ("asking_price","property_baths") or float(value).is_integer())

def native_values(profile,field):
    lead=profile["lead"]
    if field == CUSTOM:
        cell=[x for x in profile["additional_details"] if x["key"]=="mortgage"]
        if len(cell)!=1 or "value" not in cell[0]:
            raise ValueError("Missing native mortgage field")
        return [cell[0]["value"],(lead.get("custom_fields") or {}).get("mortgage"),profile.get("mortgage")]
    values=[lead[field]]
    if field in ALIASES:
        for group in ("property_edits","property_facts"):
            obj=lead.get(group) or {}
            values.extend(obj.get(k) for k in (field,field[9:],ALIASES[field]))
    return values

def patch_field(lid,field,value):
    if not valid_value(field,value):
        raise ValueError("Unsupported evidence field")
    payload={"custom_fields":{"mortgage":value}} if field==CUSTOM else {field:value}
    url=BASE+"/leads/"+str(UUID(lid))
    req=Request(url,data=json.dumps(payload,allow_nan=False).encode(),method="PATCH",
                headers={"Content-Type":"application/json","Accept":"application/json","X-Leo-Api-Key":key_from_file(KEY)})
    # Do not follow redirects or repeat an uncertain submission.
    with build_opener(SameOriginOnly()).open(req,timeout=45) as resp:
        if resp.status not in (200,204):
            raise ValueError("Unexpected field update response")

def activity(fetch,lid,cut):
    feeds=(("tasks","leo_tasks_list",{"status":"any"}),("messages","leo_messages_list",{"since":cut,"include_logged":"true"}),
           ("appointments","leo_appointments_list",{"from":cut}))
    return {name:sorted(x["id"] for x in pages(fetch,tool,{"lead_id":lid,"limit":100,**params},name))
            for name,tool,params in feeds}

def private_json(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd) as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or st.st_mode & 0o077:
            raise ValueError("Field writer enrollment must be private")
        return json.load(f)

def only_expected(before,after,field):
    b=before["lead"].copy(); a=after["lead"].copy()
    for k in ("updated_at",field):
        b.pop(k,None);a.pop(k,None)
    if field==CUSTOM:
        for obj in (a,b):
            obj["custom_fields"]={k:v for k,v in (obj.get("custom_fields") or {}).items() if k!="mortgage"}
    guard=("owners","stage","board","phones","marketing","money","tags","related_contacts")
    return b==a and all(before.get(k)==after.get(k) for k in guard)

@contextmanager
def record_lock(cloud):
    with (cloud/"operations-dm.lock").open("a") as handle:
        fcntl.flock(handle,fcntl.LOCK_EX)
        yield

def process(cloud,folder,fetch,now,c,earlier,refresh,write,save):
    lid=str(UUID(c["lead_id"]));field=c["field"]
    if field not in LIMITS and field!=CUSTOM:
        return "held"
    journal=folder/(lid+"."+field+".json")
    if (lid,field) in earlier:
        return "noop"
    with record_lock(cloud):
        entry=private_json(journal) if journal.exists() else {}
        if entry.get("status")=="Verified":
            return "noop"
        if entry and entry.get("status")!="Submitted":
            return "held"
        if not entry:
            check=refresh(fetch,now,c)
            if not check or check.get("fingerprint")!=c.get("fingerprint") or not c.get("fingerprint"):
                return "held"
            if not check.get("sources") or not check.get("event_at") or not valid_value(field,check["value"]):
                return "held"
            cut=(now-timedelta(minutes=15)).isoformat()
            effects=activity(fetch,lid,cut)
            before=fetch("leo_lead_get",{"id":lid})
            if (before["lead_id"]!=lid or before["lead"]["contact_id"]!=check["contact_id"]
                    or before["property_address"]!=check["address"] or not check.get("phone")):
                return "held"
            cells=native_values(before,field)
            if present(cells[0]):
                return "noop" if same(cells[0],check["value"]) else "held"
            if any(present(v) and not same(v,check["value"]) for v in cells[1:]):
                return "held"
            entry={"status":"Submitted","at":now.isoformat(),"before":before,"baseline":effects,"cut":cut,
                   "field":field,"value":check["value"],"candidate":check}
            save(journal,entry)
            write(lid,field,entry["value"])
        # Interrupted requests are resolved by a fresh native read, never a second patch.
        after=fetch("leo_lead_get",{"id":lid})
        after_effects=activity(fetch,lid,entry["cut"])
        observed=native_values(after,field)
        verified=(after["lead_id"]==lid and same(observed[0],entry["value"]) and all(
            not present(v) or same(v,entry["value"]) for v in observed[1:])
            and only_expected(entry["before"],after,field) and entry["baseline"]==after_effects)
        entry.update(status="Verified" if verified else "Hold for readback",after=after,after_activity=after_effects,verified_at=now.isoformat())
        save(journal,entry)
        if not verified:
            raise RuntimeError("A field write requires source and side-effect review")
        return "verified"

def run_enrolled(cloud,fetch,now,execution):
    from daily_evidence import PACIFIC, atomic, prior_report
    from field_evidence import refresh_candidate
    settings=private_json(cloud/"field-writer-enrollment.json")
    if settings.get("operation")!="verified-blank-acquisition-fields-v1":
        raise ValueError("Unknown field enrollment")
    allowed=set(settings["fields"])
    if not allowed or allowed-set(LIMITS)-{CUSTOM}:
        raise ValueError("Unexpected enrolled fields")
    folder=cloud/"field-writes";folder.mkdir(mode=0o700,exist_ok=True)
    if (folder/"review-required.json").exists():
        return {"status":"Incomplete","verified":0,"noop":0,"held":1,"pending":0}
    seed=cloud/"historical-field-receipts.json"
    if hashlib.sha256(seed.read_bytes()).hexdigest()!=settings["historical_receipts_sha256"]:
        raise ValueError("Historical-write exclusions differ")
    earlier={tuple(row) for row in private_json(seed)}
    daily=cloud/"daily-evidence"; state=private_json(daily/"state.json")
    day=now.astimezone(PACIFIC).date().isoformat()
    source=state["sources"]["acquisitions"]
    if state["last_complete"]["date"]!=day or source["date"]!=day or not source["read_complete"]:
        raise ValueError("A full current-day scan is required")
    scan=prior_report(daily,"acquisitions",source)
    counts={"status":"Completed","verified":0,"noop":0,"held":0,"pending":0}
    for candidate in scan["candidates"]:
        if candidate.get("field") not in allowed:
            counts["held"]+=1;continue
        try:
            result=process(cloud,folder,fetch,now,candidate,earlier,refresh_candidate,patch_field,atomic)
        except Exception:
            # A side-effect mismatch or uncertain outcome needs independent reconciliation.
            # Preserve the original journal; halt new writes until resolved.
            atomic(folder/"review-required.json",{"at":now.isoformat(),"execution":execution,
                  "lead":candidate.get("lead_id"),"field":candidate.get("field")})
            raise
        counts[result]+=1
    return counts
