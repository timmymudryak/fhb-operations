"""Send changed FHB evidence to the two owners' existing Slack conversation."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime,timedelta,timezone
from urllib.request import Request, build_opener
from uuid import UUID, uuid5, NAMESPACE_URL
from zoneinfo import ZoneInfo

from cris_handoffs import HOLD, SHOW, STOP, YES, instant, explicit_slot, pages, seller_result, visit_candidates, visit_result
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'outputs/FHB Operations Studio/engine'))
from leo_http import SameOriginOnly,direct_reader
from record_upkeep import ASK,seller_pairs,TC_RECEIPTS,PLATFORM,property_zone,safe_confirmation,tc_snapshot,tc_evidence,fresh_slot,reconcile_showing,write_showing
TEAM="T06GCSTE2UX"
TIM="U0AEB0ATT89"
DM="D0AEB0BL9KK"
PT=ZoneInfo("America/Los_Angeles")
def read(path, default=None):
    return json.loads(path.read_text()) if path.is_file() else default

def save(path,data):
    with tempfile.NamedTemporaryFile(mode="w",dir=path.parent,delete=False) as out:
        json.dump(data,out);out.flush();os.fsync(out.fileno())
    os.replace(out.name,path)

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()

def issue(owner,summary,lid=None,address=None):
    return {"owner":owner,"summary":summary,"lead":lid,"address":address}

def scan(fetch,previous,now,board_data=None):
    since=(instant(previous["checked"])-timedelta(minutes=5) if previous else now-timedelta(days=3))
    board_data=board_data or fetch('leo_reports_active_deals',{})
    board={r['lead_id']:r for r in board_data['deals']}
    visits=pages(fetch,'leo_appointments_list',{'from':now.isoformat(),'limit':200},'appointments')
    signals=previous.get('signals',{}).copy()
    for tool,field in [('leo_messages_list','messages'),('leo_notes_list','notes')]:
        args={'updated_since':since.isoformat(),'limit':200}
        for r in pages(fetch,tool,args,field):
            k=field+':'+r['id']; signals.pop(k,None)
            lid=r.get('leadId') or r.get('lead_id')
            body=r.get('body') or ''
            if lid not in board:continue
            if field=='messages' and r.get('direction')=='outbound' and SHOW.search(body) and ASK.search(body):
                if not r.get('logged') and not r.get('isReaction'):
                    signals[k]={'id':r['id'],'lead':lid,'body':body,'contact':r.get('contactId'),'source':'dialogue','created':r['createdAt']}
            if not SHOW.search(body):continue
            if field=='messages' and (r.get('direction')!='inbound' or r.get('logged') or r.get('isReaction')):continue
            if not (YES.search(body) or STOP.search(body)):continue
            signals[k]={'id':r['id'],'lead':lid,'body':body,'contact':r.get('contactId'),'source':field,'created':r.get('createdAt') or r.get('created_at') or now.isoformat()}
    signals={k:r for k,r in signals.items() if r['lead'] in board and instant(r['created'])>=now-timedelta(days=35)}
    first=previous.get('first',{})
    active={lid:first.get(lid,now.isoformat() if previous else None) for lid in board}
    report={'checked':now.isoformat(),'first':active,'signals':signals,'sellers':{},'showings':{},'issues':{},'reads_incomplete':[],'ambiguous_showings':0,'board_count':len(board)}
    for lid,row in board.items():
        day=row.get('contract_date') or ''
        observed=instant(active[lid])
        recent=(day and day>=(now-timedelta(days=7)).date().isoformat()) or (observed and observed>=now-timedelta(days=7))
        apps=[r for r in visits if r.get('leadId')==lid and SHOW.search((r.get('title') or '')+' '+(r.get('notes') or ''))]
        candidates=[r for r in signals.values() if r['lead']==lid]
        if not (recent or apps or candidates):continue
        try:
            profile=fetch('leo_lead_get',{'id':lid})
            if profile.get('lead_id')!=lid:raise ValueError('Wrong property')
            if recent:
                seller=seller_result(fetch,row,profile,active[lid])
                report['sellers'][lid]=seller
                if seller['state']=='Check contact hold' or (seller['state'] in {'Connected call only','Text not recorded'} and seller.get('clock') != 'first observed on the signed board'):
                    label=seller.get('clock')
                    summary=seller['summary']+(' Clock starts at '+label+'.' if label else '')
                    report['issues']['seller:'+lid]=issue(seller['owner'],summary,lid,row['address'])
            if not (apps or candidates):continue
            zone=property_zone(profile['lead'])
            if not zone:
                report['ambiguous_showings']+=1
                continue
            people={profile['contact']['id']}|{c.get('contact_id') for c in profile.get('related_contacts',[]) if c.get('role') in {'realtor','agent','seller','buyer'}}
            trusted=[r for r in candidates if r['source']=='notes' or (r['source']=='messages' and r.get('contact') in people)]
            dialogue=[r for r in candidates if r['source']=='dialogue' and r['contact']==profile['contact']['id'] and ASK.search(r['body'])
                      and instant(r['created'])>=now-timedelta(days=30) and (explicit_slot(r['body'],zone,r['created']) or now-timedelta(days=1))>=now]
            paired=[]
            if dialogue:
                since_request=min(instant(r['created']) for r in dialogue)-timedelta(minutes=1)
                thread=pages(fetch,'leo_messages_list',{'lead_id':lid,'since':since_request.isoformat(),'limit':100},'messages')
                paired=seller_pairs(thread,lid,profile['contact']['id'],zone,now)

            slots,unknown=visit_candidates(apps,trusted,zone,now)
            report['ambiguous_showings']+=unknown
            if not (slots or paired):continue
            native=fetch('leo_lead_showings_list',{'id':lid})['showings']
            for entry in paired:
                at=instant(entry['at'])
                entry['state']=visit_result(at,native,zone,now)
                report['showings'][lid+':'+entry['at']]=entry
            for at,source,reference in slots:
                key=lid+':'+at.isoformat()
                uncertain=any(STOP.search(r['body']) and instant(r['created'])<=at and
                    (r['id']!=reference) and (not explicit_other_date(r['body'],zone,at)) for r in trusted)
                state='Verify cancellation or new time' if uncertain else visit_result(at,native,zone,now)
                evidence=next((a for a in apps if a['id']==reference),None)
                if evidence:
                    body=(evidence.get('title') or '')+' '+(evidence.get('notes') or '')
                    recorded=evidence.get('createdAt')
                    primary=False
                else:
                    evidence=next(r for r in trusted if r['id']==reference)
                    body=evidence['body']
                    recorded=evidence['created']
                    primary=evidence['source']=='messages' and evidence['contact']==profile['contact']['id']
                platform=PLATFORM.search(body)
                entry={'state':state,'at':at.isoformat(),'lead':lid,'zone':zone.key,'source':source,'ref':reference,
                       'recorded':recorded,'approval':bool(recorded and safe_confirmation(body,primary)),
                       'platform':platform.group(0) if platform else None}
                # Prefer the source that actually documents seller or platform approval.
                prior=report['showings'].get(key)
                if not prior or (entry['approval'] and not prior['approval']):report['showings'][key]=entry
        except (KeyError,ValueError,RuntimeError,TimeoutError,OSError,TypeError) as error:
            report['reads_incomplete'].append(lid)
            for k,v in previous.get('issues',{}).items():
                if v.get('lead')==lid and not k.startswith('show:'):report['issues'][k]=v
    return report

def refresh_checklists(folder,fetch,board,now):
    path=folder/'tc-checklists.json'
    previous=read(path,{})
    snapshot=tc_snapshot(board,previous,now)
    rebuild=not previous.get('reconciled') or now-instant(previous['reconciled'])>=timedelta(days=1)
    cutoff=now-timedelta(days=30)
    since=cutoff if rebuild else max(cutoff,instant(previous['checked'])-timedelta(minutes=5))
    notes=pages(fetch,'leo_notes_list',{'updated_since':since.isoformat(),'limit':200},'notes')
    receipts={} if rebuild else {k:v for k,v in previous.get('notes',{}).items() if instant(v['createdAt'])>=cutoff}
    for row in notes:
        receipts.pop(row['id'],None)
        if row.get('leadId') not in snapshot['files'] or not row.get('createdAt') or instant(row['createdAt'])<cutoff:continue
        if not any(re.fullmatch(p+r'[.!]?',(row.get('body') or '').strip(),re.I) for _,p in TC_RECEIPTS):continue
        receipts[row['id']]={k:row[k] for k in ('id','leadId','createdAt','body')}
    snapshot['notes']=receipts
    snapshot['reconciled']=now.isoformat() if rebuild else previous['reconciled']
    by_lead={}
    for note in receipts.values():by_lead.setdefault(note['leadId'],[]).append(note)
    appointments=pages(fetch,'leo_appointments_list',{'from':now.isoformat(),'limit':200},'appointments')
    snapshot['supported_open_steps']=tc_evidence(snapshot,by_lead,appointments,now)
    save(path,snapshot)
    return snapshot


def maintain_showings(folder,fetch,report,now):
    path=folder/'showing-write-receipts.json'
    ledger=read(path,{})
    for slot in report['showings'].values():
        if slot['lead'] in report['reads_incomplete']:continue
        wall=instant(slot['at']).astimezone(ZoneInfo(slot['zone'])).strftime('%Y-%m-%dT%H:%M')
        prior=ledger.get(slot['lead']+':'+wall)
        if slot['state']!='Missing showing':
            if prior and prior['state']=='Pending':
                slot['upkeep']=reconcile_showing(slot['lead'],slot,fetch,write_showing,ledger,lambda:save(path,ledger),now)
            continue
        if not slot['approval']:
            slot['upkeep']='Review seller approval'
            continue
        try:
            if not fresh_slot(fetch,slot['lead'],slot,now):
                slot['upkeep']='Review changed or conflicting evidence'
                continue
            slot['upkeep']=reconcile_showing(slot['lead'],slot,fetch,write_showing,ledger,lambda:save(path,ledger),now)
        except (KeyError,OSError,RuntimeError,ValueError):
            slot['upkeep']='Write or readback needs verification'
    # Keep uncertainty and the proof on Oracle. Showing paperwork is not a DM.
    return ledger


def explicit_other_date(body,zone,at):
    from cris_handoffs import explicit_slot
    value=explicit_slot(body,zone)
    return value is not None and value!=at

def daily_health_issue(cloud, now):
    daily=cloud/"daily-evidence"
    if not daily.is_dir():
        return None
    enrollment=(cloud/"field-writer-enrollment.json").exists()
    state=read(daily/"state.json",{})
    last=state.get("last_complete") or {}
    health=read(daily/"health.json",{})
    writer=read(daily/"writer-health.json",{})
    pacific=now.astimezone(PT)
    # One missed morning, after two hours for the normal automatic catch-up.
    due=pacific.date() if (pacific.hour,pacific.minute)>=(7,38) else pacific.date()-timedelta(days=1)
    if last.get("date","")<due.isoformat():
        if last or (daily/"health.json").is_file() and (daily/"scan.lock").is_file() and now.timestamp()-(daily/"scan.lock").stat().st_mtime>=7200:
            return "Oracle’s daily Leo evidence check is overdue. Its automatic retries are still scheduled."
    if (enrollment and last and writer.get("scan_execution")==last.get("execution")
            and writer.get("status") in {"Failed","Incomplete"}):
        check=read(daily/last["receipt"],{})
        start=check.get("finished_at")
        if start and now-instant(start)>=timedelta(hours=2):
            return "Oracle read the source records, but verified field updates need attention. The last saved receipts are preserved."
    return None

def workflow_state(system,now):
    state=system/'runtime-state'; desk=read(system/'exchange/out/signed-owner-desk.json',{})
    recent=read(state/'operations/signed-desk/schedule-health.json',{})
    backup=read(state/'cloud-jobs/rehearsal.json',{})
    dbpath=system.parent/'scheduler/.n8n/database.sqlite'
    rows={}
    with sqlite3.connect(dbpath.as_uri()+'?mode=ro',uri=True) as db:
        for kind,wid in [('signed','FHBOCISigned0001'),('backup','FHBOCIBackup0001')]:
            rows[kind]=db.execute("select status,stoppedAt from execution_entity where workflowId=? and stoppedAt is not null order by id desc limit 1",(wid,)).fetchone()
    issues={}
    for k,label,max_age in [('signed','Signed-deal schedule',timedelta(minutes=20)),('backup','Hourly GitHub backup',timedelta(minutes=85))]:
        row=rows[k]
        stamp=instant(row[1]+'+00:00') if row and row[1] and not re.search(r'Z|\+\d\d:\d\d$',row[1]) else instant(row[1]) if row else None
        if not row or row[0]!='success' or not stamp or now-stamp>max_age:
            issues['health:'+k]=issue('Tim' if k=='backup' else 'Operations',label+' needs attention. Oracle has a failed or missing run.')
    daily_problem=daily_health_issue(state/'cloud-jobs',now)
    if daily_problem:
        issues['health:daily-evidence']=issue('Operations',daily_problem)
    if recent.get('status')=='Read failed':issues['health:signed']=issue('Operations','Leo could not complete the signed-deal read. Oracle will retry.')
    for f in desk.get('files',[]):
        if f['state']!='Reviewed':continue
        for idx,a in enumerate(f.get('actions',[])):
            if a['route'] not in {'Tim decision','Cris intervention'}:continue
            if a['route']=='Tim decision' and a.get('timOptInVerified') is not True:continue
            owner='Tim' if a['route']=='Tim decision' else 'Cris'
            action=a['action']
            if re.search(r'\b(code|password|lockbox|routing|account number|wire instructions)\b|\d{3}[- .]\d{3}[- .]\d{4}|@|https?://',action,re.I):
                action='Open the reviewed next action in Leo.'
            if len(action)>260:action='Review the signed-file decision and its latest evidence in Leo.'
            issues['desk:'+f['id']+':'+str(idx)]=issue(owner,action,f['id'],f['address'])
    return issues,recent,backup

def slack(method,token,params):
    req=Request('https://slack.com/api/'+method,data=json.dumps(params).encode(),method='POST',headers={'Authorization':'Bearer '+token,'Content-Type':'application/json; charset=utf-8'})
    with build_opener(SameOriginOnly()).open(req,timeout=15) as response:
        data=json.load(response)
    if not data.get('ok'):raise RuntimeError('Slack '+method+' failed: '+str(data.get('error')))
    return data

def render(key,entry):
    safe=lambda value:str(value).replace('&','&amp;').replace('<','&lt;').replace('>','&gt;').replace('\n',' ')
    label=safe(entry.get('address') or 'Operations')
    if entry.get('lead'):label='<https://leo.sm3marketing.com/leads/'+str(UUID(entry['lead']))+'|'+label.replace('|',' ')+'>'
    return safe(entry['owner'])+' · '+label+' — '+safe(entry['summary'])

def notify(folder,current,health,backup):
    path=folder/'dm-delivery.json'
    ledger=read(path,{'sent':{},'serial':0})
    token_path=Path('/srv/fhb/keys/slack-operations-user')
    if not token_path.is_file():return 'Awaiting Slack sign-in'
    from leo_http import key_from_file
    token=key_from_file(token_path)
    identity=slack('auth.test',token,{})
    if identity.get('team_id')!=TEAM or identity.get('user_id')!=TIM:raise ValueError('Unexpected Slack identity')
    # Retire the old showing reminders, including a retry queued before deployment.
    if any(k.startswith('show:') for k in ledger['sent']) or any(
            k.startswith('show:') for k in (ledger.get('pending') or {}).get('updates',{})):
        ledger['sent']={k:v for k,v in ledger['sent'].items() if not k.startswith('show:')}
        ledger.pop('pending',None)
        save(path,ledger)
    first=not ledger.get('started')
    items={k:digest(v) for k,v in current.items()}
    while True:
        if not ledger.get('pending'):
            changed=[k for k in current if ledger['sent'].get(k)!=items[k]]
            removed=[k for k in ledger['sent'] if k not in current]
            if not (first or changed or removed):break
            group=changed[:5]
            resolved=removed[:8]
            lines=['*FHB Operations*']
            if first:
                lines.append('Oracle is watching seller welcomes, confirmed showings and the signed-deal desk. It checks the GitHub backup hourly.')
                if backup.get('verified'):lines.append('Latest encrypted backup passed its restore check.')
                lines.append('Signed desk: '+str(health.get('monitored','?'))+' monitored, '+str(health.get('awaitingReview','?'))+' awaiting evidence review.')
            lines.extend(render(k,current[k]) for k in group)
            if resolved:lines.append(str(len(resolved))+' previously flagged item(s) left the active review list.')
            event=str(uuid5(NAMESPACE_URL,DM+':'+str(ledger['serial'])+':'+digest(lines)))
            ledger['pending']={'text':'\n'.join(lines),'updates':{k:items[k] for k in group},'remove':resolved,'event':event}
            save(path,ledger)
        pending=ledger['pending']
        answer=slack('chat.postMessage',token,{'channel':DM,'text':pending['text'],'client_msg_id':pending['event'],'unfurl_links':False,'unfurl_media':False})
        if answer.get('channel')!=DM or not answer.get('ts'):raise ValueError('Slack did not confirm the existing partner DM')
        ledger['sent'].update(pending['updates'])
        for k in pending['remove']:ledger['sent'].pop(k,None)
        ledger.update(started=True,serial=ledger['serial']+1,last_ts=answer['ts']);ledger.pop('pending')
        save(path,ledger)
        first=False
    return 'Connected'

def main():
    os.umask(0o077)
    system=Path(os.environ['FHB_CLOUD_SYSTEM'])
    folder=system/'runtime-state/cloud-jobs';folder.mkdir(mode=0o700,exist_ok=True)
    with (folder/'operations-dm.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return {'status':'Already running'}
        now=datetime.now(timezone.utc);path=folder/'cris-handoffs.json';previous=read(path,{})
        from operations_request import serve
        try:
            requests=serve(folder); request_problem=False
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
            requests=read(folder/'github-requests.json',{});request_problem=True
        jobs,health,backup=workflow_state(system,datetime.now(timezone.utc))
        if request_problem:jobs['health:requests']=issue('Operations','The on-demand GitHub check could not finish. Oracle will retry.')
        for key,r in requests.items():
            if r.get('complete') and instant(r['finished'])>=now-timedelta(days=2):
                detail={'signed':'Fresh signed-deal read completed.','backup':'Encrypted GitHub backup verified.','both':'Fresh signed-deal read and encrypted backup verified.'}[r['mode']]
                jobs['request:'+key]=issue('Operations','Requested check '+key+' completed. '+detail)
        tc_ok=False
        tc_writer_result={"status":"Awaiting enrollment"}
        try:
            fetch=direct_reader(Path(os.environ['FHB_LEO_READ_KEY_FILE']))
            board=fetch('leo_reports_active_deals',{})
            try:
                snapshot=refresh_checklists(folder,fetch,board,now)
                tc_ok=True
                from tc_writer import IDENTITY, maintain
                if IDENTITY.is_file():
                    try:
                        tc_writer_result=maintain(folder,fetch,snapshot,now,read,save)
                    except (KeyError,TypeError,ValueError,RuntimeError,OSError,subprocess.SubprocessError):
                        tc_writer_result={"status":"Incomplete"}
                    save(folder/'tc-writer-health.json',{"at":now.isoformat(),**tc_writer_result})
            except (KeyError,TypeError,ValueError,RuntimeError,OSError):
                tc_ok=False
            report=scan(fetch,previous,now,board)
            maintain_showings(folder,fetch,report,now)
            save(path,report)
            from showing_outcomes import maintain as maintain_outcomes
            try:
                outcomes=maintain_outcomes(folder,fetch,board,now,read,save)
            except (OSError,RuntimeError,TypeError,ValueError,KeyError):
                outcomes={"checked":now.isoformat(),"state":"Incomplete"}
            save(folder/"showing-outcomes-health.json",outcomes)
            from pending_showings import maintain as maintain_requests
            try:
                pending=maintain_requests(folder,fetch,board,datetime.now(timezone.utc),read,save)
            except (OSError,RuntimeError,TypeError,ValueError,KeyError):
                pending={"checked":now.isoformat(),"state":"Incomplete"}
            save(folder/"pending-showings-health.json",pending)
            if report['reads_incomplete']:jobs['source:partial']=issue('Operations',str(len(report['reads_incomplete']))+' Leo file(s) could not be checked completely. Oracle will retry.')
        except (KeyError,ValueError,OSError,RuntimeError) as error:
            report=previous
            jobs['source:error']=issue('Operations','The seller and showing evidence read is incomplete. Oracle will retry.')
        current={k:v for k,v in {**report.get('issues',{}),**jobs}.items() if not k.startswith('show:')}
        # Identical evidence-review counts stay quiet. Direct owner decisions appear above.
        if health.get('awaitingReview'):
            jobs['desk:review']=issue('Operations',str(health['awaitingReview'])+' of '+str(health.get('monitored','?'))+' signed files need evidence review before ownership can be confirmed.')
            current['desk:review']=jobs['desk:review']
        result={'at':now.isoformat(),'tc_current':tc_ok,'tc_writer':tc_writer_result,'delivery':'Pending','issues':len(current),'board':report.get('board_count'),'sellers':len(report.get('sellers',{})),'showing_slots':len(report.get('showings',{})),'source_ok':'source:error' not in current,'partial':len(report.get('reads_incomplete',[]))}
        try:
            result['delivery']=notify(folder,current,health,backup)
        finally:
            save(folder/'operations-dm-health.json',result)
        return result
if __name__=='__main__':print(json.dumps(main()))
