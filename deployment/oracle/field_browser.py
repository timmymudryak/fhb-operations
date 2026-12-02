"""Edit a single verified native blank using the dedicated, non-admin Leo seat."""
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
from uuid import UUID

from field_evidence import field_values, same_number

ROOT = Path(__file__).resolve().parents[2]
LABELS = {
    "asking_price": "Asking price",
    "custom_fields.mortgage": "Mortgage",
    "custom_fields.property_condition": "Property condition",
}
MORTGAGE = re.compile(r"Seller reported a mortgage balance of \$[0-9,]+\.\d{2} on \d{4}-\d{2}-\d{2}\.")
SHINGLES = re.compile(r"On \d{4}-\d{2}-\d{2}, the seller reported that some roof shingles needed repair\.")


def reader():
    sys.path.insert(0, str(ROOT / "outputs/FHB Operations Studio/engine"))
    from leo_http import direct_reader
    return direct_reader(Path(os.environ.get("FHB_LEO_READ_KEY_FILE", "/srv/fhb/keys/leo-read")))


def outcome(state, submitted=False, reason=None):
    result = {"state": state, "submitted": submitted}
    if reason:
        result["reason"] = reason
    return result


def target(lid, field, value, profile, *, review_fp=None):
    labels=LABELS
    if review_fp:
        from reviewed_fields import LABELS as review_labels, link_profile, row_for
        row=row_for(lid,field,value,review_fp)
        link_profile(row,profile)
        labels=review_labels
    if str(UUID(lid)) != lid or field not in labels:
        raise ValueError("field not enabled for native editing")
    lead = profile["lead"]
    if not (profile.get("lead_id") == lead.get("id") == lid and profile.get("contact", {}).get("id")
            and lead.get("contact_id") == profile["contact"]["id"] and profile.get("property_address")):
        raise ValueError("incomplete native deal identity")
    current_phones = {p.get("e164") for p in profile.get("phones", []) if not p.get("bad_at")}
    phone = profile.get("phone")
    if phone not in current_phones or not re.fullmatch(r"\+[1-9]\d{7,14}", phone or ""):
        raise ValueError("missing verified primary contact phone")
    if not (lead.get("property_line1") and lead.get("property_city") and lead.get("property_state")):
        raise ValueError("incomplete native property address")
    if review_fp:
        pass  # The exact bytes and full enrolled row already matched above.
    elif field == "custom_fields.mortgage":
        if not isinstance(value,str) or not MORTGAGE.fullmatch(value):
            raise ValueError("unrecognized dated seller-debt statement")
    elif field == "custom_fields.property_condition":
        if not isinstance(value,str) or not SHINGLES.fullmatch(value):
            raise ValueError("unrecognized dated property condition")
    else:
        if isinstance(value,bool) or not isinstance(value,(int,float,Decimal)):
            raise ValueError("invalid numeric value")
        price=Decimal(str(value))
        if not price.is_finite() or not 1000 <= price <= 50000000 or price.as_tuple().exponent < -2:
            raise ValueError("price outside proven native form")
        value=format(price,"f")
    return {"lid":lid, "contact":lead["contact_id"], "phone":phone, "address":profile["property_address"],
            "street":lead["property_line1"], "city":lead["property_city"], "state":lead["property_state"],
            "unit":lead.get("property_unit"), "field":field, "value":value, "label":labels[field],
            **({"review_fingerprint":review_fp} if review_fp else {})}


def native_state(request, profile):
    try:
        if target(request["lid"],request["field"],Decimal(request["value"]) if request["field"]=="asking_price" else request["value"],profile,review_fp=request.get("review_fingerprint")) != request:
            return "identity changed"
        field=request["field"]
        observed=field_values(profile, field.removeprefix("custom_fields."))
        if observed is None:
            return "native field unavailable"
        populated=[v for v in observed if v is not None and v!=""]
        if not populated:
            return "blank"
        matches=all(same_number(v,request["value"]) if field=="asking_price" else
                    type(v) is str and v==request["value"] for v in populated)
        return "matches" if matches else "protected"
    except (KeyError,TypeError,ValueError,InvalidOperation):
        return "identity or target unsupported"


def retryable_presubmit(reason):
    """Call only for a durable submitted=False receipt. A fresh source and native read are always required."""
    if reason in {"service browser is in use","current native identity or field read unavailable",
                  "native editor or current blank could not be verified"}:
        return True
    return isinstance(reason,str) and bool(re.fullmatch(
        r"service browser (?:launch|new-page|login-open|login-page-ready|login-submit|account-ready|deal-open|"
        r"acquisitions-panel|editor-discovery|open-blank-editor|focused-blank-editor|live-evidence-guard|blank-recheck) "
        r"(?:TimeoutError|ProtocolError|TargetCloseError|AbortError|EAGAIN|ETIMEDOUT|unavailable)",reason))


