import http.client
import json
import re
import shlex
import socket
import subprocess
import time
from pathlib import Path

keydir=Path.home()/'.ssh'
base=['ssh','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','ConnectTimeout=12','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(keydir/'fhb_oracle_known_hosts'),'-i',str(keydir/'fhb-oracle-operations')]
profile=json.loads((keydir/'fhb-cloud-desk.json').read_bytes())
assert re.fullmatch(r'[A-Za-z0-9.-]+',profile['host'])
host='opc@'+profile['host']
with socket.socket() as s:
    s.bind(('127.0.0.1',0))
    port=s.getsockname()[1]
origin='http://127.0.0.1:15797'
with subprocess.Popen(base+['-o','ExitOnForwardFailure=yes','-N','-T','-L',f'127.0.0.1:{port}:127.0.0.1:5797',host],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as tunnel:
    try:
        def req(path,data=None,cookie=None,expected=200):
            c=http.client.HTTPConnection('127.0.0.1',port,timeout=15)
            h={'Host':'127.0.0.1:15797','Origin':origin,'Content-Type':'application/json'}
            if cookie:h['Cookie']=cookie
            c.request('GET' if data is None else 'POST',path,None if data is None else json.dumps(data),h)
            r=c.getresponse(); j=json.loads(r.read()); cookie=(r.getheader('Set-Cookie') or '').split(';')[0]; code=r.status; c.close()
            assert code==expected, code
            return j,cookie
        health = {}
        for i in range(50):
            try:
                health=req('/healthz')[0]
                break
            except (ConnectionRefusedError,ConnectionResetError):
                time.sleep(.2)
        root='/var/lib/fhb-nucleus/system'
        expected=subprocess.check_output(base+[host,'sudo -u fhb-nucleus cat '+root+'/instance.id'],text=True).strip()
        assert health.get('ready') and health['instance']==expected
        cmd=['sudo','-u','fhb-nucleus','env','FHB_NUCLEUS_ORIGIN='+origin,'python3','-B',root+'/manage.py','issue','--system',root,'--email','tim@fasthomesell.com']
        match=re.fullmatch(re.escape(origin)+r'/#fhb_ticket=([A-Za-z0-9_-]{35,100})',subprocess.check_output(base+[host,shlex.join(cmd)],text=True).strip())
        assert match
        ok,cookie=req('/local/exchange',{'ticket':match.group(1)})
        try:
            who=req('/local/me',cookie=cookie)[0]
            assert who['email']=='tim@fasthomesell.com' and who['role']=='admin'
            print(json.dumps({'existing_ssh_key':True,'remote_instance_matched':True,'existing_Tim_profile':'admin','one_use_ticket':True}))
        finally:
            req('/local/logout',{},cookie=cookie)
    finally:tunnel.terminate()
