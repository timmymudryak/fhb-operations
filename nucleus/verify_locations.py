"""Exercise the Locations report and manual file import inside a disposable system."""
import json
import math
import sqlite3
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path


def verify_locations(system, admin, viewer, guest):
    if not (system/".disposable-operator-copy").is_file():
        raise ValueError("Locations acceptance requires an isolated copy")
    uri=(system/"nucleus.sqlite").as_uri()+"?mode=ro"
    def table(report,name):
        t=report[name]
        return [dict(zip(t["fields"],row)) for row in t["rows"]]
    with sqlite3.connect(uri,uri=True) as db:
        latest=db.execute("SELECT max(json_extract(body,'$.date')) FROM records WHERE entity='LocationMetric'").fetchone()[0]
        if not latest:
            raise ValueError("The expected source performance archive was missing")
        seen=[]
        end=date.fromisoformat(latest)
        for days in (7,30,90):
            start=end-timedelta(days=days-1)
            route=f"/local/locations?days={days}&end={latest}"
            packet=admin.call(route)
            metrics=[row for row in table(packet,"metrics") if str(start)<=row["date"]<=latest]
            count,total=db.execute("""SELECT count(*),sum(json_extract(body,'$.cost')) FROM records
                WHERE entity='LocationMetric' AND json_extract(body,'$.date') BETWEEN ? AND ?""",
                                   (str(start),latest)).fetchone()
            assert len(metrics)==count and math.isclose(sum(row["cost"] or 0 for row in metrics),total or 0,abs_tol=0.00001)
            expected_changes=db.execute("""SELECT count(*) FROM records WHERE entity='TargetingChange'
                AND json_extract(body,'$.date') BETWEEN ? AND ?""",(str(start),latest)).fetchone()[0]
            assert len(packet["changes"]["rows"])==expected_changes
            assert packet["latestMetric"]==latest
            entry_count=db.execute("""SELECT count(*) FROM records WHERE entity='GeoEntry'
                AND json_extract(body,'$.importId') IS ?""",(packet["snapshot"]["id"],)).fetchone()[0]
            assert len(packet["entries"]["rows"])==entry_count
            seen.append(count)
        guest.call(route,expected=401)
        assert viewer.call(f"/local/locations?days=7&end={latest}")["settings"]=={}
        admin.call(f"/local/locations?days=8&end={latest}",expected=400)
        admin.call("/local/locations?days=7&end=2099-02-30",expected=400)
        before=db.execute("SELECT count(*) FROM records WHERE entity='GeoEntry'").fetchone()[0]
    row={"raw":"Monroe,North Carolina,United States","state":"North Carolina","level":"city","action":"target"}
    rows=[{**row,"campaign":"Test campaign "+str(i)} for i in range(5003)]
    def submit(payload,status=200,who=admin):
        return who.call("/local/locations/import",payload,status)
    request={"requestId":str(uuid.uuid4()),"entries":rows}
    submit(request,403,viewer)
    submit({**request,"entries":[]},422)
    submit({**request,"entries":[row,{**row,"action":"bad direction"}]},422)
    saved=submit(request)
    assert saved["rows"]==5003 and submit(request)==saved
    submit({**request,"entries":[row]},409)
    today=datetime.now(timezone.utc).date().isoformat()
    snapshot=admin.call(f"/local/locations?days=7&end={today}")
    if latest<today:
        assert admin.call(f"/local/locations?days=7&end={latest}")["snapshot"]["id"]!=saved["importId"]
    assert snapshot["snapshot"]["id"]==saved["importId"] and len(snapshot["entries"]["rows"])==5003
    with sqlite3.connect(uri,uri=True) as db:
        assert db.execute("SELECT count(*) FROM records WHERE entity='GeoEntry'").fetchone()[0]==before+5003
    return ("All 7/30/90-day source counts and costs reconciled ("+", ".join(map(str,seen))+
            " performance rows). Complete 5,003-row manual import, source history, repeat delivery and roles verified.")
