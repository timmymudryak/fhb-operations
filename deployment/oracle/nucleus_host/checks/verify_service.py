"""Read-only acceptance checks. Only this test's ephemeral auth tickets and sessions are issued and revoked."""
import hashlib
import http.client
import json
import os
import sqlite3
import sys
from pathlib import Path

root = Path('/var/lib/fhb-nucleus/system')
sys.path.insert(0, str(root))
from manage import issue

host = '127.0.0.1:15797'
origin = 'http://' + host

def request(path, data=None, cookie=None, header=None, expected=200):
    con = http.client.HTTPConnection('127.0.0.1',5797,timeout=30)
    hdr = {'Host':host,'Origin':origin,'Content-type':'application/json',**(header or {})}
    if cookie: hdr['Cookie'] = cookie
    con.request('POST' if data is not None else 'GET',path,None if data is None else json.dumps(data),hdr)
    resp = con.getresponse()
    content = resp.read(); code = resp.status
    sess = (resp.getheader('Set-Cookie') or '').split(';')[0]
    ct = resp.getheader('Content-Type') or ''
    con.close()
    if code != expected: raise ValueError('Unexpected HTTP status %d on %s' % (code, path.split('?')[0].split('/local/media/')[0]))
    return (json.loads(content) if 'application/json' in ct else content),sess

assert request('/healthz')[0]['instance'] == (root/'instance.id').read_text().strip()
assert b'<html' in request('/')[0]
request('/local/me',expected=401)
with sqlite3.connect(str(root/'nucleus.sqlite')+'',timeout=10) as db:
    accounts = dict(db.execute("SELECT json_extract(body,'$.email'),json_extract(body,'$.role') from records where entity='User' AND coalesce(json_extract(body,'$.status_pending_deletion'),0)=0"))
    recordings = list(db.execute("SELECT r.id,m.disk_key,m.byte_count FROM records r JOIN media m ON json_extract(r.body,'$.file_uri')=m.uri WHERE r.entity='RecordedCall' ORDER BY r.id"))
assert accounts.get('tim@fasthomesell.com') == 'admin'
out = {'roles_verified':{},'playback_ranges':0,'cloud_reports':{},'report_failures':{},'cross_user_rejection':False}
sample_grant = ''
for email, role in sorted(accounts.items(),key=lambda e:e[1]!='admin'):
    ticket=issue(root,email)
    res,cookie=request('/local/exchange',{'ticket':ticket})
    assert cookie.startswith('fhb_session=') and res['ok']
    try:
        request('/local/exchange',{'ticket':ticket},expected=401)
        user=request('/local/me',cookie=cookie)[0]
        assert user['email'].lower() == email.lower() and user['role']==role
        out['roles_verified'][role]=out['roles_verified'].get(role,0)+1
        if role=='admin':
            assert request('/local/version',cookie=cookie)[0]['guardedEdits']
            request('/local/original-training',cookie=cookie)
            for rid,key,total in recordings:
                signed=request('/local/functions/getRecordingMediaUrl',{'recordingId':rid},cookie)[0]['signed_url']
                assert signed.startswith('/local/media/')
                chunk=request(signed,cookie=cookie,header={'Range':'bytes=0-31'},expected=206)[0]
                with (root/'media'/key).open('rb') as f: assert f.read(32)==chunk
                sample_grant=signed
                out['playback_ranges']+=1
            for name in ['signed','inventory','library','portfolio','signeddraft','tasks','handoffs','finance','marketing','health','training','sourceaudit']:
                try:
                    obj=request('/local/operations?desk='+name,cookie=cookie)[0]
                    assert obj['code']==name and obj['markdown']
                    out['cloud_reports'][name]=len(obj.get('pages',[])) if name=='library' else hashlib.sha256(obj['markdown'].encode()).hexdigest()
                except ValueError as e: out['report_failures'][name]=str(e)
        else:
            request('/local/original-training',cookie=cookie,expected=403)
            request('/local/drive-status',cookie=cookie,expected=403)
            request(sample_grant,cookie=cookie,expected=403)
            out['cross_user_rejection']=True
    finally:
        request('/local/logout',{},cookie)
        request('/local/me',cookie=cookie,expected=401)
assert out['playback_ranges']==len(recordings)>0 and out['cross_user_rejection'] and len(out['roles_verified'])>=2
print(json.dumps(out,sort_keys=True))
