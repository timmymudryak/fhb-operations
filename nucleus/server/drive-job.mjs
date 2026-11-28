import {existsSync} from 'node:fs';
import {join} from 'node:path';
import {pathToFileURL} from 'node:url';
import {HttpError} from './data.mjs';
import {baseline,desiredFiles,retainedListing,plan,FOLDER,FULL} from './drive-plan.mjs';
import {driveClient} from './drive-client.mjs';

function counts(rows){
  const n={unchanged:0,create:0,update:0,adopt:0,retire:0,review:0};
  for(const row of rows)n[row.action]++;
  return n;
}
export function newYorkDay(now=new Date()){
  const parts=Object.fromEntries(new Intl.DateTimeFormat('en-CA',{timeZone:'America/New_York',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',hourCycle:'h23'}).formatToParts(now).map(p=>[p.type,p.value]));
  return {day:[parts.year,parts.month,parts.day].join('-'),hour:Number(parts.hour)};
}

export async function publishCopies(book,wanted,listing,client,save){
  const rows=plan(book,wanted,listing),totals=counts(rows);
  if(totals.review)throw new HttpError(409,totals.review+' Drive items need review before publication.');
  const live=new Map(listing.map(r=>[r.id,r]));
  book.reservations??={};
  async function checkName(parent,name,own){
    const matches=(await client.children(parent)).filter(r=>r.name===name);
    if(matches.some(r=>r.id!==own))throw new HttpError(409,'Another Drive item now occupies the requested name.');
  }
  async function reserve(key){
    if(!book.reservations[key]){
      book.reservations[key]=await client.reserve();
      await save(book);
    }
    return book.reservations[key];
  }
  for(const row of rows){
    if(row.action==='unchanged')continue;
    const old=book.files[row.key],source=wanted.get(row.key);
    let parent=row.category?book.folders[row.category]:book.root;
    if(!parent){
      const label='folder:'+row.category,folderId=await reserve(label);
      await checkName(book.root,row.category,folderId);
      const folder=await client.folder(folderId,row.category,book.root);
      await checkName(book.root,row.category,folderId);
      book.folders[row.category]=folder.id;delete book.reservations[label];await save(book);
      parent=folder.id;
    }
    const reservation='file:'+row.key;
    const key=old?.id||await reserve(reservation);
    await checkName(parent,row.name,key);
    let current=await client.get(key,true);
    if(old){
      const scanned=live.get(key);
      if(!current||current.trashed||current.version!==scanned?.version||current.sha256Checksum!==scanned?.sha256Checksum||
         current.name!==scanned?.name||JSON.stringify(current.parents)!==JSON.stringify(scanned?.parents))
        throw new HttpError(409,'A registered Drive file changed after comparison.');
    }
    const priorStillCurrent=source&&old?.meaning===source.meaning&&current?.sha256Checksum===old.hash;
    const remoteEquivalent=row.key===FULL&&source&&live.get(key)?.meaning===source.meaning;
    const expected=source?(remoteEquivalent?current.sha256Checksum:priorStillCurrent?old.hash:source.hash):old.hash;
    const meaning=source?.meaning||old.meaning;
    const matches=r=>r&&!r.trashed&&r.mimeType!==FOLDER&&r.parents?.length===1&&r.parents[0]===parent&&r.name===row.name&&r.sha256Checksum===expected;
    if(!matches(current)){
      if(!old&&current)throw new HttpError(409,'The reserved Drive file contains different material.');
      const metadataOnly=Boolean(current&&current.sha256Checksum===expected);
      current=await client.write({key,parent,prior:current,source:source||{name:row.name},metadataOnly});
      if(!matches(current))throw new HttpError(409,'Drive did not confirm the requested name, folder and content.');
    }
    await checkName(parent,row.name,key);
    book.files[row.key]={id:key,category:row.category,name:row.name,hash:current.sha256Checksum,meaning};
    delete book.reservations[reservation];await save(book);
  }
  return totals;
}

export function driveJob(system,store,tx,payload,env=process.env){
  const db=store.db;
  db.exec("CREATE TABLE IF NOT EXISTS drive_publish_state(id INTEGER PRIMARY KEY CHECK(id=1),book TEXT,status TEXT)");
  const client=driveClient(env);
  const enabled=env.FHB_NUCLEUS_DRIVE_PUBLISH==='1';
  let running=false,nextTry=0;
  const load=()=>db.prepare('SELECT book,status FROM drive_publish_state WHERE id=1').get()||{};
  const status=()=>JSON.parse(load().status||'{}');
  const saveStatus=value=>tx(()=>db.prepare('INSERT INTO drive_publish_state(id,status) VALUES(1,?) ON CONFLICT(id) DO UPDATE SET status=excluded.status').run(JSON.stringify(value)));
  const save=book=>tx(()=>db.prepare('INSERT INTO drive_publish_state(id,book) VALUES(1,?) ON CONFLICT(id) DO UPDATE SET book=excluded.book').run(JSON.stringify(book)));
  const revision=()=>db.prepare("SELECT coalesce(max(sequence),0) AS n FROM changes WHERE entity IN ('Document','Snippet','ScriptSection')").get().n;
  function getBook(){
    const stored=load().book;
    if(stored)return JSON.parse(stored);
    if(!existsSync(join(system,'source-archive/drive-publisher-baseline.json')))throw new HttpError(409,'Restore the verified Drive folder inventory first.');
    return baseline(system);
  }
  function config(book){
    if(!client.configured)throw new HttpError(503,'Google Drive authorization has not been connected to this installation.');
    if(env.FHB_NUCLEUS_DRIVE_FOLDER_ID!==book.root)throw new HttpError(409,'Bind the verified Google Drive folder before making a live comparison.');
  }
  async function desired(data){
    const formatter=await import(pathToFileURL(join(system,'handlers/syncToDrive.mjs')));
    return desiredFiles(data,formatter);
  }
  function state(){
    return {writerEnabled:enabled,connected:client.configured,renewable:client.renewable,running,revision:revision(),...status()};
  }
  async function preview(online=false){
    const book=getBook();
    if(online)config(book);
    const {data,revision:at}=await payload();
    const wanted=await desired(data);
    const rows=plan(book,wanted,online?await client.listing(book):retainedListing(book));
    return {source:online?'Live Drive folder':'Last verified Drive receipts',revision:at,procedures:wanted.size-1,
      totals:counts(rows),items:rows.filter(r=>r.action!=='unchanged'),state:state()};
  }
  async function publish(){
    if(running)throw new HttpError(409,'A Drive comparison or publication is already running.');
    if(!enabled||!client.renewable)throw new HttpError(503,'Enable the production writer with renewable Drive authorization after cutover.');
    running=true;
    const started=new Date().toISOString();
    try{
      const book=getBook();config(book);
      const {data,revision:at}=await payload();
      const wanted=await desired(data),listing=await client.listing(book);
      const totals=await publishCopies(book,wanted,listing,client,save);
      const done=new Date();
      const lastDay=newYorkDay(done);
      const receipt={lastSuccess:done.toISOString(),lastAttempt:started,lastRevision:at,
        lastNightlyDay:lastDay.hour>=2?lastDay.day:status().lastNightlyDay||null,totals,error:null};
      await saveStatus(receipt);nextTry=0;return {ok:true,total:wanted.size-1,...totals};
    }catch(err){
      nextTry=Date.now()+300000;
      await saveStatus({...status(),lastAttempt:started,error:err instanceof HttpError?err.message:'Publication failed before verification.',retryAfter:new Date(nextTry).toISOString()});
      throw err;
    }finally{running=false;}
  }
  async function due(){
    if(running||!enabled||!client.renewable||Date.now()<nextTry)return;
    const last=status(),ny=newYorkDay();
    if(last.retryAfter&&Date.parse(last.retryAfter)>Date.now())return;
    if(last.lastRevision!==revision()||ny.hour>=2&&last.lastNightlyDay!==ny.day)await publish();
  }
  return {state,preview,publish,due};
}
