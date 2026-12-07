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
from uuid import UUID

from cris_handoffs import pages

LIMITS = {"property_beds": (1, 30), "property_baths": (.5, 30),
          "property_sqft": (150, 65000), "property_year_built": (1700, 2200),
          "asking_price": (1, 100000000), "list_price": (1, 100000000)}
CUSTOM = {"custom_fields.mortgage", "custom_fields.property_condition"}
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
    if field in CUSTOM:
        return isinstance(value,str) and 0 < len(value.strip()) <= 1600
    if field not in LIMITS or type(value) not in (int,float):
        return False
    low, high=LIMITS[field]
    return low <= value <= high and (field in ("asking_price","property_baths") or float(value).is_integer())

def native_values(profile,field):
    lead=profile["lead"]
    if field in CUSTOM:
        key=field.split(".",1)[1]
        cell=[x for x in profile["additional_details"] if x["key"]==key]
        if len(cell)!=1 or "value" not in cell[0]:
            raise ValueError("Missing native custom field")
        values=[cell[0]["value"],(lead.get("custom_fields") or {}).get(key),profile.get(key)]
        if key=="property_condition":
            values.extend((profile.get("condition"),lead.get("property_condition")))
        return values
    values=[lead[field],profile.get(field)]
    if field in ALIASES:
        for group in ("property_edits","property_facts"):
            obj=lead.get(group) or {}
            values.extend(obj.get(k) for k in (field,field[9:],ALIASES[field]))
    return values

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
    if field in CUSTOM:
        for obj in (a,b):
            obj["custom_fields"]={k:v for k,v in (obj.get("custom_fields") or {}).items() if k!=field.split(".",1)[1]}
    guard=("owners","stage","board","phones","marketing","money","tags","related_contacts")
    return b==a and all(before.get(k)==after.get(k) for k in guard)

@contextmanager
def record_lock(cloud):
    with (cloud/"operations-dm.lock").open("a") as handle:
        fcntl.flock(handle,fcntl.LOCK_EX)
        yield

class DivergentReadback(RuntimeError):
    """Another native field or outward activity changed during a submitted write."""

def process(cloud,folder,fetch,now,c,earlier,refresh,write,save):
    from field_browser import retryable_presubmit
    lid=str(UUID(c["lead_id"]));field=c["field"]
    if field not in LIMITS and field not in CUSTOM:
        return "held"
    journal=folder/(lid+"."+field+".json")
    if (lid,field) in earlier:
        return "noop"
    with record_lock(cloud):
        entry=private_json(journal) if journal.exists() else {}
        if entry.get("status")=="Verified":
            return "noop"
        # The nightly workflow shares this lock and can verify the same native field.
        # A later human clear is authoritative, and a possibly submitted edit needs
        # readback by its originating workflow. Preserve a legacy pending readback.
        nightly=cloud/"portfolio-writes"/(lid+"."+field+".json")
        if entry.get("status")!="Submitted" and nightly.exists():
            nightly_status=private_json(nightly).get("status")
            if nightly_status=="verified":
                return "noop"
            if nightly_status!="no_submission":
                return "held"
        # Only pre-submit transport/lock failures can be tried with entirely fresh proof.
        # A lost UI response or a possible submission always follows the read-only path.
        if (entry.get("status")=="No submission" and entry.get("submitted") is False
                and retryable_presubmit(entry.get("reason"))):
            save(folder/(journal.stem+"."+entry["at"].replace(":","-")+".presubmit.json"),entry)
            entry={}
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
                    or before["property_address"]!=(check.get("address") or check.get("property_address"))
                    or not (check.get("phone") or (field=="list_price" and check.get("professional_contact_id") and check.get("mls_id")))):
                return "held"
            cells=native_values(before,field)
            if present(cells[0]):
                return "noop" if same(cells[0],check["value"]) else "held"
            if any(present(v) and not same(v,check["value"]) for v in cells[1:]):
                return "held"
            entry={"status":"Submitted","at":now.isoformat(),"before":before,"baseline":effects,"cut":cut,
                   "field":field,"value":check["value"],"candidate":check}
            save(journal,entry)
            outcome=write(lid,field,entry["value"],before)
            if outcome.get("submitted") is False:
                entry.update(status="No submission",submitted=False,reason=outcome.get("reason") or outcome.get("state"))
                save(journal,entry)
                return "noop" if outcome.get("state")=="already_present" else "held"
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
            # Stop other records only for unexpected native changes or outward activity.
            # An unchanged target after an interrupted submission is held locally.
            if not only_expected(entry["before"],after,field) or entry["baseline"]!=after_effects:
                raise DivergentReadback("Field save coincided with unexpected activity")
            return "held"
        return "verified"

