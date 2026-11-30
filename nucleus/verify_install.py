"""Exercise a disposable recovery copy through the same endpoints used by the Nucleus screens."""
import argparse
import hashlib
from datetime import date
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import build_opener, HTTPCookieProcessor, Request
import uuid

from manage import issue
from recovery import restore, attach_media


def check(value, message):
    if not value:
        raise ValueError(message)


class Session:
    def __init__(self, origin):
        self.origin = origin
        self.client = build_opener(HTTPCookieProcessor(CookieJar()))

    def call(self, path, data=None, expected=200, method=None, headers=None, raw=False):
        hdr = {"Origin": self.origin, **(headers or {})}
        payload = None
        if data is not None:
            if isinstance(data, bytes):
                payload = data
            else:
                payload = json.dumps(data).encode()
                hdr["Content-Type"] = "application/json"
        req = Request(self.origin + path, data=payload, headers=hdr, method=method)
        try:
            response = self.client.open(req, timeout=20)
        except HTTPError as err:
            response = err
        with response:
            body = response.read()
            if response.status != expected:
                msg = json.loads(body).get("error", "") if response.headers.get("Content-Type", "").startswith("application/json") else ""
                raise ValueError(f"{path} expected {expected}, returned {response.status}. {msg[:150]}")
            return body if raw else json.loads(body)

    def function(self, name, data, status=200):
        return self.call("/local/functions/" + name, data, status)

    def entity(self, kind, method, *args, status=200):
        return self.call("/local/entity/" + kind, {"method": method, "args": args}, status)


