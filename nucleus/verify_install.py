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
    passed.append("Joined accounts, one-time sign-in and session identity")
    assignment = next(a for a in assigns if a["rep_id"] in sessions and staff[a["rep_id"]]["role"] != "admin")
    viewer = sessions[assignment["rep_id"]]
    second = next(sessions[k] for k in sessions if k not in {assignment["rep_id"], owner["id"]})
    check(len(admin.entity("Document","list","id",1000)) == counts["Document"], "Admin SOP coverage mismatch")
    view_docs = viewer.entity("Document","list","id",1000)
    check(0 < len(view_docs) < counts["Document"], "Viewer SOP scope mismatch")
    viewer.call("/local/operations", expected=403)
    check("Signed deal" in admin.call("/local/operations")["markdown"], "Missing signed-deal report")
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
    viewer.entity("AppSetting","list","id",100, status=200)
    check(not viewer.entity("AppSetting","filter",{"key":"ads_webhook_secret"}), "Viewer can see the Ads credential")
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
    passed.append("Rep queue, independent manager approval, quiz ownership and daily KPI upsert")
    library=admin.function("listRecordedCalls",{})["leads"]
    check(len(library)==counts["RecordedCallLead"], "Missing call group")
    check(sum(len(l["parts"]) for l in library)==counts["RecordedCall"], "Missing call segment")
    if media_hashes:
        checked = 0
        total = 0
        with sqlite3.connect(system/"nucleus.sqlite") as db:
            for lead in library:
                for part in lead["parts"]:
                    source=db.execute("SELECT m.disk_key,m.byte_count FROM media m JOIN records r ON m.uri=json_extract(r.body,'$.file_uri') WHERE r.entity='RecordedCall' AND r.id=?",(part["id"],)).fetchone()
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
    passed.append("Call group and part counts, draft permissions, upload and authenticated audio seeking")
    for key,name in (("getGeoTopologyUrl","topology.json"),("getCountiesHrUrl","counties.json")):
        route=admin.function(key,{})["url"]
        check(route.endswith(name), "Map still points to the source vendor")
        check(len(admin.call(route,raw=True))>100_000,"Incomplete geography asset")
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
    return passed


def run(package, identity, media=None):
    node=Path.home()/"Library/Application Support/FHB Tools/node/bin/node"
    if not node.is_file():
        binary=shutil.which("node")
        if not binary:raise ValueError("Node 24 is required")
        node=Path(binary)
    with tempfile.TemporaryDirectory() as tmp:
        system=Path(tmp)/"restored"
        restore(package,identity,system)
        media_hashes=None
        if media:
            source=Path(tmp)/"recovered-media"
            restore(media,identity,source)
            attach_media(system,source)
            media_hashes=json.loads((source/"recovery-manifest.json").read_text())["files"]
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=sock.getsockname()[1]
        origin=f"http://127.0.0.1:{port}"
        (system/"instance.id").write_text(uuid.uuid4().hex)
        environment={k:os.environ[k] for k in ("PATH","HOME","TMPDIR","LANG") if k in os.environ}
        environment.update(FHB_NUCLEUS_SYSTEM=str(system),FHB_NUCLEUS_PORT=str(port),FHB_NUCLEUS_ORIGIN=origin)
        with (system/"drill.log").open("w") as log:
            p=subprocess.Popen([node,system/"server/main.mjs"],env=environment,cwd=system,stdout=log,stderr=log)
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
    args=parser.parse_args()
    for item in run(args.package,args.identity,args.media):
        print("Passed:",item)
