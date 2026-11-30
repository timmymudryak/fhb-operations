import http from 'node:http';
import {gzip} from 'node:zlib';
import {promisify} from 'node:util';
import { createReadStream, createWriteStream, existsSync, mkdirSync, readFileSync, statSync, unlinkSync } from 'node:fs';
import { join, resolve, sep, extname, basename } from 'node:path';
import { pathToFileURL } from 'node:url';
import { pipeline } from 'node:stream/promises';
import { Transform } from 'node:stream';
import { openStore, HttpError } from './data.mjs';
import {prepareLocations,locationsReport,importLocations} from './locations.mjs';
import { bindRequest, opaque, digest } from './sdk.mjs';
import { mapName, saveMap } from './geography.mjs';
import { adsInbox } from './ads.mjs';
import { saveTargeting } from './ads-targeting.mjs';
import { readReport,allowedReports } from './reports.mjs';
import { trainingOriginals } from './training-originals.mjs';
import { procedureSources } from './procedure-sources.mjs';
import { checkEdit, saveDailyEntry } from './edits.mjs';
import { slackSearch } from './slack.mjs';
import { googleLogin } from './google.mjs';
import { driveJob } from './drive-job.mjs';
import { originalLibrary,preserveOriginalExport } from './source-export.mjs';
import { importLibrary } from './library-import.mjs';
import { signedSchedule } from './signed-schedule.mjs';