def exercise(system, origin, media_hashes=None):
    passed = []
    empty = Session(origin)
    empty.call("/local/me", expected=401)
    with sqlite3.connect(system / "nucleus.sqlite") as db:
        users = [json.loads(s) for s, in db.execute("SELECT body FROM records WHERE entity='User'")]
        counts = dict(db.execute("SELECT entity,count(*) FROM records GROUP BY entity"))
        assigns = [json.loads(s) for s, in db.execute("SELECT body FROM records WHERE entity='OnboardingAssignment'")]
    staff = {u["id"]: u for u in users if not u.get("status_pending_deletion")}
    sessions = {}
    for key, u in staff.items():
        s = Session(origin)
        t = issue(system, u["email"])
        s.call("/local/exchange", {"ticket": t})
        empty.call("/local/exchange", {"ticket": t}, 401)
        check(s.call("/local/me")["id"] == key, "Sign-in resolved the wrong person")
        sessions[key] = s
    owner = next(u for u in users if u["role"] == "admin")
    admin = sessions[owner["id"]]
    guarded_edits = admin.call("/local/version").get("guardedEdits",False)
    passed.append("Joined accounts, one-time sign-in and session identity")
    assignment = next(a for a in assigns if a["rep_id"] in sessions and staff[a["rep_id"]]["role"] != "admin")
    viewer = sessions[assignment["rep_id"]]
    second = next(sessions[k] for k in sessions if k not in {assignment["rep_id"], owner["id"]})
    check(len(admin.entity("Document","list","id",1000)) == counts["Document"], "Admin SOP coverage mismatch")
    view_docs = viewer.entity("Document","list","id",1000)
    check(0 < len(view_docs) < counts["Document"], "Viewer SOP scope mismatch")
    viewer.call("/local/operations", expected=403)
    signed=admin.call("/local/operations")
    check("Signed deal" in signed["markdown"], "Missing signed-deal report")
    if (system/"reports/Signed deal owner decisions.json").is_file():
        published=signed.get("ownerDesk") or {}
        check(published.get("batch")==signed["run"],"Recovered owner decisions differ from the signed report")
        keys=[f["id"] for f in published["files"]]
        check(len(keys)==len(set(keys)),"Duplicate signed handoff")
        for file in published["files"]:
            if file["state"]=="Reviewed":
                check(file["actions"] and all(a["action"] and a["owner"] and a["proof"] for a in file["actions"]),
                      "Verified handoff is missing an owner, action or completion evidence")
        passed.append("Recovered owner queues match the signed report and preserve each confirmed action")
        if "history" in published:
            ledger=published["history"]
            check(len({h["id"] for h in ledger})==len(ledger),"Duplicate property in the signed decision history")
            events=[e for h in ledger for e in h["events"]]
            reviews=sum(e["kind"]!="Recheck scheduled" for e in events)
            history_summary=f"{len(ledger)} properties · {reviews} recorded reviews · {len(events)-reviews} checkpoint changes."
            check(not ledger or history_summary in signed["markdown"],"Signed history counts differ across Nucleus and the Obsidian report")
            passed.append(f"Signed history is readable for {len(ledger)} properties and {len(events)} dated events")
    if (system/"reports/Business inventory.md").is_file() and "code:'inventory'" in (system/"server/reports.mjs").read_text():
        saved=admin.call("/local/operations?desk=inventory")
        viewer.call("/local/operations?desk=inventory",expected=403)
        check(saved["markdown"]==(system/"reports/Business inventory.md").read_text(),"Private inventory differs from its published note")
        passed.append("Administrator can open the private business inventory and trace the dated counts")
    library_path = system / "server/operating-library.json"
    if library_path.is_file():
        expected_library = json.loads(library_path.read_text())
        library = admin.call("/local/operations?desk=library")
        viewer.call("/local/operations?desk=library", expected=403)
        check(library["pages"] == expected_library["pages"] and library["run"] == expected_library["version"],
              "The recovered operating library differs from the private packaged copy")
        keys = [p["key"] for p in library["pages"]]
        check(len(set(keys)) == len(keys) and "business-inventory-map" in keys and "fhb-data-dictionary" in keys,
              "The operating library is missing its field or source map")
        check(all(len(p["sha256"]) == 64 and p["markdown"] for p in library["pages"]), "Empty recovered playbook")
        passed.append(f"Administrator can read all {len(keys)} recovered operating documents")
    if (system/"reports/Leo portfolio inventory.md").is_file() and "code:'portfolio'" in (system/"server/reports.mjs").read_text():
        portfolio = admin.call("/local/operations?desk=portfolio")
        viewer.call("/local/operations?desk=portfolio",expected=403)
        check(portfolio["markdown"] == (system/"reports/Leo portfolio inventory.md").read_text(),
              "Recovered profile inventory differs from its n8n report")
        passed.append("Administrator can review current portfolio roles, sources and contact methods")
    if (system/"server/signed-schedule.mjs").is_file():
        viewer.call("/local/signed-schedule",expected=403)
        viewer.call("/local/signed-schedule",{},403)
        check(not admin.call("/local/signed-schedule")["enabled"], "The isolated recovery reached a live Leo runner")
        admin.call("/local/signed-schedule",{},409)
        if "canReview" in admin.call("/local/signed-schedule"):
            viewer.call("/local/signed-review",expected=403)
            viewer.call("/local/signed-review",{},403)
            admin.call("/local/signed-review",expected=409)
        passed.append("Recovered signed-deal desk and isolated live-reader controls")
    if (system/"source-archive/drive-publisher-baseline.json").is_file() and (system/"server/drive-job.mjs").is_file():
        viewer.call("/local/drive-status",expected=403)
        viewer.call("/local/drive-preview",{},403)
        status=admin.call("/local/drive-status")
        check(not status["writerEnabled"],"The recovery drill must run with external publication disabled")
        preview=admin.call("/local/drive-preview",{})
        check(preview["procedures"]==counts["Document"] and preview["source"]=="Last verified Drive receipts",
              "Source-backed Drive preview failed")
        admin.function("syncToDrive",{},503)
        passed.append("Recovered procedure publication preview and inactive external writer")
    if (system / "source-archive/acquisitions-onboarding/resources").is_dir():
        viewer.call("/local/operations?desk=sourceaudit", expected=403)
        viewer.call("/local/original-training", expected=403)
        source_audit = admin.call("/local/operations?desk=sourceaudit")
        check("Nucleus source reconciliation" in source_audit["markdown"], "Missing n8n source audit")
        manifest = json.loads((system / "source-archive/acquisitions-onboarding/Source-Manifest.json").read_text())
        files = admin.call("/local/original-training")
        check({(f["name"],f["id"],f["bytes"]) for f in files} ==
              {(m["path"],m["sha256"],m["bytes"]) for m in manifest}, "Original training index differs")
        for file in files:
            content = admin.call("/local/original-training?file="+file["id"], raw=True)
            check(hashlib.sha256(content).hexdigest()==file["id"], "An original training download differed")
        viewer.call("/local/original-training?file="+files[0]["id"], expected=403)
        passed.append("Admin reconciliation report and all "+str(len(files))+" original training files by content hash")
    source_index=system/"source-archive/procedure-source-index.json"
    if source_index.is_file():
        viewer.call("/local/procedure-sources",expected=403)
        saved=json.loads(source_index.read_text())["records"]
        available={r["record"]:r for r in admin.call("/local/procedure-sources")}
        check(set(available)=={r["record"] for r in saved},"Procedure archive index differs")
        count=0
        for row in saved:
            check(set(available[row["record"]]["formats"])=={c["format"] for c in row["copies"]},"Source formats differ")
            for item in row["copies"]:
                data=admin.call("/local/procedure-sources?record="+row["record"]+"&format="+item["format"],raw=True)
                check(len(data)==item["bytes"] and hashlib.sha256(data).hexdigest()==item["sha256"],"Restored procedure copy differs")
                count+=1
        passed.append(f"All {count} original-format procedure downloads matched their private checksums")
    viewer.entity("AppSetting","list","id",100, status=200)
    check(not viewer.entity("AppSetting","filter",{"key":"ads_webhook_secret"}), "Viewer can see the Ads credential")
    if sum(u["role"]=="admin" for u in staff.values())==1:
        admin.entity("User","delete",owner["id"],status=409)
        admin.entity("User","update",owner["id"],{"role":"viewer"},status=409)
    passed.append("Department visibility, owner desk access and last administrator protection")
    original_doc = admin.entity("Document","list","id",1)[0]
    draft = {"title":"Recovery drill procedure","category":original_doc["category"],"doc_type":"SOP",
             "department":"Shared","body":"<p>Test trace within the disposable recovery copy.</p>","status":"Draft"}
    viewer.function("saveDocument",{"doc":draft},403)
    doc_id = admin.function("saveDocument",{"doc":draft,"snippets":[{"label":"Step","body":"Check proof"}]})["id"]
    check(admin.entity("Document","get",doc_id)["last_reviewed"] is None, "Saving changed the review date")
    admin.function("markReviewed",{"id":doc_id})
    check(bool(admin.entity("Document","get",doc_id)["last_reviewed"]), "Review was not recorded")
    log = admin.entity("ChangeLog","filter",{"document_id":doc_id})
    check({r["action"] for r in log} == {"create","reviewed"}, "Incomplete procedural change history")
    rollback = {**draft, "title":"Rollback test"}
    admin.function("saveDocument",{"doc":rollback,"snippets":[{"id":"does-not-exist","label":"Wrong","body":"Invalid child"}]},400)
    check(not admin.entity("Document","filter",{"title":rollback["title"]}), "Partial procedure was committed")
    exported = admin.function("buildExport",{})
    check(len(exported["documents"]) == counts["Document"] + 1, "Native export not complete")
    passed.append("Create SOP, save snippet, mark reviewed, audit, rollback and native export")
    mine = viewer.entity("OnboardingAssignment","filter",{"rep_id":assignment["rep_id"]},"id",1000)
    check(len(mine) == sum(a["rep_id"] == assignment["rep_id"] for a in assigns), "Rep queue differs from imported assignments")
    second.function("updateAssignmentStatus",{"assignment_id":assignment["id"],"action":"approve"},403)
    viewer.function("updateAssignmentStatus",{"assignment_id":assignment["id"],"action":"approve"},403)
    second.function("submitQuiz",{"assignment_id":assignment["id"],"task_id":assignment["task_id"],"answers":{"q1":"A"}},403)
    viewer.function("saveDailyEntry",{"entry_date":date.today().isoformat(),"user_id":owner["id"],"dials":12},403)
    e1=viewer.function("saveDailyEntry",{"entry_date":date.today().isoformat(),"dials":12})
    e2=viewer.function("saveDailyEntry",{"entry_date":date.today().isoformat(),"dials":13})
    check(e1["entry"]["id"]==e2["entry"]["id"] and e2["entry"]["dials"]==13,"Daily KPI retry created a duplicate")
    if guarded_edits:
        rep=staff[assignment["rep_id"]]
        amended=admin.function("saveDailyEntry",{"entry_date":date.today().isoformat(),"user_id":rep["id"],"dials":15,"talk_time_minutes":2.5})["entry"]
        check(amended["id"]==e1["entry"]["id"] and amended["user_name"]==(rep.get("full_name") or rep["email"])
              and amended["talk_time_minutes"]==2.5,"Manager correction lost the rep identity or duration")
    passed.append("Rep queue, independent manager approval, quiz ownership and daily KPI upsert")
    library=admin.function("listRecordedCalls",{})["leads"]
    with sqlite3.connect(system/"nucleus.sqlite") as db:
        all_groups={key:json.loads(raw) for key,raw in db.execute("SELECT id,body FROM records WHERE entity='RecordedCallLead'")}
        all_parts={key:json.loads(raw) for key,raw in db.execute("SELECT id,body FROM records WHERE entity='RecordedCall'")}
    visible_groups={key for key,r in all_groups.items() if r.get("status")!="Archived"}
    visible_parts={key for key,r in all_parts.items() if r.get("status")!="Archived" and r.get("lead_id") in visible_groups}
    check({row["id"] for row in library}==visible_groups, "Missing active recording group")
    check({p["id"] for row in library for p in row["parts"]}==visible_parts, "Missing active call segment")
    if media_hashes:
        checked = 0
        total = 0
        with sqlite3.connect(system/"nucleus.sqlite") as db:
            for part in all_parts.values():
                source=db.execute("SELECT disk_key,byte_count FROM media WHERE uri=?",(part.get("file_uri"),)).fetchone()
                check(source is not None,"Restored recording missing from file index")
                url=admin.function("getRecordingMediaUrl",{"recordingId":part["id"]})["signed_url"]
                with admin.client.open(origin+url,timeout=30) as stream:
                    h=hashlib.sha256()
                    byte_count=0
                    for chunk in iter(lambda:stream.read(1048576),b""):
                        h.update(chunk);byte_count+=len(chunk)
                check(byte_count==source[1] and h.hexdigest()==media_hashes.get("media/"+source[0]),"Authenticated recording bytes differ")
                checked+=1;total+=byte_count
        passed.append(f"All {checked} recovered original recordings streamed through their intended records ({total} bytes)")
    sample=b"ID3"+bytes(range(128))
    upload=admin.call("/local/upload",sample,headers={"Content-Type":"audio/mpeg","X-Upload-Name":"drill.mp3"})
    group=admin.function("manageCallGroup",{"action":"create_group","lead":{"title":"Isolated recording drill","department":"Acquisitions","status":"Draft"},"part":{"file_uri":upload["file_uri"],"file_name":"drill.mp3","file_format":"mp3","file_size":len(sample),"status":"Draft"}})
    viewer.function("getRecordingMediaUrl",{"recordingId":group["part"]["id"]},403)
    url=admin.function("getRecordingMediaUrl",{"recordingId":group["part"]["id"]})["signed_url"]
    check(admin.call(url,headers={"Range":"bytes=0-7"},expected=206,raw=True)==sample[:8],"Playback range mismatch")
    viewer.call(url,expected=403)
    if guarded_edits:
        part = group["part"]
        added = admin.function("manageCallGroup",{"action":"add_part","lead_id":group["lead"]["id"],
            "part":{"file_uri":upload["file_uri"],"file_format":"mp3","part_title":"Second segment","status":"Draft"}})["part"]
        admin.function("manageCallGroup",{"action":"reorder_parts","part_orders":[
            {"part_id":added["id"],"part_order":0},{"part_id":part["id"],"part_order":1}]})
        admin.function("manageCallGroup",{"action":"update_part","part_id":part["id"],
                       "data":{"part_title":"Reviewed segment","notes":"Isolated recovery drill"}})
        reordered=next(row for row in admin.function("listRecordedCalls",{})["leads"] if row["id"]==group["lead"]["id"])
        check([p["id"] for p in reordered["parts"]]==[added["id"],part["id"]],"Saved recording order differs")
        check(reordered["parts"][1]["part_title"]=="Reviewed segment","Recording edit was not retained")
    passed.append("Call group and part counts, draft permissions, upload and authenticated audio seeking")
    for key,name in (("getGeoTopologyUrl","topology.json"),("getCountiesHrUrl","counties.json")):
        route=admin.function(key,{})["url"]
        check(route.endswith(name), "Map still points to the source vendor")
        check(len(admin.call(route,raw=True))>100_000,"Incomplete geography asset")
    if (system/"server/locations.mjs").is_file():
        from verify_locations import verify_locations
        chrome=shutil.which("google-chrome") or ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" if sys.platform=="darwin" else None)
        if chrome and Path(chrome).is_file():
            node=Path.home()/"Library/Application Support/FHB Tools/node/bin/node"
            with sqlite3.connect(system/"nucleus.sqlite") as db:
                end=db.execute("SELECT max(json_extract(body,'$.date')) FROM records WHERE entity='LocationMetric'").fetchone()[0]
            ui=subprocess.run([str(node) if node.is_file() else "node",Path(__file__).with_name("verify_locations_ui.mjs"),chrome,system,origin],
                              input=json.dumps({"ticket":issue(system,owner["email"]),"end":end}),text=True,stdout=subprocess.PIPE,check=True,timeout=180)
            passed.append(ui.stdout.strip())
        passed.append(verify_locations(system,admin,viewer,empty))
    secret=admin.function("rotateAdsSecret",{})["secret"]
    packet={"reportDate":"2099-01-01","conversionActions":[{"externalId":"recovery-fixture","name":"Drill"}]}
    empty.call("/local/ads-ingest",{**packet,"secret":"wrong"},401)
    initial=empty.call("/local/ads-ingest",{**packet,"secret":secret},202)
    for _ in range(80):
        with sqlite3.connect(system/"nucleus.sqlite") as db:
            state=db.execute("SELECT status FROM ads_inbox WHERE id=?",(initial["receipt"],)).fetchone()[0]
        if state!="pending":break
        time.sleep(.05)
    check(state=="completed","Local Ads processing failed")
    retry=empty.call("/local/ads-ingest",{**packet,"secret":secret},202)
    check(retry["receipt"]==initial["receipt"] and retry["status"]=="completed","Ads delivery was not idempotent")
    check(len(admin.entity("ConversionAction","filter",{"externalId":"recovery-fixture"}))==1,"Duplicate conversion row")
    passed.append("Offline maps, authenticated Ads intake, persisted receipt and repeat delivery")
    if (system/"server/google-ads-sender.gs").is_file():
        repo=Path(__file__).resolve().parent
        viewer.call("/local/ads-sender",expected=403)
        original=admin.call("/local/ads-sender",raw=True)
        check(original==(system/"server/google-ads-sender.gs").read_bytes(), "Sender download differs from the recovered file")
        proof=json.loads((system/"audits/ads-sender-20261129.json").read_text())
        archived=(system/"source-archive/google-ads-live-2026-11-29-credential-cleared.txt").read_bytes()
        check(hashlib.sha256(archived).hexdigest()==proof["sha256"]=="9a40f2516b44badd5df55d6e3cbb7bc42c3de43d3bf02d735d44a81e2db0aebb", "Original Ads script differs from the account capture")
        passed.append("Credential-cleared original Ads script matched the verified Google account capture")
        empty.call("/local/ads-receipt",{"receipt":initial["receipt"],"secret":secret})
        node=Path.home()/"Library/Application Support/FHB Tools/node/bin/node"
        out=subprocess.run([str(node) if node.is_file() else "node",repo/"verify_ads_sender.mjs",system,origin],
                           input=secret,text=True,stdout=subprocess.PIPE,check=True,timeout=240)
        passed.append(out.stdout.strip())
    if (system/"server/library-import.mjs").is_file() and (system/".offline-operator-drill").is_file():
        from verify_functions import verify_functions
        names=verify_functions(system,origin,admin,viewer,owner,staff[assignment["rep_id"]],assignment["rep_onboarding_id"],doc_id,e1["entry"]["id"],upload)
        passed.append(str(len(names))+" additional operator functions exercised, including private Slack, vendor maps and Loom through local substitutes")
    return passed


