"""Read FHB's Leo API on a host with its own read-scoped credential."""
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import stat
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

BASE = "https://api.leo.sm3marketing.com/v1"
ROUTES = {
    "leo_users_list": ("users", {"status"}),
    "leo_tasks_list": ("tasks", {"lead_id","status","limit","cursor"}),
    "leo_leads_list": ("leads", {"archived", "updated_since", "limit", "cursor"}),
    "leo_contacts_list": ("contacts", {"updated_since", "limit", "cursor"}),
    "leo_contact_get": ("contacts/{id}", set()),
    "leo_reports_active_deals": ("reports/active-deals", set()),
    "leo_lead_get": ("leads/{id}", set()),
    "leo_notes_list": ("notes", {"lead_id","updated_since","limit","cursor"}),
    "leo_messages_list": ("messages", {"lead_id","contact_id","direction","since","updated_since","include_logged","limit","cursor"}),
    "leo_calls_list": ("calls", {"lead_id","since","include","limit","cursor"}),
    "leo_lead_files_list": ("leads/{id}/files", set()),
    "leo_appointments_list": ("appointments", {"lead_id","from","limit","cursor"}),
    "leo_lead_showings_list": ("leads/{id}/showings", set()),
    "leo_retrades_list": ("retrades", {"lead_id","limit","cursor"}),
}


class SameOriginOnly(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # The documented API has a fixed host. Do not forward a credential to a redirect.
        return None


def key_from_file(path):
    fd=os.open(Path(path).expanduser(),os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode & 0o077:
            raise ValueError("The Leo read credential must be a private file owned by the runner.")
        data=stream.read(4097).strip()
    if not 0<len(data)<=4096 or not all(33<=c<=126 for c in data):
        raise ValueError("The Leo read credential is empty or malformed.")
    return data.decode("ascii")


def endpoint(name, params):
    if name not in ROUTES:
        raise ValueError("Unexpected Leo read.")
    route,allowed=ROUTES[name]
    params=dict(params)
    if "{id}" in route:
        route=route.format(id=str(UUID(params.pop("id"))))
    if set(params)-allowed:
        raise ValueError("Unexpected parameter for the Leo read.")
    for field in ("lead_id","contact_id"):
        if field in params:
            params[field]=str(UUID(params[field]))
    return BASE+"/"+route+("?"+urlencode(params) if params else "")


def wait_seconds(hint, attempt):
    default=(5,15,30)[attempt]
    if hint:
        try:
            delay=float(hint) if hint.isdigit() else (parsedate_to_datetime(hint)-datetime.now(timezone.utc)).total_seconds()
            if delay>120:raise RuntimeError("Leo requested a longer wait. The scheduler will retry the capture.")
            return max(1,delay)
        except (TypeError,ValueError,OverflowError):
            pass
    return default


def direct_reader(path, *, opener=None, sleep=time.sleep):
    return authenticated_reader({"X-Leo-Api-Key":key_from_file(path)}, opener, sleep)


def desktop_full_page_reader():
    """Retry a clipped desktop tool response through the same Leo account and origin."""
    try:
        import tomllib
    except ImportError:  # The installed macOS Python 3.9 includes pip's TOML reader.
        from pip._vendor import tomli as tomllib
    connection=tomllib.loads((Path.home()/".codex/config.toml").read_text(encoding="utf-8"))["mcp_servers"]["leo"]
    origin=urlsplit(connection["url"])
    if (origin.scheme,origin.netloc)!=(urlsplit(BASE).scheme,urlsplit(BASE).netloc):
        raise ValueError("The configured Leo connection is not on the authorized API host.")
    bearer=connection.get("http_headers",{}).get("Authorization","")
    if not bearer.startswith("Bearer ") or not bearer[7:].strip():
        raise ValueError("The configured Leo connection has no reusable authorization.")
    return authenticated_reader({"Authorization":bearer}, None, time.sleep)


def authenticated_reader(headers, opener, sleep):
    transport=opener or build_opener(SameOriginOnly())

    def fetch(name, args):
        url=endpoint(name,args)
        request=Request(url,method="GET",headers={"Accept":"application/json",**headers})
        for attempt in range(4):
            try:
                with transport.open(request,timeout=55) as response:
                    if response.status!=200:raise RuntimeError("Unexpected Leo response status.")
                    body=response.read(32*1024*1024+1)
                    if len(body)>32*1024*1024:raise ValueError("Leo returned too much data in one page.")
                    result=json.loads(body)
                    if not isinstance(result,dict):raise ValueError("Leo returned an unexpected response.")
                    return result
            except HTTPError as error:
                status=error.code
                retry_after=error.headers.get("Retry-After") if error.headers else None
                error.close()
                if status not in {408,429,500,502,503,504} or attempt==3:
                    raise RuntimeError(f"Leo returned HTTP {status} for {name}.") from None
                sleep(wait_seconds(retry_after,attempt))
            except (URLError,TimeoutError,ConnectionError):
                if attempt==3:
                    raise RuntimeError(f"The Leo read timed out or could not connect for {name}.") from None
                sleep(wait_seconds(None,attempt))
    return fetch
