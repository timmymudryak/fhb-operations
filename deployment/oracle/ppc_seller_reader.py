"""Add the vendor's exact seller-phone query to the dedicated, read-only PPC service."""
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request,build_opener
import time

from daily_evidence import reader_for_host
from leo_http import BASE,SameOriginOnly,key_from_file,wait_seconds


def ppc_reader_for_host():
    ordinary=reader_for_host()
    transport=build_opener(SameOriginOnly())
    key=key_from_file(Path(os.environ["FHB_LEO_READ_KEY_FILE"]))
    def read(name,query):
        if name!="leo_leads_list" or "phone" not in query:
            return ordinary(name,query)
        if set(query)-{"phone","archived","limit","cursor"} or query.get("archived")!="any":
            raise ValueError("Unexpected seller-phone lookup")
        digits=re.sub(r"[^0-9]","",query["phone"])
        if re.fullmatch(r"1?[0-9]{10}",digits) is None:
            raise ValueError("Invalid seller phone")
        request=Request(BASE+"/leads?"+urlencode({**query,"phone":digits}),headers={"X-Leo-Api-Key":key,"Accept":"application/json"})
        for retry in range(4):
            try:
                with transport.open(request,timeout=45) as response:
                    raw=response.read(6000001)
                    if response.status!=200 or len(raw)>6000000:raise RuntimeError("Incomplete native seller query")
                    answer=json.loads(raw)
                if not isinstance(answer,dict) or not isinstance(answer.get("leads"),list):
                    raise ValueError("Unexpected native seller response")
                return answer
            except HTTPError as exc:
                status=exc.code;hint=exc.headers.get("Retry-After");exc.close()
                if retry==3 or status not in {408,429,500,502,503,504}:raise RuntimeError(f"Exact Leo seller-phone lookup returned HTTP {status}") from None
                time.sleep(wait_seconds(hint,retry))
    return read
