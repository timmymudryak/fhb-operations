"""Exercise additional normal operating paths only in a disposable installation."""
from datetime import date
import hashlib
import hmac
import json
import sqlite3
import time
from urllib.parse import urlencode
from urllib.request import Request,urlopen


def verify_functions(system,origin,admin,viewer,owner,rep,enrollment,doc_id,entry_id,upload):
    if not (system/".offline-operator-drill").is_file():
        raise ValueError("The operator drill requires an isolated network and database copy")
    checked=[]
    def require(ok,detail):
        if not ok:raise ValueError(detail)
    def action(session,name,body,expect=200):
        out=session.function(name,body,expect)
        if name not in checked:checked.append(name)
        return out

    # Exercise the original flat export before creating test-only business objects.
    with sqlite3.connect(system/"nucleus.sqlite") as db:
        start={k:n for k,n in db.execute("SELECT entity,count(*) FROM records GROUP BY entity")}
    full=admin.function("buildExport",{})
    restored=action(admin,"importLibrary",full)
    require(restored["unchanged"]==len(full["documents"]) and restored["created"]==restored["updated"]==0,
            "Importing the current full library changed a procedure, child identity or source order")
    with sqlite3.connect(system/"nucleus.sqlite") as db:
        require(start==dict(db.execute("SELECT entity,count(*) FROM records GROUP BY entity")),"Import replay modified the library")
    action(admin,"logCopyEvent",{"document_id":doc_id})
    recorded=admin.entity("CopyEvent","filter",{"document_id":doc_id},"-copied_at",1)
    require(bool(recorded) and recorded[0]["user_name"]==(owner.get("full_name") or owner["email"]),"Missing copy history")
    shell={"title":"Disposable procedure","slug":"offline-import-example","category":"Title","doc_type":"SOP","status":"Draft",
           "sections":[{"section_label":"First","section_order":1,"body":"Step A","purpose":"Retain section context"}],"snippets":[{"label":"Copy","body":"Step B","order":1}]}
    result=action(admin,"importLibrary",{"documents":[shell]})
    require(result["sections_written"]==1 and result["created"]==1,"Nested import omitted its children")
    new=admin.entity("Document","filter",{"slug":shell["slug"]})[0]
    snippet=admin.entity("Snippet","filter",{"document_id":new["id"]})[0]
    section=admin.entity("ScriptSection","filter",{"document_id":new["id"]})[0]
    require(section.get("purpose")=="Retain section context","The import lost its section instructions")
    action(admin,"importLibrary",{"documents":[{**shell,"title":"Changed drill title"}]})
    require(admin.entity("Snippet","get",snippet["id"])["label"]=="Copy" and admin.entity("ScriptSection","get",section["id"])["section_label"]=="First","Editing via import replaced stable child IDs")
    action(admin,"deleteDocument",{"id":new["id"]})
    require(not admin.entity("Snippet","filter",{"document_id":new["id"]}) and not admin.entity("ScriptSection","filter",{"document_id":new["id"]}),"Deleted procedure left active script children")

    dept=action(admin,"updateUserDepartments",{"user_id":rep["id"],"departments":rep.get("departments") or []})
    require("Shared" in dept["departments"],"Missing Shared department")
    require(action(admin,"ensureUserDepartments",{"user_id":rep["id"]})["ok"],"Joined member missing shared access")
    require(action(admin,"syncManagerFlag",{})["ok"],"Manager assignments did not reconcile")
    init=action(viewer,"initOnboardingAssignments",{"rep_onboarding_id":enrollment})
    require(init["ok"],"Rep enrollment did not initialize")
    again=action(viewer,"initOnboardingAssignments",{"rep_onboarding_id":enrollment})
    require(again["created"]==0,"Enrollment retry added duplicate assignments")
    assignments=viewer.entity("OnboardingAssignment","filter",{"rep_id":rep["id"]},"id",1000)
    simple=next(a for a in assignments if not a.get("prerequisite_task_ids") and a["responsible_person"]=="rep")
    feedback=action(admin,"updateAssignmentStatus",{"assignment_id":simple["id"],"action":"add_feedback","feedback":"Offline manager check."})
    require(feedback["ok"] and feedback["assignment"]["id"]==simple["id"],"Manager feedback updated the wrong task")
    attempts=viewer.entity("QuizAttempt","filter",{"rep_id":rep["id"],"passed":True},"id",1000)
    eligible={a["id"] for a in assignments if not a.get("prerequisite_task_ids")}
    previous=next((r for r in attempts if r["assignment_id"] in eligible),None)
    if previous:
        score=action(viewer,"submitQuiz",{k:previous[k] for k in ("assignment_id","task_id","answers")})
        require(score["passed"] and score["total_questions"]>0 and score["attempt_id"]!=previous["id"],"Quiz result did not match the saved answers")
    roll=action(viewer,"generateRecurringTasks",{"rep_onboarding_id":enrollment})
    require(roll["ok"] and action(viewer,"generateRecurringTasks",{"rep_onboarding_id":enrollment})["created"]==0,"Recurring task retry duplicated work")
    require(action(admin,"selectScriptVersion",{"script_doc_id":doc_id,"script_title":"Offline drill","approved_variant":"pdf"})["selection"]["approved_variant"]=="pdf","Approved script was not saved")
    review=action(viewer,"saveSelfReview",{"action":"save_draft","rep_id":rep["id"],"period":"week-1","answers":{"w1-q1":"Offline practice"}})["review"]
    require(review["status"]=="Draft" and review["rep_id"]==rep["id"],"Self-review draft lost its owner")
    keys=["score_introduction","score_reveal","score_assessment","score_secure_positioning","score_offer_close","score_negotiation"]
    args={"rep_id":rep["id"],"rep_name":rep.get("full_name"),"manager_id":owner["id"],"manager_name":owner.get("full_name"),"scores":{k:8 for k in keys}}
    draft=action(admin,"saveCallReview",{"action":"save_draft","review":args})["review"]
    done=action(admin,"saveCallReview",{"action":"complete","review_id":draft["id"],"review":args})["review"]
    require(done["status"]=="Completed","Manager call review did not complete")
    assessment=action(viewer,"saveCallReview",{"action":"submit_self_assessment","review_id":done["id"],"rep_self_assessment":"Specific practice commitment."})["review"]
    require(assessment["rep_self_submitted"],"Rep reflection was not attached")

    standalone=action(admin,"manageRecordedCall",{"action":"create","data":{"title":"Standalone drill","file_uri":upload["file_uri"],"department":"Acquisitions","status":"Draft"}})["recording"]
    require(standalone.get("lead_id") and standalone["part_title"]=="Standalone drill","Legacy create did not attach a playable group")
    # Reproduce the historical persisted shape on this disposable fixture, then run the supported migration.
    with sqlite3.connect(system/"nucleus.sqlite") as db:
        db.execute("UPDATE records SET body=json_remove(body,'$.lead_id','$.part_title') WHERE entity='RecordedCall' AND id=?",(standalone["id"],))
    migration=action(admin,"migrateRecordedCallLeads",{})
    updated=admin.entity("RecordedCall","get",standalone["id"])
    require(migration["migrated"]>=1 and updated["file_uri"]==upload["file_uri"] and updated.get("lead_id"),"Migrated part lost its playable file or group")
    require(action(admin,"migrateRecordedCallLeads",{})["migrated"]==0,"Migration rerun duplicated a group")
    old=action(admin,"monday-performance",{"action":"read"})
    require(old["live_sync_configured"] is False,"Historical Monday view should identify the archive")
    require(action(admin,"geocodeCities",{"cities":[{"name":"Monroe","state":"North Carolina"}]})["coordinates"].get("monroe|north carolina"),"Monroe absent from restored city map")
    for name,route in [("vendorCities","cities.csv"),("vendorTopology","topology.json"),("vendorCountiesHR","counties.json")]:
        result=action(admin,name,{})
        require(result["url"].endswith(route) and result["bytes"]>100000,"Geography handler did not write a valid local asset")
    loom="https://www.loom.com/share/00000000000000000000000000000000"
    require(action(viewer,"getLoomEmbeds",{"urls":[loom]})["results"][loom]["duration"]==73,"Loom training metadata failed")
    require(action(viewer,"postKpiToSlack",{"entry_id":entry_id})["ok"],"KPI post fixture was not acknowledged")

    stamp=str(int(time.time()))
    body=urlencode({"team_id":"TOFFLINE","user_id":"UOFFLINE","text":"title"}).encode()
    signature="v0="+hmac.new(b"offline-signature",b"v0:"+stamp.encode()+b":"+body,hashlib.sha256).hexdigest()
    req=Request(origin+"/integrations/slack/search",data=body,headers={"X-Slack-Request-Timestamp":stamp,"X-Slack-Signature":signature,"Content-Type":"application/x-www-form-urlencoded"})
    with urlopen(req,timeout=5) as response:reply=json.load(response)
    require(reply["response_type"]=="ephemeral","Private Slack search response was unavailable")
    checked.append("slackSearch")

    curriculum=action(admin,"importAcquisitionsCurriculum",{})
    require(curriculum["ok"] and curriculum["total"]>0,"Original curriculum import failed")
    require(action(admin,"importAcquisitionsCurriculum",{})["created"]==0,"Curriculum import retry produced duplicates")
    shells=action(admin,"upsertSopShells",{})
    require(not action(admin,"upsertSopShells",{})["docs_created"] and "sections_created" in shells,"Repeated SOP shell installation created duplicates")
    return checked
