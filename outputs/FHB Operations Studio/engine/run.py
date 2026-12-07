import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
from flows import FLOWS, REPORTS
from leo_reader import capture
from paths import ROOT, RUNTIME, STATE, EXCHANGE, vault, atomic
from prepare import packet, ai_input

def utc(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
def read_json(p): return json.loads(p.read_text())
def save_json(p,obj): atomic(p,json.dumps(obj,ensure_ascii=False,indent=2)+'\n')

def n8n(*args):
    env=os.environ.copy()
    env.update(PATH=str(RUNTIME/'node/bin')+os.pathsep+env.get('PATH',''),N8N_USER_FOLDER=str(RUNTIME/'n8n-data'),
               N8N_DIAGNOSTICS_ENABLED='false',N8N_LISTEN_ADDRESS='127.0.0.1',GENERIC_TIMEZONE='America/Los_Angeles')
    # A normal editor session can keep its own task broker running on the default port.
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));env['N8N_RUNNERS_BROKER_PORT']=str(sock.getsockname()[1])
    env['N8N_RESTRICT_FILE_ACCESS_TO']=str(EXCHANGE)
    cmd=[os.environ.get('FHB_N8N_BINARY') or str(RUNTIME/'n8n-runtime/node_modules/.bin/n8n'),*args]
    # The Oracle micro instance may need more time for a cold native worker to start.
    timeout = 420 if env.get("FHB_CLOUD_SYSTEM") else 210
    result=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=timeout)
    if result.returncode:
        useful=[l for l in (result.stdout+'\n'+result.stderr).splitlines() if any(k in l.lower() for k in ('error','forbidden','missing','failed','denied','invalid','not allowed')) and len(l)<480]
        raise RuntimeError('n8n '+args[0]+' failed. '+(' '.join(useful[-3:])[:650] or 'Check the native workflow execution.'))
    return result.stdout

def model_ready():
    try:
        with urllib.request.urlopen('http://127.0.0.1:5796/v1/models',timeout=2) as response:
            models=json.load(response).get('data',[])
            return any(x.get('id')=='fhb-local' for x in models)
    except (OSError,ValueError): return False