def current_acquisition(fetch, now, candidate):
    from field_evidence import refresh_candidate
    from underwriting_slack import KEY, CHANNEL, for_lead, client, key_from_file, all_messages

    if not any(source.get("type")=="slack_underwriting" for source in candidate.get("sources",[])):
        return refresh_candidate(fetch,now,candidate)
    lid=candidate["lead_id"]
    speaker=lambda messages: {r["ts"]:(r.get("user",""),r.get("text","")) for r in messages}
    request=client(key_from_file(KEY))
    request("auth.test",{})
    matched=for_lead(lid)
    if not matched:
        return None
    for row in matched:
        live=all_messages(request,"conversations.replies",{"channel":CHANNEL,"ts":row["thread_ts"]})
        if not live or live[0]["ts"]!=row["thread_ts"] or speaker(live)!=speaker(row["messages"]):
            return None
    return refresh_candidate(fetch,now,candidate,underwriting={lid:matched})

def run_enrolled(cloud,fetch,now,execution):
    from daily_evidence import PACIFIC, atomic, prior_report
    from transaction_evidence import refresh_candidate as refresh_transaction
    from field_browser import write_blank
    settings=private_json(cloud/"field-writer-enrollment.json")
    if settings.get("operation")!="verified-blank-native-fields-v1":
        raise ValueError("Unknown field enrollment")
    allowed=set(settings["fields"])
    if not allowed or allowed-set(LIMITS)-CUSTOM:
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
    queues=[]
    if state["last_complete"]["date"]!=day:
        raise ValueError("A full current-day scan is required")
    for name in ("acquisitions","transactions"):
        source=state["sources"][name]
        if source["date"]!=day or not source["read_complete"]:
            raise ValueError("A full current-day scan is required")
        scan=prior_report(daily,name,source)
        queues.extend((name,row) for row in scan["candidates"])
    # A previous write can disappear from the candidate list as soon as Leo saves it.
    # Restore its pending readback even across a later capture or a day boundary.
    pending=[]
    for journal in folder.glob("*.json"):
        previous=private_json(journal)
        if previous.get("status")=="Submitted":
            row=previous["candidate"]
            pending.append(("transactions" if row["field"]=="list_price" else "acquisitions",row))
    pending_keys={(r["lead_id"],r["field"]) for _,r in pending}
    queues=pending+[(name,r) for name,r in queues if (r["lead_id"],r["field"]) not in pending_keys]
    counts={"status":"Completed","verified":0,"noop":0,"held":0,"pending":0}
    for name,candidate in queues:
        if candidate.get("field") not in allowed:
            counts["held"]+=1;continue
        try:
            result=process(cloud,folder,fetch,now,candidate,earlier,current_acquisition if name=="acquisitions" else refresh_transaction,write_blank,atomic)
        except DivergentReadback:
            # Pause new writes only on a verified unexpected effect. A transport
            # error preserves its intent for read-only recovery at the next tick.
            atomic(folder/"review-required.json",{"at":now.isoformat(),"execution":execution,
                  "lead":candidate.get("lead_id"),"field":candidate.get("field")})
            raise
        counts[result]+=1
    return counts
