"""Export saved, published, and archived definitions without credentials or execution data."""
import json
import re
import sqlite3

def decoded(value,fallback):
    if value is None:return fallback
    return json.loads(value) if isinstance(value,str) else value

def definition(row,wid,name,exchange,token):
    nodes=decoded(row["nodes"],[])
    bindings=[]
    for node in nodes:
        credentials=node.pop("credentials",{}) or {}
        for kind in sorted(credentials):
            bindings.append({"node":node["name"],"credential_type":kind})
        # The service keeps actual credential values outside workflow definitions.
        # Inline literal authentication material requires a human to replace it with a credential.
        for bucket in ("headerParameters","queryParameters"):
            for field in (node.get("parameters",{}).get(bucket) or {}).get("parameters",[]):
                if str(field.get("name","")).casefold() in {"authorization","x-api-key","api-key","apikey","access_token","client_secret","token","password"}:
                    value=str(field.get("value",""))
                    if value and not value.startswith("={{"):raise ValueError("Inline authentication field needs a credential binding in "+name)
    result={"id":wid,"name":name,"active":False,"nodes":nodes,"connections":decoded(row["connections"],{}),
            "settings":decoded(row["settings"],{}),"pinData":{}}
    if row["description"]:result["description"]=row["description"]
    if row["nodeGroups"]:result["nodeGroups"]=decoded(row["nodeGroups"],[])
    return json.dumps(result,ensure_ascii=False,indent=2).replace(str(exchange),token)+"\n",bindings

def export(path,exchange,token,aliases):
    with sqlite3.connect(path.as_uri()+"?mode=ro",uri=True) as db:
        db.row_factory=sqlite3.Row;db.execute("BEGIN")
        results={}; inventory=[]
        for row in db.execute("select * from workflow_entity order by id"):
            wid=row["id"]
            if not re.fullmatch(r"[\w-]+",wid):raise ValueError("Unexpected native workflow ID")
            name=row["name"];key=aliases.get(wid,wid);prefix="n8n/archived/" if row["isArchived"] else "n8n/"
            file=prefix+key+".json";draft,bindings=definition(row,wid,name,exchange,token);results[file]=draft
            item={"id":wid,"name":name,"definition":file,"archived":bool(row["isArchived"]),
                  "active":bool(row["active"]),"credential_bindings":bindings}
            version=row["activeVersionId"]
            if not version:
                pub=db.execute("select publishedVersionId from workflow_published_version where workflowId=?",(wid,)).fetchone()
                version=pub[0] if pub else None
            if version:
                published=db.execute("select * from workflow_history where workflowId=? and versionId=?",(wid,version)).fetchone()
                if published is None:raise ValueError("Published definition missing for "+name)
                saved,pubbindings=definition(published,wid,published["name"] or name,exchange,token)
                if saved!=draft or bindings!=pubbindings:
                    pubpath="n8n/published/"+key+".json";results[pubpath]=saved
                    item.update(published_definition=pubpath,published_credential_bindings=pubbindings)
                else:item["published_definition"]=file
            else:item["published_definition"]=None
            inventory.append(item)
        if not inventory:raise ValueError("No workflows in the selected n8n database")
        results["deployment/workflows.json"]=json.dumps(inventory,ensure_ascii=False,indent=2)+"\n"
        return results