def run_browser_child(command,payload,env):
    # A timeout must stop this attempt's browser controller and its children before the journal reads back.
    # Never kill a separate service browser or infer "not submitted" from a missing response.
    with subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,
                          env=env,cwd=str(ROOT),start_new_session=True) as child:
        try:
            stdout,stderr=child.communicate(payload,timeout=610)
        except subprocess.TimeoutExpired:
            try:os.killpg(child.pid,signal.SIGTERM)
            except ProcessLookupError:pass
            try:child.communicate(timeout=8)
            except subprocess.TimeoutExpired:
                try:os.killpg(child.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                child.communicate()
            raise
        return subprocess.CompletedProcess(command,child.returncode,stdout,stderr)


def browser(request, mode):
    # The outer record journal holds operations-dm.lock. TC takes only tc-submit.lock at its click guard.
    # The child guard exclusively reads Leo and never takes either lock again.
    lock=Path(os.environ.get("FHB_CLOUD_SYSTEM","/srv/fhb/system"))/"runtime-state/cloud-jobs/tc-submit.lock"
    command=["/usr/bin/flock","-w","40","-E","75",str(lock),"/usr/local/bin/node",
             str(Path(__file__).with_suffix(".cjs")),mode]
    env={k:os.environ[k] for k in ("HOME","TMPDIR","LANG","PATH","FHB_CLOUD_SYSTEM","FHB_LEO_READ_KEY_FILE") if k in os.environ}
    try:
        result=run_browser_child(command,json.dumps(request),env)
        if result.returncode==75:
            return outcome("held",False,"service browser is in use")
        lines=result.stdout.strip().splitlines()
        reply=json.loads(lines[-1]) if lines else {}
        if reply.get("state") in {"held","open","submitted","unverified"} and type(reply.get("submitted")) is bool:
            return reply
    except (OSError,ValueError,subprocess.TimeoutExpired):
        pass
    return outcome("unverified" if mode=="write" else "held",mode=="write","browser result unavailable")


def run(lid,field,value,profile,mode,*,fetch=None,invoke=None,pause=time.sleep,review_fp=None):
    if mode not in ("probe","write"):
        return outcome("held",reason="unknown native operation")
    try:
        req=target(lid,field,value,profile,review_fp=review_fp)
        fetch=fetch or reader()
        live=lambda: native_state(req,fetch("leo_lead_get",{"id":lid}))
        initial=native_state(req,profile)
        current=live()
        if current=="matches":
            return outcome("already_present")
        if initial!="blank" or current!="blank":
            return outcome("held",reason=f"protected before save ({initial}, {current})")
    except (KeyError,TypeError,ValueError,OSError,RuntimeError,InvalidOperation):
        return outcome("held",reason="current native identity or field read unavailable")
    response=(invoke or browser)(req,mode)
    if mode=="probe" or not response["submitted"]:
        return response
    # A timeout, disconnect, or a successful keypress all need independent readback. Never submit again.
    try:
        for attempt in range(3):
            if attempt:pause(1.5)
            if live()=="matches":
                return outcome("verified",True)
    except (KeyError,TypeError,ValueError,OSError,RuntimeError):
        pass
    return outcome("unverified",True,"native save not confirmed by independent readback")


def write_blank(lid,field,value,profile):
    if field in {"property_beds","property_baths","property_sqft","property_year_built","list_price"}:
        from field_provider import write_blank as write_conditional
        return write_conditional(lid,field,value,profile)
    return run(lid,field,value,profile,"write")


def probe_blank(lid,field,value,profile):
    return run(lid,field,value,profile,"probe")


if __name__=="__main__":
    # Called by the service-user browser after opening the exact empty field and immediately before typing.
    if sys.argv[1:] not in (["guard"],["guard-blank"]):
        sys.exit(2)
    try:
        request=json.load(sys.stdin)
        fetch=reader()
        live=fetch("leo_lead_get",{"id":str(UUID(request["lid"]))})
        if request.get("review_fingerprint") and sys.argv[1]=="guard":
            from reviewed_fields import prove, row_for
            prove(row_for(request["lid"],request["field"],request["value"],request["review_fingerprint"]),live,fetch)
            live=fetch("leo_lead_get",{"id":request["lid"]})
        permitted=native_state(request,live)=="blank"
    except (KeyError,TypeError,ValueError,RuntimeError,OSError,InvalidOperation):
        permitted=False
    sys.exit(0 if permitted else 1)