def start_model():
    if model_ready():return None
    pth=RUNTIME/'local-ai'
    if not (pth/'model/FHB-draft.gguf').is_file():raise RuntimeError('Local model is missing from FHB Tools.')
    with socket.socket() as sock:
        if sock.connect_ex(('127.0.0.1',5796))==0: raise RuntimeError('Another service occupies the local model port (5796).')
    p=subprocess.Popen([str(pth/'bin/llama-server'),'-m',str(pth/'model/FHB-draft.gguf'),'--offline','--no-webui',
                        '--host','127.0.0.1','--port','5796','--alias','fhb-local','-c','4096','-np','1'],
                       stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    for _ in range(120):
        if model_ready(): return p
        if p.poll() is not None:raise RuntimeError('Local AI failed to start.')
        time.sleep(.5)
    p.terminate();p.wait(timeout=10);raise RuntimeError('Local AI startup timed out.')

@contextmanager
def lock():
    STATE.mkdir(parents=True,exist_ok=True)
    with (STATE/'refresh.lock').open('a+') as f:
        try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError('Another FHB refresh is running. Its reports will appear when it finishes.')
        yield

def render(keys,batch,out_path):
    rendered={}
    owner_desk=None
    for key in keys:
        print('Running '+FLOWS[key][0]+'…', flush=True)
        n8n('execute','--id='+FLOWS[key][1])
        path=EXCHANGE/'out'/(key+'.md')
        text=path.read_text()
        if not text.startswith('<!-- fhb-generated '+batch+' -->\n') or '# '+FLOWS[key][2]+'\n' not in text:
            raise RuntimeError('Could not verify the new '+key+' output.')
        rendered[key]=text
        if key=='deals':
            owner_desk=read_json(EXCHANGE/'out/signed-owner-desk.json')
            if owner_desk.get('schema')!=1 or owner_desk.get('batch')!=batch or not isinstance(owner_desk.get('files'),list):
                raise RuntimeError('Owner decisions did not match the signed-deal report run.')
    backup_dir=STATE/'recovered-report-edits'
    manifest=STATE/'published.json'
    history=read_json(manifest) if manifest.exists() else {}
    # Verify all outputs before updating any vault pages.
    for key,text in rendered.items():
        path=out_path/(FLOWS[key][2]+'.md')
        if path.exists():
            old=path.read_bytes(); digest=hashlib.sha256(old).hexdigest()
            if not old.startswith(b'<!-- fhb-generated '):
                raise RuntimeError('Existing personal note has the same name: '+str(path))
            if history.get(key)!=digest:
                backup=backup_dir/(batch+'-'+key+'.md')
                atomic(backup,old.decode('utf-8'))
                print('Preserved previous report edits at '+str(backup),flush=True)
    if owner_desk is not None:
        save_json(out_path/'Signed deal owner decisions.json',owner_desk)
    for key,text in rendered.items():
        atomic(out_path/(FLOWS[key][2]+'.md'),text)
        history[key]=hashlib.sha256(text.encode()).hexdigest()
    save_json(manifest,history)
    return history

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('action',choices=['desk','ai','handoffs','new-handoff','serve-ai'])
    ap.add_argument('--saved',action='store_true',help='Use the dated Leo snapshot without attempting a live read')
    opt=ap.parse_args();v=vault(); ops=v/'FHB Operations'
    if opt.action=='serve-ai':
        p=start_model()
        if p:
            print('Local AI is ready. Keep this window open while testing in n8n.',flush=True)
            try:p.wait()
            finally:
                if p.poll() is None:p.terminate()
        else: print('Local AI is already running.')
        return
    if opt.action=='new-handoff':
        from urllib.parse import urlencode
        folder=ops/'Inbox/Handoffs';folder.mkdir(parents=True,exist_ok=True)
        stamp=datetime.now().strftime('%Y-%m-%d %H%M%S')
        name='Handoff '+stamp+' '+uuid.uuid4().hex[:4]
        new=folder/(name+'.md')
        with new.open('x') as f:f.write((ops/'Templates/Handoff intake template.md').read_text().replace('{{title}}',name))
        subprocess.run(['open','obsidian://open?'+urlencode({'vault':v.name,'file':str(new.relative_to(v).with_suffix(''))})],check=True)
        print(new);return
    with lock():
        now=utc();batch=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:6]
        output=ops/'Reports';output.mkdir(parents=True,exist_ok=True)
        (EXCHANGE/'out').mkdir(parents=True,exist_ok=True)
        service=None
        try:
            if opt.action=='ai':
                keys=['ai']; pack=ai_input(batch,now);save_json(EXCHANGE/'input/ai.json',pack);service=start_model()
                source='Local question and playbook excerpts'
            elif opt.action=='handoffs':
                from prepare import intake_records
                keys=['handoffs'];save_json(EXCHANGE/'input/handoffs.json',dict(prepared=now,batch=batch,intake=intake_records(v)))
                source='Current vault notes'
            else:
                sourcefile=STATE/'sources/leo.json'
                source='Fresh Leo read'
                if opt.saved:
                    leo=read_json(sourcefile);source='Saved Leo snapshot requested'
                else:
                    print('Reading Leo’s open tasks and transaction desk…',flush=True)
                    try:leo=capture()
                    except (RuntimeError,ValueError,OSError,TimeoutError) as err:
                        if not sourcefile.is_file():raise
                        leo=read_json(sourcefile);source='Saved Leo snapshot after live read unavailable'
                        print(source+'. Original capture: '+leo['captured_at']+'. '+str(err)[:160],flush=True)
                    else:save_json(sourcefile,leo)
                master=packet(leo,batch,now,source)
                keys=list(REPORTS)
                for key in keys:
                    fields=FLOWS[key][3]
                    save_json(EXCHANGE/'input'/(key+'.json'),{**{k:master[k] for k in fields},'batch':batch,'prepared':now,'sourceMode':source})
            hashes=render(keys,batch,output)
            record=dict(run=batch,time=now,action=opt.action,source=source,reports={k:hashes[k] for k in keys})
            if opt.action=='desk':record.update(leo_at=leo['captured_at'],tasks=len(leo['tasks']),deals=len(leo['deals']))
            save_json(STATE/'receipts'/(batch+'.json'),record)
            print('Published '+str(len(keys))+' verified report(s) in '+str(output),flush=True)
        finally:
            if service and service.poll() is None:
                service.terminate()
                try:service.wait(timeout=10)
                except subprocess.TimeoutExpired:service.kill();service.wait()

if __name__=='__main__':
    try:main()
    except Exception as exc:
        print('FHB operations: '+str(exc),file=sys.stderr);sys.exit(1)
