"""Read the Leo operating census and source evidence through the authorized connector."""
from contextlib import contextmanager
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

class ReadRateLimit(RuntimeError):
    def __init__(self, seconds):
        super().__init__("Leo requested a delay before the next inventory read")
        self.seconds = seconds


class ProfileNotFound(RuntimeError):
    pass


@contextmanager
def desktop_reader(*, portfolio=False):
    from deal_evidence import READS
    binary = shutil.which("codex") or "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
    p = subprocess.Popen([binary, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True, bufsize=1)
    messages = queue.Queue()
    def read():
        for line in p.stdout:
            try:
                messages.put(json.loads(line))
            except ValueError:
                continue
        messages.put(None)
    threading.Thread(target=read, daemon=True).start()
    serial = 0
    def send(obj):
        p.stdin.write(json.dumps(obj) + "\n")
        p.stdin.flush()
    def rpc(method, params):
        nonlocal serial
        serial += 1
        send({"jsonrpc":"2.0","id":serial,"method":method,"params":params})
        end = time.monotonic() + 65
        while time.monotonic() < end:
            try:
                obj = messages.get(timeout=max(.1, end-time.monotonic()))
            except queue.Empty:
                break
            if obj is None:
                raise RuntimeError("The local connector closed before returning the census.")
            if obj.get("id") == serial and ("result" in obj or "error" in obj):
                if "error" in obj:
                    raise RuntimeError(f"Local connector could not complete {method}.")
                return obj["result"]
        raise TimeoutError(f"Local connector timed out during {method}.")
    try:
        rpc("initialize", {"clientInfo":{"name":"fhb-operations","version":"1"},"capabilities":{"experimentalApi":True}})
        send({"method":"initialized"})
        inventory = rpc("mcpServerStatus/list", {"serverName":"leo","limit":50})
        if not any(x["name"]=="leo" for x in inventory.get("data",[])):
            raise RuntimeError("The existing Leo connector is unavailable.")
        thread = rpc("thread/start", {"ephemeral":True,"cwd":str(Path(__file__).resolve().parents[3]),
                                      "approvalPolicy":"never","sandbox":"read-only"})["thread"]["id"]
        full_page_reader = None
        def fetch(name, args):
            nonlocal full_page_reader
            allowed = {"leo_tasks_list", "leo_reports_active_deals"} | READS
            if portfolio:
                allowed |= {"leo_leads_list", "leo_contacts_list", "leo_contact_get"}
            if name not in allowed:
                raise ValueError("Unexpected Leo read")
            for attempt in range(4):
                answer = rpc("mcpServer/tool/call", {"threadId":thread,"server":"leo","tool":name,"arguments":args})
                if not answer.get("isError"):
                    if answer.get("structuredContent") is not None:
                        return answer["structuredContent"]
                    try:
                        return json.loads(answer["content"][0]["text"])
                    except json.JSONDecodeError:
                        # A large, successful Leo tool result can be clipped mid-record.
                        # Fetch the complete page before accepting any rows from it.
                        if full_page_reader is None:
                            from leo_http import desktop_full_page_reader
                            full_page_reader = desktop_full_page_reader()
                        return full_page_reader(name, args)
                problem = str(answer.get("content", "" )).lower()
                if portfolio and ("429" in problem or "rate limit" in problem):
                    wait = re.search(r"retry in (\d+) seconds?", problem)
                    raise ReadRateLimit(int(wait[1]) if wait else 30)
                if portfolio and ("answered 404" in problem or "not found" in problem):
                    raise ProfileNotFound("Leo could not return this profile")
                transient = any(x in problem for x in ("429", "too many", "rate limit", "temporarily", "timed out", "502", "503", "504"))
                if not transient or attempt == 3:
                    raise RuntimeError(f"Leo could not complete {name}.")
                time.sleep((10, 25, 45)[attempt])
        yield fetch
    finally:
        p.terminate()
        try: p.wait(timeout=5)
        except subprocess.TimeoutExpired: p.kill(); p.wait()


def census(fetch, details=None):
    from deal_evidence import collect_all, read_decisions, reconcile_recent_activity
    from paths import FOUNDATION
    started = datetime.now(timezone.utc).isoformat()
    tasks, seen, cursors, cursor = [], set(), set(), None
    while True:
        args = {"status":"open","limit":200}
        if cursor: args["cursor"] = cursor
        page = fetch("leo_tasks_list",args)
        for row in page["tasks"]:
            if row["id"] in seen: raise RuntimeError("The paginated Leo task queue changed during the read. Refresh again.")
            seen.add(row["id"])
            if row.get("completed_at"): raise ValueError("Leo returned a completed task to the open queue")
            tasks.append(dict(id=row["id"],lead_id=row.get("lead_id"),title=row["title"],
                              owners=[o["name"] for o in row.get("owners",[]) if o.get("name")],
                              due_at=row.get("due_at"),source=row.get("source")))
        cursor = page.get("next_cursor")
        if not cursor: break
        if cursor in cursors: raise RuntimeError("Repeated Leo task cursor.")
        cursors.add(cursor)
    deals=[]
    for row in fetch("leo_reports_active_deals",{})["deals"]:
        deals.append(dict(id=row["lead_id"],address=row["address"],stage=row["stage"],parked=row["stuck"],
                          dispo=(row.get("dispo_rep") or {}).get("name"),tc=(row.get("tc") or {}).get("name"),
                          target=row.get("closing_date"),contract_date=row.get("contract_date"),exit=row.get("deal_type")))
    if len({d["id"] for d in deals})!=len(deals):
        raise ValueError("A signed deal appeared twice in the transaction census")
    history = read_decisions(FOUNDATION/"evidence/signed-next-actions")
    watched = {k for k,row in history.items() if row.get("monitoring")!="released"}
    outside, fetched, failed = [], {}, {}
    for key in sorted(watched-{d["id"] for d in deals}):
        deal=dict(id=key,address=history[key].get("address") or "Previously reviewed Leo file",stage=None,
                  parked=False,dispo=None,tc=None,target=None,contract_date=None,exit=None,outside_signed_desk=True)
        try:
            source=fetch("leo_lead_get",{"id":key})
            if source.get("lead_id")!=key:raise ValueError("Leo returned a different file")
            raw=source["lead"]
            owners=source.get("owners") or {}
            deal.update(address=source.get("property_address") or deal["address"],stage=(source.get("stage") or {}).get("name"),
                        dispo=(owners.get("dispositions") or {}).get("name"),tc=(owners.get("transaction_coordinator") or {}).get("name"),
                        contract_date=raw.get("contract_date"),target=raw.get("closing_date"))
            fetched[key]=source
        except (KeyError,ValueError,RuntimeError,TimeoutError):
            failed[key]={"schema":1,"complete":False,"reason":"The previously reviewed file could not be verified in Leo."}
        outside.append(deal)
    available=deals+[d for d in outside if d["id"] not in failed]
    evidence = collect_all(fetch, available, tasks, details, watched, fetched)
    activity=reconcile_recent_activity(fetch,available,tasks,details,evidence,started)
    from linked_correspondence import apply_links
    apply_links(fetch, FOUNDATION/"evidence/signed-source-links.json", details, evidence)
    evidence.update(failed)
    return dict(schema=1, deal_evidence=evidence, activity_check=activity, source="Leo open tasks and active deals desk", started_at=started,
                captured_at=datetime.now(timezone.utc).isoformat(), complete=True,tasks=tasks,deals=deals,previously_reviewed_outside=outside)


@contextmanager
def reader(*, portfolio=False):
    keyfile=os.environ.get("FHB_LEO_READ_KEY_FILE")
    if keyfile:
        from leo_http import direct_reader
        yield direct_reader(Path(keyfile))
    else:
        with desktop_reader(portfolio=portfolio) as fetch:
            yield fetch


def capture(details=None):
    with reader() as fetch:
        return census(fetch,details)