const system=resolve(process.env.FHB_NUCLEUS_SYSTEM);
const archive=originalLibrary(system);
const store=openStore(join(system,'nucleus.sqlite'),archive);
const port=Number(process.env.FHB_NUCLEUS_PORT||5797);
const origin=process.env.FHB_NUCLEUS_ORIGIN||'http://127.0.0.1:'+port;
const compressJson=promisify(gzip);
const base=new URL(origin);
const media=join(system,'media');
mkdirSync(media,{mode:0o700,recursive:true});
const clock=()=>Math.floor(Date.now()/1000);
const handlers=new Map();
const guidanceFile=join(system,'server/current-guidance.json');
const documentGuidance=existsSync(guidanceFile)?JSON.parse(readFileSync(guidanceFile,'utf8')):{};
const mediaGrants=new Map();
const administrative=new Set(['buildExport','deleteDocument','ensureUserDepartments','importAcquisitionsCurriculum','importLibrary','rotateAdsSecret','syncManagerFlag','updateUserDepartments','upsertSopShells','vendorCities','vendorTopology','vendorCountiesHR','geocodeCities','syncToDrive','postKpiToSlack','slackSearch','ingestAdsReport']);
administrative.delete('postKpiToSlack');
const supportedEntityMethods=new Set(['list','get','filter','create','update','delete','bulkCreate','deleteMany']);
const contentTypes={'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8','.woff2':'font/woff2','.svg':'image/svg+xml','.png':'image/png','.ico':'image/x-icon','.json':'application/json'};
store.db.exec("CREATE TABLE IF NOT EXISTS invites(email TEXT PRIMARY KEY,role TEXT NOT NULL,requested_by TEXT,created_at TEXT NOT NULL)");
prepareLocations(store);
let lastWrite=Promise.resolve();
function serial(job){const next=lastWrite.then(job,job);lastWrite=next.catch(()=>{});return next;}
function tx(job){return serial(async()=>{store.db.exec('BEGIN IMMEDIATE');try{const out=await job();store.db.exec('COMMIT');return out;}catch(e){store.db.exec('ROLLBACK');throw e;}});}
function signedIn(req){
  const token=(req.headers.cookie||'').split(';').map(s=>s.trim()).find(s=>s.startsWith('fhb_session='))?.slice(12);
  if(!token)return null;
  const sess=store.db.prepare('SELECT user_id FROM sessions WHERE digest=? AND expires_at>?').get(digest(token),clock());
  const user=sess&&store.raw('User',sess.user_id);
  return user && !user.status_pending_deletion ? user:null;
}
function cookie(val,seconds){return 'fhb_session='+val+'; HttpOnly; SameSite=Strict; Path=/; Max-Age='+seconds+(base.protocol==='https:'?'; Secure':'');}
function send(res,status,body){res.writeHead(status,{'Content-Type':'application/json','Cache-Control':'no-store'});res.end(JSON.stringify(body));}
function download(res,{bytes,name,type}){
  const encoded=encodeURIComponent(name).replace(/['()*]/g,c=>'%'+c.charCodeAt(0).toString(16).toUpperCase());
  res.writeHead(200,{'Content-Type':type,'Cache-Control':'private, no-store','Content-Length':bytes.length,
    'Content-Disposition':"attachment; filename*=UTF-8''"+encoded});
  res.end(bytes);
}
async function body(req,max=5_000_000){const parts=[];let len=0;for await(const p of req){len+=p.length;if(len>max)throw new HttpError(413,'Payload too large.');parts.push(p);}try{return JSON.parse(Buffer.concat(parts).toString()||'{}');}catch{throw new HttpError(400,'Invalid JSON.');}}
function mediaUrl(uri,user){
  const row=store.db.prepare('SELECT disk_key FROM media WHERE uri=?').get(uri);
  if(!row || !existsSync(join(media,row.disk_key)))throw new HttpError(409,'This recording has not been recovered into this installation.');
  for(const [key,grant] of mediaGrants)if(grant.until<=clock())mediaGrants.delete(key);
  const id=opaque();mediaGrants.set(id,{uri,user:user.id,until:clock()+300});
  return '/local/media/'+id;
}
async function original(name,input,user){
  if(!/^[A-Za-z0-9-]+$/.test(name))throw new HttpError(404,'Unknown function.');
  if(administrative.has(name)&&user.role!=='admin')throw new HttpError(403,'Administrator required.');
  if(name==='saveDailyEntry')return saveDailyEntry(store,user,input);
  if(name==='deleteDocument'){
    if(!input.id)throw new HttpError(400,'Choose a procedure.');
    const docs=store.entity('Document',user,true);
    const doc=docs.get(input.id);
    for(const kind of ['Snippet','ScriptSection'])store.entity(kind,user,true).deleteMany({document_id:doc.id});
    store.entity('ChangeLog',user,true).create({action:'delete',document_id:doc.id,document_title:doc.title,
      user_name:user.full_name||user.email||'',details:''});
    docs.delete(doc.id);return {ok:true};
  }
  if(name==='importLibrary'){
    const {DEPARTMENT_BY_CATEGORY}=await import(pathToFileURL(join(system,'handlers/importLibrary.mjs')));
    return importLibrary(store,user,input,DEPARTMENT_BY_CATEGORY);
  }
  checkEdit(name,input,user,store);
  if(name==='postKpiToSlack' && !process.env.FHB_NUCLEUS_SLACK_BOT_TOKEN)throw new HttpError(503,'Connect the original Slack bot to post this entry.');
  if(name==='slackSearch')throw new HttpError(403,'Slack searches must come from the signed Slack request endpoint.');
  if(name==='monday-performance'){
    const items=store.entity('MondayPerformanceSnapshot',user).list('-source_read_at',1);
    if(input.action&&input.action!=='read')throw new HttpError(409,'This archived snapshot is read-only. Use the current Leo operations desk.');
    return {snapshot:items[0]||null,live_sync_configured:false};
  }
  const path=join(system,'handlers',name+'.mjs');
  if(!existsSync(path))throw new HttpError(404,'Function unavailable.');
  if(!handlers.has(name))handlers.set(name,(await import(pathToFileURL(path))).default);
  const req=new Request(origin+'/local/functions/'+name,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(input)});
  bindRequest(req,store,user,mediaUrl,{saveMap});
  const response=await handlers.get(name)(req);
  const text=await response.text();
  if(!response.ok){let data;try{data=JSON.parse(text);}catch{}throw new HttpError(response.status,data?.error||'The operation could not be completed.');}
  const result=text?JSON.parse(text):{};
  return name==='buildExport'&&archive?preserveOriginalExport(result,archive):result;
}
function streamMedia(req,res,grant,user){
  if(!grant || grant.until<=clock() || grant.user!==user.id)throw new HttpError(403,'The recording link expired.');
  const r=store.db.prepare('SELECT * FROM media WHERE uri=?').get(grant.uri);
  if(!r)throw new HttpError(404,'Recording unavailable.');
  const f=join(media,r.disk_key),size=statSync(f).size;
  const range=req.headers.range;let start=0,end=size-1;
  if(range){const m=/^bytes=(\d+)-(\d*)$/.exec(range);if(!m)throw new HttpError(416,'Unsupported playback range.');start=Number(m[1]);end=m[2]?Math.min(Number(m[2]),size-1):size-1;if(start>end||start>=size)throw new HttpError(416,'Invalid playback range.');}
  const headers={'Content-Type':r.content_type||'audio/mpeg','Cache-Control':'private, no-store','Accept-Ranges':'bytes','Content-Length':end-start+1};
  if(range)headers['Content-Range']='bytes '+start+'-'+end+'/'+size;
  res.writeHead(range?206:200,headers);createReadStream(f,{start,end}).pipe(res);
}
async function serve(req,res){
  const url=new URL(req.url,origin), path=url.pathname;
  res.setHeader('X-Content-Type-Options','nosniff');res.setHeader('Referrer-Policy','no-referrer');res.setHeader('X-Frame-Options','SAMEORIGIN');
  if(req.headers.host!==base.host)throw new HttpError(403,'Unexpected host.');
  if(path==='/auth/options' && req.method==='GET'){send(res,200,{google:google.available});return;}
  if(path==='/auth/google' && req.method==='GET'){
    const start=await tx(google.begin);
    res.writeHead(302,{Location:start.location,'Cache-Control':'no-store','Set-Cookie':'fhb_login='+start.state+'; HttpOnly; SameSite=Lax; Path=/auth/google; Max-Age=300'+(base.protocol==='https:'?'; Secure':'')});res.end();return;
  }
  if(path==='/auth/google/callback' && req.method==='GET'){
    const state=(req.headers.cookie||'').match(/(?:^|;\s*)fhb_login=([^;]+)/)?.[1];
    const token=opaque();
    await serial(async()=>{
      const id=await google.finish(url.searchParams,state);
      store.db.prepare('INSERT INTO sessions VALUES(?,?,?)').run(digest(token),id,clock()+8*3600);
    });
    res.writeHead(303,{Location:'/','Cache-Control':'no-store','Set-Cookie':[cookie(token,8*3600),'fhb_login=; Path=/auth/google; HttpOnly; SameSite=Lax; Max-Age=0']});res.end();return;
  }
  if(path==='/integrations/slack/search' && req.method==='POST'){
    send(res,200,await slackSearch(req,store,origin));return;
  }
  if(path==='/local/ads-receipt' && req.method==='POST'){
    const input=await body(req,4096);
    send(res,200,await serial(()=>inbox.receipt(input)));return;
  }
  if(path==='/local/ads-ingest' && req.method==='POST'){
    const accepted=await inbox.accept(await body(req,16_000_000));
    send(res,accepted.accepted?202:409,accepted);
    if(accepted.accepted)setImmediate(()=>inbox.drain().catch(()=>console.error('Ads intake needs attention.')));
    return;
  }
  if(req.method!=='GET' && req.method!=='HEAD' && req.headers.origin!==origin)throw new HttpError(403,'Unexpected origin.');
  if(path==='/healthz'){send(res,200,{ready:true,instance:readFileSync(join(system,'instance.id'),'utf8').trim()});return;}
  if(path.startsWith('/geography/') && ['GET','HEAD'].includes(req.method)){
    const name=mapName(path);
    if(!name)throw new HttpError(404,'Unknown map.');
    const file=join(system,'maps',name);
    if(!existsSync(file))throw new HttpError(404,'Map has not been restored.');
    res.writeHead(200,{'Content-Type':name.endsWith('.csv')?'text/csv; charset=utf-8':'application/json','Content-Length':statSync(file).size,'Cache-Control':'private,max-age=3600'});
    if(req.method==='HEAD')res.end();else createReadStream(file).pipe(res);
    return;
  }
  if(path==='/local/exchange' && req.method==='POST'){
    const input=await body(req);const token=opaque();
    await tx(()=>{const key=digest(String(input.ticket||''));const row=store.db.prepare('DELETE FROM tickets WHERE digest=? AND expires_at>? RETURNING user_id').get(key,clock());if(!row||!store.raw('User',row.user_id)||store.raw('User',row.user_id).status_pending_deletion)throw new HttpError(401,'Sign-in link expired or unavailable.');
      store.db.prepare('DELETE FROM sessions WHERE expires_at<=?').run(clock());
      store.db.prepare('INSERT INTO sessions VALUES(?,?,?)').run(digest(token),row.user_id,clock()+8*3600);});
    res.setHeader('Set-Cookie',cookie(token,8*3600));send(res,200,{ok:true});return;
  }
  if(path.startsWith('/local/')){
    const user=signedIn(req);if(!user)throw new HttpError(401,'Sign in to Nucleus.');
    if(path==='/local/locations' && req.method==='GET'){
      const report=await tx(()=>locationsReport(store,user,url.searchParams.get('end'),Number(url.searchParams.get('days'))));
      if(/(?:^|,)\s*gzip\s*(?:,|$)/i.test(req.headers['accept-encoding'] || '')){
        const packed=await compressJson(JSON.stringify(report),{level:4});
        res.writeHead(200,{'Content-Type':'application/json','Content-Encoding':'gzip','Vary':'Accept-Encoding',
          'Cache-Control':'private, no-store','Content-Length':packed.length});res.end(packed);
      }else send(res,200,report);
      return;
    }
    if(path==='/local/locations/import' && req.method==='POST'){
      if(user.role!=='admin')throw new HttpError(403,'Administrator required to import targeting.');
      const input=await body(req,64*1024*1024);
      send(res,200,await tx(()=>importLocations(store,user,input)));return;
    }
    if(path==='/local/ads-sender' && req.method==='GET'){
      if(user.role!=='admin')throw new HttpError(403,'Administrator required.');
      download(res,{bytes:readFileSync(join(system,'server/google-ads-sender.gs')),name:'fhb-locations.gs',type:'text/plain; charset=utf-8'});return;
    }
    if(path==='/local/me' && req.method==='GET'){send(res,200,user);return;}
    if(path==='/local/signed-review'&&['GET','POST'].includes(req.method)){
      if(user.role!=='admin')throw new HttpError(403,'Administrator required to review and record deal decisions.');
      let message={mode:'read',lead_id:url.searchParams.get('lead')};
      if(req.method==='POST'){
        const input=await body(req,100000);
        message={mode:'save',decision:input.decision,request_id:input.request_id,operator:{id:user.id,name:user.full_name||user.email}};
      }
      send(res,200,await signed.review(message));return;
    }
    if(path==='/local/signed-schedule'&&['GET','POST'].includes(req.method)){
      if(!allowedReports(user).some(r=>r.code==='signed'))throw new HttpError(403,'An assigned operating role is required.');
      if(req.method==='POST'&&user.role!=='admin')throw new HttpError(403,'An administrator can start an additional live read.');
      if(req.method==='POST'&&!signed.state().enabled)throw new HttpError(409,'No authorized Leo runner is connected on this host.');
      const data=req.method==='POST'?signed.run(true):signed.state();
      send(res,req.method==='POST'?202:200,{...data,canRefresh:user.role==='admin'});return;
    }
    if(path==='/local/drive-status'&&req.method==='GET'){
      if(user.role!=='admin')throw new HttpError(403,'Administrator required.');
      send(res,200,drive.state());return;
    }
    if(path==='/local/document-guidance' && req.method==='GET'){
      const id=url.searchParams.get('id');store.entity('Document',user).get(id);
      send(res,200,documentGuidance[id]||[]);return;
    }
    if(path==='/local/operations' && req.method==='GET'){
      send(res,200,readReport(process.env.FHB_NUCLEUS_REPORTS || join(system,'reports'),user,url.searchParams.get('desk')||'signed'));return;
    }
    if(path==='/local/original-training' && req.method==='GET'){
      const id=url.searchParams.get('file');
      if(id===null){send(res,200,trainingOriginals(system,user));return;}
      download(res,trainingOriginals(system,user,id));return;
    }
    if(path==='/local/procedure-sources' && req.method==='GET'){
      const format=url.searchParams.get('format');
      const item=procedureSources(system,user,url.searchParams.get('record'),format);
      if(format)download(res,item);else send(res,200,item);
      return;
    }
    if(path==='/local/version' && req.method==='GET'){send(res,200,{version:store.db.prepare('SELECT coalesce(max(sequence),0) AS v FROM changes').get().v,guardedEdits:true});return;}
    if(path.startsWith('/local/media/') && req.method==='GET'){streamMedia(req,res,mediaGrants.get(path.split('/').pop()),user);return;}
    if(req.method!=='POST')throw new HttpError(405,'Unsupported method.');
    if(path==='/local/logout'){
      const t=(req.headers.cookie||'').match(/(?:^|;\s*)fhb_session=([^;]+)/)?.[1];
      if(t)await tx(()=>store.db.prepare('DELETE FROM sessions WHERE digest=?').run(digest(t)));
      res.setHeader('Set-Cookie',cookie('',0));send(res,200,{ok:true});return;
    }
    if(path==='/local/upload'){
      const managed=store.entity('RepOnboarding',user).filter({manager_id:user.id},'id',1);
      if(user.role!=='admin'&&!managed.length)throw new HttpError(403,'Recording manager required.');
      const key=opaque(),dest=join(media,key);const file=basename(decodeURIComponent(String(req.headers['x-upload-name']||'recording')));
      const type=String(req.headers['content-type']||'');
      if(!/^(audio\/(mpeg|mp3|mp4|wav|x-wav|x-m4a)|video\/mp4|application\/octet-stream)$/.test(type))throw new HttpError(415,'Unsupported recording format.');
      let bytes=0;
      try{await pipeline(req,new Transform({transform(piece,enc,done){bytes+=piece.length;if(bytes>512*1024*1024)done(new HttpError(413,'Recording exceeds 512 MB.'));else done(null,piece);}}),createWriteStream(dest,{flags:'wx',mode:0o600}));
        const uri='local/'+key;await tx(()=>store.db.prepare('INSERT INTO media VALUES(?,?,?,?,?)').run(uri,file,type,key,bytes));send(res,200,{file_uri:uri});return;
      }catch(e){if(existsSync(dest))unlinkSync(dest);throw e;}
    }
    const input=await body(req);
    if(path==='/local/functions/ingestAdsReport'){
      if(user.role!=='admin')throw new HttpError(403,'Administrator required.');
      const accepted=await inbox.accept(input);if(accepted.accepted)setImmediate(()=>inbox.drain().catch(()=>console.error('Ads intake needs attention.')));
      send(res,accepted.accepted?202:409,accepted);return;
    }
    if(path==='/local/drive-preview'||path==='/local/functions/syncToDrive'){
      if(user.role!=='admin')throw new HttpError(403,'Administrator required.');
      send(res,200,path==='/local/drive-preview'?await drive.preview(input.live===true):await drive.publish());return;
    }
    const result=await tx(async()=>{
      if(path.startsWith('/local/entity/')){
        const kind=decodeURIComponent(path.slice(14)), method=input.method;
        if(!supportedEntityMethods.has(method)||!Array.isArray(input.args))throw new HttpError(400,'Unsupported entity operation.');
        return store.entity(kind,user)[method](...input.args);
      }
      if(path.startsWith('/local/functions/'))return original(path.slice(17),input,user);
      if(path==='/local/profile'){
        const safe=Object.fromEntries(Object.entries(input).filter(([k])=>['full_name','status_pending_deletion','favorite_doc_ids','favorites','theme'].includes(k)));
        if(safe.status_pending_deletion&&user.role==='admin'&&store.entity('User',user,true).filter({role:'admin'}).filter(u=>!u.status_pending_deletion).length<2)throw new HttpError(409,'Another administrator must take ownership first.');
        return store.entity('User',user,true).update(user.id,safe);
      }
      if(path==='/local/invitations'){
        if(user.role!=='admin')throw new HttpError(403,'Administrator required.');
        if(!/^\S+@\S+\.\S+$/.test(input.email)||!['viewer','editor','admin','user'].includes(input.role))throw new HttpError(400,'Invalid invitation.');
        store.db.prepare('INSERT OR REPLACE INTO invites VALUES(?,?,?,?)').run(input.email.toLowerCase(),input.role,user.id,new Date().toISOString());return {message:'Invitation recorded locally. No email has been sent.'};
      }
      throw new HttpError(404,'Unknown operation.');
    });
    send(res,200,result);return;
  }
  if(!['GET','HEAD'].includes(req.method))throw new HttpError(405,'Unsupported method.');
  const root=resolve(system,'dist');let f=resolve(root,'.'+decodeURIComponent(path));
  if(f!==root&&!f.startsWith(root+sep))throw new HttpError(404,'Unknown path.');
  if(!existsSync(f)||!statSync(f).isFile()){if(extname(f))throw new HttpError(404,'Asset unavailable.');f=join(root,'index.html');}
  res.writeHead(200,{'Content-Type':contentTypes[extname(f)]||'application/octet-stream','Cache-Control':f.endsWith('index.html')?'no-store':'private, max-age=3600'});if(req.method==='HEAD')res.end();else createReadStream(f).pipe(res);
}
const server=http.createServer((req,res)=>serve(req,res).catch(e=>{if(res.headersSent){res.destroy();return;}send(res,e.status||500,{error:e.status?e.message:'Operation failed. Check the installation log.'});if(!e.status)console.error('Nucleus operation failed:',e.name);}));
const inbox=adsInbox(store,tx,async payload=>{
  const {targeting,...rest}=payload;
  await original('ingestAdsReport',rest,{id:'ads-source',role:'admin'});
  if(targeting && !payload.isBackfill){
    const {getFipsMaps,resolveFips}=await import(pathToFileURL(join(system,'handlers/ingestAdsReport.mjs')));
    const maps=await getFipsMaps({asServiceRole:{entities:{AppSetting:store.entity('AppSetting',null,true)}}});
    saveTargeting(store,payload.snapshotDate||payload.reportDate,targeting,maps,resolveFips);
  }
});
const google=googleLogin(store,origin);
const signed=signedSchedule();
const drive=driveJob(system,store,tx,()=>tx(async()=>({
  data:await original('buildExport',{},{id:'procedure-export',role:'admin'}),
  revision:store.db.prepare("SELECT coalesce(max(sequence),0) AS n FROM changes WHERE entity IN ('Document','Snippet','ScriptSection')").get().n
})));
const driveChecks=setInterval(()=>drive.due().catch(()=>console.error('Drive publication needs attention.')),30000);
driveChecks.unref();
const retryAds=setInterval(()=>inbox.drain().catch(()=>console.error('Ads intake needs attention.')),10000);
retryAds.unref();
server.listen(port,'127.0.0.1',()=>console.log('FHB Nucleus ready on loopback port '+port));
