"""Contract checks for FHB's read-only transport and changes during a signed-desk scan."""
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs,urlsplit

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"outputs/FHB Operations Studio/engine"))
from deal_evidence import FEEDS,reconcile_recent_activity,record_index
from leo_http import direct_reader,endpoint
from leo_reader import census


class Response(BytesIO):
    status=200


class Source:
    def __init__(self,items):
        self.items=iter(items)
        self.requests=[]

    def open(self,request,timeout):
        self.requests.append(request)
        answer=next(self.items)
        if isinstance(answer,Exception):raise answer
        return Response(answer)


class LeoReader(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.key=Path(tmp.name)/"read.key"
        self.key.write_text("sample-credential")
        self.key.chmod(0o600)

    def test_direct_and_desktop_share_the_census_contract(self):
        source=Source([b'{"tasks":[],"next_cursor":"opaque + page"}',b'{"tasks":[]}',b'{"deals":[]}'])
        fetch=direct_reader(self.key,opener=source)
        with patch("deal_evidence.read_decisions",return_value={}):
            result=census(fetch)
        self.assertTrue(result["complete"])
        self.assertEqual(result["tasks"],[])
        self.assertEqual([urlsplit(r.full_url).path for r in source.requests],["/v1/tasks","/v1/tasks","/v1/reports/active-deals"])
        self.assertEqual(parse_qs(urlsplit(source.requests[1].full_url).query)["cursor"],["opaque + page"])
        for r in source.requests:
            self.assertEqual(r.get_method(),"GET")
            self.assertEqual(urlsplit(r.full_url).netloc,"api.leo.sm3marketing.com")
            self.assertEqual(r.get_header("X-leo-api-key"),"sample-credential")

    def test_private_credential_and_known_endpoints(self):
        self.key.chmod(0o640)
        with self.assertRaises(ValueError):direct_reader(self.key)
        self.key.chmod(0o600)
        link=self.key.with_name("alternate")
        link.symlink_to(self.key)
        with self.assertRaises(OSError):direct_reader(link)
        with self.assertRaises(ValueError):endpoint("leo_lead_get",{"id":"non-UUID"})
        with self.assertRaises(ValueError):endpoint("other",{})
        with self.assertRaises(ValueError):endpoint("leo_tasks_list",{"url":"https://example.invalid/"})
        for name,_,_,_ in FEEDS.values():
            params={"id":"11111111-1111-4111-8111-111111111111"} if name in ("leo_lead_files_list","leo_lead_showings_list") else {}
            self.assertTrue(endpoint(name,params).startswith("https://api.leo.sm3marketing.com/v1/"))

    def test_confirmed_link_can_read_messages_by_contact(self):
        contact="11111111-1111-4111-8111-111111111111"
        params={"contact_id":contact,"since":"2026-11-27T00:00:00Z","include_logged":"true","limit":40}
        url=urlsplit(endpoint("leo_messages_list",params))
        self.assertEqual(url.path,"/v1/messages")
        self.assertEqual(parse_qs(url.query),{key:[str(value)] for key,value in params.items()})
        with self.assertRaises(ValueError):endpoint("leo_messages_list",{"contact_id":"invalid"})

    def test_rate_limit_recovers_and_denied_access_stays_closed(self):
        def problem(code,wait=None):
            return HTTPError("https://example.invalid",code,"status",{"Retry-After":wait} if wait else {},BytesIO())
        waits=[]
        s=Source([problem(429,"3"),b'{"tasks":[]}'])
        self.assertEqual(direct_reader(self.key,opener=s,sleep=waits.append)("leo_tasks_list",{}),{"tasks":[]})
        self.assertEqual(waits,[3])
        for code in (301,401,403):
            s=Source([problem(code)])
            with self.assertRaisesRegex(RuntimeError,f"HTTP {code}"):direct_reader(self.key,opener=s)("leo_tasks_list",{})
            self.assertEqual(len(s.requests),1)

    def test_a_mid_scan_text_reopens_only_its_own_file(self):
        rows=[{"id":"original","body":"First","createdAt":"2026-01-01T11:00:00Z"}]
        new={"id":"first-change","body":"Second","createdAt":"2026-01-01T12:02:00Z"}
        def state(items):
            return {"complete":True,"record_index":record_index({"texts":items,"calls":[],"notes":[]},"case")}
        for moving in (False,True):
            evidence={"case":state(rows),"other":state([])}
            calls=[]
            def fetch(name,args):
                if name=="leo_messages_list":
                    calls.append(args)
                    one={**new,"leadId":"case"}
                    if moving and len(calls)>1:one["body"]="Third"
                    return {"messages":[one,{**new,"leadId":"unrelated"}]}
                return {"calls":[],"notes":[]}
            with patch("deal_evidence.collect_all",return_value={"case":state(rows+[new])}) as second:
                out=reconcile_recent_activity(fetch,[{"id":"case"},{"id":"other"}],[],{},evidence,"2026-01-01T12:00:00Z")
            self.assertEqual(second.call_args.args[1],[{"id":"case"}])
            self.assertEqual(out["reread"],1)
            self.assertEqual(out["still_changing"],int(moving))
            self.assertEqual(evidence["case"]["complete"],not moving)
            self.assertTrue(evidence["other"]["complete"])
