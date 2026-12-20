"""One fixed loopback refresh. No query language, caller paths or model input."""
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import fcntl
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import signal
import tempfile

if __package__:
    from . import collector, learning, raw
else:
    import collector, learning, raw

ARCHIVE = Path("/var/lib/fhb-brain/archive")
CATALOG = Path("/var/lib/fhb-brain/catalog/index.sqlite")
VAULT = Path("/srv/fhb/repo/vault")
INBOX = Path("/srv/fhb/brain-inbox")
WORKFLOW = "FHBOCIBrain00001"
ADDR = ("127.0.0.1", 8796)
EXECUTION = re.compile(r"[1-9][0-9]{0,18}")
ALLOWED = {"host","x-fhb-refresh","x-fhb-execution","content-length","user-agent",
           "accept","accept-encoding","connection","content-type","cache-control"}
COUNTERS = {"pages","added","duplicates","held","blobs","bytes","blob_attempts","deferred",
            "traversals","due","open_holds","baselines","notes","procedures","events","conflicts",
            "verified_events","pending_events","changed"}
PRICE = re.compile(r"[0-9]{1,12}(?:\.[0-9]{1,2})?")


def check(value):
    if not value:
        raise ValueError("invalid source or request")


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")


def counts(data):
    return {k:v for k,v in data.items() if k in COUNTERS and type(v) is int and v>=0}


def read_case(path):
    """Only pre-reviewed case cards. Never derive facts from a free-form evidence body."""
    check(not path.is_symlink() and path.stat().st_uid in {0,os.geteuid()} and not path.stat().st_mode & 0o027)
    data,_ = learning.safe_read(path,32_768)
    doc=json.loads(data,object_pairs_hook=learning.unique_pairs,parse_constant=lambda _:check(False))
    required={"key","lead_id","title","body","kind","source","as_of","status"}
    check(type(doc) is dict and required<=doc.keys()<=required|{"tags","meta"})
    check(doc["kind"]=="deal" and doc["status"]=="verified")
    lid=collector.uid(doc["lead_id"])
    check(lid and doc["key"]=="case:"+lid and path.name==lid+".json")
    for name,limit in (("title",300),("body",10000),("source",1024),("as_of",50)):
        check(isinstance(doc[name],str) and doc[name].strip() and len(doc[name])<=limit)
    tags,meta=doc.get("tags",[]),doc.get("meta",{})
    check(type(tags) is list and len(tags)<=32 and all(type(t) is str and t.strip() and len(t)<=100 for t in tags))
    check(type(meta) is dict and len(raw.stable(meta))<=16_384)
    plain=raw.stable(doc).decode()
    check(not learning.SECRET.search(plain) and not collector.DANGEROUS.search(plain)
          and raw.scrub(doc)==doc and not re.search(r'(?i)file:|/Users/|https?://[^\s"]*\?',plain))
    if "contract_price" in meta:
        check(type(meta["contract_price"]) is str and PRICE.fullmatch(meta["contract_price"])
              and Decimal(meta["contract_price"])>0)
    doc["as_of"]=learning.timestamp(doc["as_of"])
    return doc


def compatible(doc,src):
    """Cross-check against the current lead and hold on later document or negotiation activity."""
    lid=doc["lead_id"]
    got=src.db.execute("""SELECT content FROM seen WHERE kind='lead' AND lead=? AND rid=?
                          ORDER BY captured DESC,rowid DESC LIMIT 1""",(lid,lid)).fetchone()
    if not got:
        return False
    lead=json.loads(got[0])
    if lead["id"]!=lid or not raw.address(lead):
        return False
    price=doc.get("meta",{}).get("contract_price")
    if price:
        native=lead.get("contractPrice",lead.get("contract_price"))
        if native is None or not PRICE.fullmatch(str(native)) or Decimal(str(native))!=Decimal(price):
            return False
    cutoff=raw.timestamp(doc["as_of"])
    for when,content in src.db.execute(
            """SELECT happened,content FROM seen WHERE rowid IN (
                   SELECT rowid FROM (
                     SELECT rowid,row_number() OVER(PARTITION BY kind,rid ORDER BY captured DESC,rowid DESC) n
                     FROM seen WHERE lead=? AND kind IN ('retrade','file')
                   ) WHERE n=1
               )""",(lid,)):
        row=json.loads(content)
        # Native timestamps may indicate an update to an older record.
        for dt in (when,row.get("updatedAt"),row.get("updated_at")):
            if dt and raw.timestamp(dt)>cutoff:
                return False
    return True


