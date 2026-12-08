"""Prove the current-day Opportunity route and the actual Pacific nightly timer."""
from datetime import datetime,timezone,timedelta
import hashlib
import json
from pathlib import Path
import re
import subprocess
from zoneinfo import ZoneInfo

PACIFIC=ZoneInfo("America/Los_Angeles")
TIMER="fhb-ppc-nightly.timer"
SERVICE="fhb-ppc-nightly.service"
CONVERSION="8a0ba82a-d322-4f25-9fb4-ba7d0257a194"
QUALIFIED={"Opportunity","Offer Made - Cold","Offer Made - Warm","Offer Made - Hot"}


def scheduled_origin(env,now,unit_id):
    if (env.get("TRIGGER_UNIT")!=TIMER or not re.fullmatch(r"[a-f0-9]{32}",unit_id or "")
            or unit_id!=env.get("INVOCATION_ID") or not re.fullmatch(r"[0-9]{15,18}",env.get("TRIGGER_TIMER_REALTIME_USEC",""))):
        return None
    fired=datetime.fromtimestamp(int(env["TRIGGER_TIMER_REALTIME_USEC"])/1_000_000,timezone.utc)
    local=fired.astimezone(PACIFIC)
    if local.hour!=21 or local.minute>1 or not timedelta(0)<=now-fired<=timedelta(minutes=5):
        return None
    return {"unit":TIMER,"service":SERVICE,"invocation":unit_id,"fired_utc":fired.isoformat(),"pacific_day":local.date().isoformat()}


def native_identity(env):
    if env.get("TRIGGER_UNIT")!=TIMER:
        return None
    unit_id=subprocess.check_output(["/usr/bin/systemctl","show",SERVICE,"-p","InvocationID","--value"],text=True,timeout=10).strip()
    return unit_id if re.fullmatch(r"[a-f0-9]{32}",unit_id or "") and unit_id==env.get("INVOCATION_ID") else None


def qualification(opp,contact,stream,refs,stage,prior_stages,versions,now,reviewed=None,lead_id=None):
    """Original inquiry and decisive evidence must belong to this processing day's PPC file."""
    audit_path=Path(__file__).with_name("ppc_workflow_audit.json")
    raw=audit_path.read_bytes()
    audit=json.loads(raw)
    if (audit["location"]!=opp.get("locationId") or audit["pipeline"]!=opp.get("pipelineId")
            or {k:v[0] for k,v in versions.items()}!={k:v[0] for k,v in audit["workflows"].items()}
            or versions.get(CONVERSION,[None])[0]!=8 or stage in QUALIFIED or any(s in QUALIFIED for s in prior_stages)):
        return None
    conversion=audit["qualified_conversion"]
    if (conversion["allow_reentry"] is not False or conversion["allow_multiple_opportunities"] is not False
            or conversion["allows_original_event_timestamp"] is not False or conversion["conversion"]!="Qualified Lead (RDS FS)"
            or conversion["value"]!=1 or conversion["currency"]!="USD"):
        return None
    def clock(v):
        t=datetime.fromisoformat(v.replace("Z","+00:00"))
        if t.tzinfo is None:raise ValueError("missing offset")
        return t
    # Capture the original prerequisite, not any current campaign attribution or a stale offer.
    if (opp.get("status")!="open" or not refs or not contact.get("id") or opp.get("contactId")!=contact["id"]
            or (opp.get("source") or "").strip().casefold() not in {"ppc call","home page survey","yt survey"}
            or (contact.get("source") or "").strip().casefold()!=(opp.get("source") or "").strip().casefold()):
        return None
    events={}
    older_interactions=[]
    for kind,records in stream.items():
        for row in records:
            if kind=="calls":stamp=row.get("startedAt")
            else:stamp=row.get("editedAt") or row.get("createdAt")
            if row.get("id") in events:return None
            events[row.get("id")]=(kind,stamp,row)
            if ((kind=="calls" and (row.get("answeredAt") or row.get("transcript") or row.get("direction")=="inbound"))
                    or (kind=="messages" and row.get("direction")=="inbound" and not row.get("isReaction"))
                    or (kind=="notes" and (row.get("author") or {}).get("userId"))):
                older_interactions.append(stamp)
    kinds={"call":"calls","note":"notes","seller_text":"messages","outbound_human_text":"messages"}
    try:
        first,created=clock(contact["dateAdded"]),clock(opp["createdAt"])
        dates=[clock(events[rid][1]) for key,rid in refs if kinds.get(key)==events[rid][0]]
        day=now.astimezone(PACIFIC).date()
        seller_event=any((k=="call" and events[r][2].get("transcript") and not events[r][2].get("voicemail")) or
                         (k=="seller_text" and events[r][2].get("direction")=="inbound") for k,r in refs)
        if (not seller_event or len(dates)!=len(refs) or any(t>now or t.astimezone(PACIFIC).date()!=day for t in dates)
                or max(first,created)>now or abs(first-created)>timedelta(hours=24)
                or min(dates)<min(first,created)-timedelta(minutes=5)):
            return None
        proof="current-day new contact and opportunity"
        last_change=opp.get("lastStageChangeAt")
        if any(t.astimezone(PACIFIC).date()!=day for t in (first,created)):
            if not last_change:return None
            if (reviewed and reviewed.get("lead")==lead_id and reviewed.get("stage")==stage and
                    reviewed.get("through") and not reviewed.get("unresolved") and clock(last_change)<=clock(reviewed["through"])<min(dates)):
                boundary=clock(reviewed["through"])
                proof="previously reviewed unqualified stage, unchanged in GHL through new seller evidence"
            elif abs(clock(last_change)-created)<=timedelta(seconds=1):
                boundary=min(first,created)-timedelta(minutes=5)
                proof="original unqualified stage with no earlier substantive seller event"
            else:
                return None
            if any(boundary<clock(t) and clock(t).astimezone(PACIFIC).date()<day for t in older_interactions):
                return None
        if last_change and clock(last_change)>max(dates):
            initial_ingestion=(abs(clock(last_change)-created)<=timedelta(seconds=1) and
                               clock(last_change)-max(dates)<=timedelta(minutes=5))
            if not initial_ingestion:return None
    except (KeyError,TypeError,ValueError,AttributeError):
        return None
    return {"workflow_id":CONVERSION,"version":8,"audit_sha256":hashlib.sha256(raw).hexdigest(),
            "contact_created":first.isoformat(),"opportunity_created":created.isoformat(),
            "first_qualification_basis":proof,"source_times":[d.isoformat() for d in dates],"processing_day":day.isoformat(),
            "effects":"one normal current-day Qualified Lead analytics event, subject to native re-entry suppression"}