def run(package, identity, media=None, team_host=False):
    with tempfile.TemporaryDirectory() as tmp:
        system=Path(tmp)/"restored"
        restore(package,identity,system)
        from production_snapshot import verify as verify_production
        production = verify_production(system)
        source_checks = []
        if production:
            summary = production["summary"]
            saved = json.loads((system/"audits"/("production-check-"+production["snapshot"]+".json")).read_text())
            for key in ("snapshot","plan","archive_sha256","summary","tables","changes"):
                check(saved[key] == production[key], "Restored production comparison differs from its saved result: "+key)
            if "ads" in saved:
                check(saved["ads"] == production["ads"], "Restored Ads delivery receipt differs from its saved result")
            source_checks.append(f"Restored the accepted Base44 capture and compared {summary['fields']} fields across {summary['source_rows']} source rows. Missing {summary['missing_rows']}, additional {summary['additional_rows']}, changed {summary['different_rows']}.")
        media_hashes=None
        if media:
            source=Path(tmp)/"recovered-media"
            restore(media,identity,source)
            attach_media(system,source)
            media_hashes=json.loads((source/"recovery-manifest.json").read_text())["files"]
        (system/".disposable-operator-copy").touch(mode=0o600)
        if team_host:
            if (system/"server/google.mjs").is_file() and (system/"reports/Nucleus source reconciliation.md").is_file():
                from verify_team_host import check_team_host
                source_checks.append(check_team_host(system))
            else:
                source_checks.append("Historical checkpoint predates the team-host sign-in and source reconciliation checks.")
        return source_checks + isolated_operator_drill(system,media_hashes)