def apply_cases(brain,src,folder):
    learning.folder(folder)
    check(not folder.stat().st_mode & 0o022 and folder.stat().st_uid in {0,os.geteuid()})
    result={"checked":0,"changed":0,"held":0,"unconfirmed":0,"unchanged":0}
    for path in sorted(folder.iterdir()):
        if path.name.startswith(".") or path.suffix!=".json":
            continue
        result["checked"]+=1
        try:
            lid=collector.uid(path.stem)
            check(lid)
            prior=brain.get("case:"+lid)
            if prior:
                check(prior["lead_id"]==lid and prior["kind"]=="deal")
                # A stale or malformed replacement must not keep a now-contradicted
                # old receipt in the reader's results.
                if prior["status"]=="verified" and not compatible(prior,src):
                    prior=dict(prior,status="pending")
                    brain.put(prior)
                    result["unconfirmed"]+=1
            doc=read_case(path)
            if prior:
                check(raw.timestamp(prior["as_of"])<=raw.timestamp(doc["as_of"]))
                check(prior["status"]=="verified" or raw.timestamp(prior["as_of"])<raw.timestamp(doc["as_of"]))
            if not compatible(doc,src):
                if not prior or prior["status"]=="verified":
                    result["unconfirmed"]+=1
                result["held"]+=1
                continue
            write=brain.put(doc)
            result["changed" if write["changed"] else "unchanged"]+=1
        except (ValueError,KeyError,AttributeError,TypeError,InvalidOperation,RecursionError,OverflowError):
            result["held"]+=1
    return result


def atomic_receipt(path,receipt):
    fd,name=tempfile.mkstemp(prefix=".refresh-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(raw.stable(receipt))
            f.flush()
            os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        Path(name).unlink(missing_ok=True)


def run(brain,execution,*,vault=VAULT,inbox=INBOX,archive=ARCHIVE,catalog=CATALOG,collect_enabled=False):
    check(type(execution) is str and EXECUTION.fullmatch(execution) and type(collect_enabled) is bool)
    state=archive/"state"
    for path in (archive,archive/"raw",state,catalog.parent):
        learning.folder(path)
        check(not path.stat().st_mode & 0o022)
    check(state.stat().st_uid==os.geteuid() and not state.stat().st_mode & 0o077)
    for path in (catalog,archive/"raw"/"evidence.sqlite",state/"refresh-receipt.json"):
        check(not path.is_symlink())
    receipt=state/"refresh-receipt.json"
    with os.fdopen(os.open(state/"refresh.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600),"r+b") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if receipt.is_file():
            old=json.loads(receipt.read_bytes())
            if old.get("execution")==execution:
                check(old.get("ok") is True)
                return old
        summary={"execution":execution,"started":stamp(),"collector_enabled":collect_enabled}
        with closing(raw.Archive(archive/"raw")) as src:
            if collect_enabled:
                summary["collector"]=counts(collector.collect(src,state,collector.oracle_reader(),max_pages=8))
            # Never destroy a usable projection when private source files go missing.
            if catalog.exists() and not src.db.execute("SELECT 1 FROM seen WHERE kind='lead' LIMIT 1").fetchone():
                check(not raw.Catalog(catalog).read("SELECT 1 FROM identity LIMIT 1"))
            summary["cases"]=apply_cases(brain,src,archive/"cases")
            summary["learning"]=counts(learning.refresh(brain,vault,inbox))
            check(summary["learning"].get("notes",0)>0)
            src.publish(catalog)
            summary["catalog_leads"]=raw.Catalog(catalog).read("SELECT count(*) AS n FROM identity")[0]["n"]
        summary.update(ok=True,finished=stamp())
        atomic_receipt(receipt,summary)
        return summary


def validate(method,path,headers):
    check(method=="POST" and path=="/internal/refresh" and not headers.defects)
    check(set(k.lower() for k in headers.keys())<=ALLOWED)
    check(all(len(headers.get_all(k))==1 for k in headers.keys()))
    check(headers.get("Host")=="127.0.0.1:8796" and headers.get("Content-Length")=="0")
    check(headers.get("X-FHB-Refresh")==WORKFLOW)
    execution=headers.get("X-FHB-Execution","")
    check(EXECUTION.fullmatch(execution))
    return execution


class Deadline(BaseException):
    pass


def expire(*_):
    raise Deadline()


class Handler(BaseHTTPRequestHandler):
    """One request per connection, private numeric acknowledgements only."""
    timeout=5

    def log_message(self,*args):
        pass

    def send_error(self,code,*args,**kwargs):
        self.reply(code,{"ok":False})

    def reply(self,status,data):
        self.close_connection=True
        body=raw.stable(data)
        self.send_response_only(status)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Connection","close")
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        try:
            check(self.client_address[0]=="127.0.0.1")
            check(self.requestline in ("POST /internal/refresh HTTP/1.1","POST /internal/refresh HTTP/1.0"))
            execution=validate(self.command,self.path,self.headers)
        except ValueError:
            return self.reply(400,{"ok":False})
        try:
            result=self.server.operation(execution)
        except (Exception,Deadline):
            return self.reply(503,{"ok":False})
        return self.reply(200,result)


class Server(HTTPServer):
    def handle_error(self,*args):
        # No source text, HTTP fields, traceback or credential-bearing URLs in logs.
        pass


def main():
    from storage import Brain
    os.umask(0o077)
    enabled=os.environ.get("BRAIN_COLLECT","0")
    check(enabled in {"0","1"})
    brain=Brain(os.environ["BRAIN_WRITER_DSN"])
    signal.signal(signal.SIGALRM,expire)

    def operation(execution):
        signal.alarm(82)
        try:
            return run(brain,execution,collect_enabled=enabled=="1")
        finally:
            signal.alarm(0)

    with Server(ADDR,Handler) as server:
        server.operation=operation
        server.serve_forever()


if __name__=="__main__":
    main()