def isolated_operator_drill(system,media_hashes=None):
    if not (system/".disposable-operator-copy").is_file():
        raise ValueError("Use a disposable system copy for the operator drill")
    node=Path.home()/"Library/Application Support/FHB Tools/node/bin/node"
    if not node.is_file():
        binary=shutil.which("node")
        if not binary:raise ValueError("Node 24 is required")
        node=Path(binary)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    origin=f"http://127.0.0.1:{port}"
    (system/"instance.id").write_text(uuid.uuid4().hex)
    environment={k:os.environ[k] for k in ("PATH","HOME","TMPDIR","LANG") if k in os.environ}
    environment.update(FHB_NUCLEUS_SYSTEM=str(system),FHB_NUCLEUS_PORT=str(port),FHB_NUCLEUS_ORIGIN=origin)
    guard=Path(__file__).resolve().parent/"drill-network.mjs"
    (system/".offline-operator-drill").touch(mode=0o600)
    with sqlite3.connect(system/"nucleus.sqlite") as db:
        member=json.loads(db.execute("SELECT body FROM records WHERE entity='User' AND json_extract(body,'$.role')!='admin' LIMIT 1").fetchone()[0])
    environment.update(FHB_NUCLEUS_SLACK_BOT_TOKEN="offline-fixture",FHB_NUCLEUS_SLACK_SIGNING_SECRET="offline-signature",
                       FHB_NUCLEUS_SLACK_TEAM_ID="TOFFLINE",FHB_DRILL_MEMBER_EMAIL=member["email"])
    with (system/"drill.log").open("w") as log:
        p=subprocess.Popen([node,"--import",guard,system/"server/main.mjs"],env=environment,cwd=system,stdout=log,stderr=log)
        try:
            for _ in range(100):
                try:
                    if Session(origin).call("/healthz")["ready"]:break
                except OSError:
                    if p.poll() is not None:raise ValueError("Restored server failed to start")
                    time.sleep(.1)
            return exercise(system,origin,media_hashes)
        finally:
            p.terminate()
            p.wait(timeout=10)


if __name__=="__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package",type=Path)
    parser.add_argument("identity",type=Path)
    parser.add_argument("--media",type=Path)
    parser.add_argument("--team-host",action="store_true",help="Exercise the Linux service and HTTPS proxy on a clean GitHub runner.")
    args=parser.parse_args()
    for item in run(args.package,args.identity,args.media,args.team_host):
        print("Passed:",item)
