import test from 'node:test';
import assert from 'node:assert/strict';
import {driveClient} from './server/drive-client.mjs';
import {businessDigest,desiredFiles,plan,retainedListing,FOLDER,FULL,ROOT_NAME,sha} from './server/drive-plan.mjs';
import {newYorkDay,publishCopies} from './server/drive-job.mjs';
import {preserveOriginalExport} from './server/source-export.mjs';

const formatter={slugify:v=>v.toLowerCase(),docToMarkdown:(d,s,k)=>[d.title,d.body,...s.map(r=>r.body),...k.map(r=>r.body)].join('\n')};
function data(){
  return {exported_at:'2026-01-10T12:00:00Z',documents:[{id:'A',title:'First',body:'Read this.',category:'One'},{id:'B',title:'Second',body:'Second text.',category:'One'}],
    snippets:[],script_sections:[],changelog:[],onboarding_progress:[],copy_events:[]};
}
function setup(){
  const payload=data(),desired=desiredFiles(payload,formatter);
  const book={root:'root',folders:{One:'one',_removed:'retired'},files:{}};
  let counter=0;
  for(const [key,r] of desired)book.files[key]={id:'original'+(++counter),category:r.category,name:r.name,hash:r.hash,meaning:r.meaning};
  let store=new Map(retainedListing(book).map(r=>[r.id,{...r,version:'1',etag:'first',capabilities:{canEdit:true,canAddChildren:true}}]));
  const writes=[];
  const client={get:async k=>structuredClone(store.get(k)||null),children:async parent=>[...store.values()].filter(v=>v.parents.includes(parent)),
    reserve:async()=>'allocated'+(++counter),
    folder:async(id,name,parent)=>{if(!store.has(id))store.set(id,{id,name,parents:[parent],mimeType:FOLDER,version:'1'});return store.get(id);},
    write:async({key,source,parent,prior,metadataOnly})=>{
      writes.push(key);const r={id:key,name:source.name,parents:[parent],mimeType:source.mime||prior.mimeType,
        sha256Checksum:metadataOnly?prior.sha256Checksum:sha(source.text),version:String(Number(prior?.version||0)+1),etag:'new',capabilities:{canEdit:true}};
      store.set(key,r);return structuredClone(r);
    }};
  return {payload,book,store,client,writes,listing:()=>[...store.values()].map(r=>structuredClone(r))};
}
test('the nightly export ignores timestamp and collection order but preserves original content and child order',()=>{
  const {payload,book,listing}=setup();
  payload.exported_at='2027-01-01';payload.documents.reverse();
  assert.ok(plan(book,desiredFiles(payload,formatter),listing()).every(r=>r.action==='unchanged'));
  payload.documents[0].body='Edited';
  assert.equal(plan(book,desiredFiles(payload,formatter),listing()).filter(r=>r.action==='update').length,2);
  payload.documents.push(payload.documents[0]);assert.throws(()=>businessDigest(payload),/duplicated/);
  assert.deepEqual(newYorkDay(new Date('2026-11-01T06:30:00Z')),{day:'2026-11-01',hour:1});
  assert.deepEqual(newYorkDay(new Date('2026-03-08T07:30:00Z')),{day:'2026-03-08',hour:3});
});
test('original blank fields and equal-ranked sections survive CSV transfer and subsequent real edits',()=>{
  const original=data();original.documents[0].summary='';
  original.script_sections=['prior-first','prior-second'].map(id=>({id,section_order:2,body:id}));
  const imported=structuredClone(original);
  imported.documents[0].summary=null;imported.documents[0].absent_optional_field=null;
  imported.script_sections.reverse();
  let repaired=preserveOriginalExport(imported,original);
  assert.deepEqual(repaired.documents,original.documents);assert.deepEqual(repaired.script_sections,original.script_sections);
  imported.documents[0].summary='New business instructions';
  imported.script_sections[0].section_order=1;
  repaired=preserveOriginalExport(imported,original);
  assert.equal(repaired.documents[0].summary,'New business instructions');
  assert.equal(repaired.script_sections[0].id,'prior-second');
});
test('a matching full export with a different capture time is adopted without rewriting the shared file',async()=>{
  const f=setup(),wanted=desiredFiles(f.payload,formatter);
  const key=f.book.files[FULL].id,remote=f.store.get(key);
  remote.sha256Checksum=sha('different capture time');remote.meaning=wanted.get(FULL).meaning;
  await publishCopies(f.book,wanted,f.listing(),f.client,async()=>{});
  assert.deepEqual(f.writes,[]);assert.equal(f.book.files[FULL].hash,remote.sha256Checksum);
});
test('rename, category move, new SOP and retirement confirm physical IDs and leave independent files alone',async()=>{
  const f=setup();
  f.store.set('personal',{id:'personal',name:'private-note.md',parents:['one'],mimeType:'text/markdown',sha256Checksum:'unrelated',version:'1'});
  const originalA=f.book.files.A.id,originalB=f.book.files.B.id;
  f.payload.documents=[{...f.payload.documents[0],title:'Renamed',category:'Two'}, {id:'C',title:'New',body:'Write this.',category:'Two'}];
  const want=desiredFiles(f.payload,formatter),saved=[];
  const result=await publishCopies(f.book,want,f.listing(),f.client,async b=>saved.push(structuredClone(b)));
  assert.equal(result.create,1);assert.equal(result.retire,1);assert.equal(result.update,2);
  assert.equal(f.book.files.A.id,originalA);assert.equal(f.book.files.B.id,originalB);
  assert.deepEqual(f.store.get(originalB).parents,['retired']);assert.equal(f.store.get('personal').sha256Checksum,'unrelated');
  assert.ok(saved.some(s=>Object.keys(s.reservations).length));assert.deepEqual(f.book.reservations,{});
  assert.ok(plan(f.book,want,f.listing()).every(r=>r.action==='unchanged'));
  assert.equal(f.book.files[FULL].hash,want.get(FULL).hash);
});
test('content races, missing files and conflicting paths stop the full publication before an overwrite',async()=>{
  for(const issue of ['edited','removed','collision','category','independent-move']){
    const f=setup(),id=f.book.files.A.id;
    if(issue==='edited')f.store.get(id).sha256Checksum='independent';
    if(issue==='removed')f.store.delete(id);
    if(issue==='collision')f.store.set('other',{...f.store.get(id),id:'other'});
    if(issue==='category')f.store.get('one').name='Changed category';
    if(issue==='independent-move')f.store.get(id).parents=['outside'];
    await assert.rejects(publishCopies(f.book,desiredFiles(f.payload,formatter),f.listing(),f.client,async()=>{}),/need review/);
    assert.deepEqual(f.writes,[]);
  }
  const f=setup(),id=f.book.files.A.id,scan=f.listing();f.payload.documents[0].body='New';
  f.store.get(id).version='2';
  await assert.rejects(publishCopies(f.book,desiredFiles(f.payload,formatter),scan,f.client,async()=>{}),/after comparison/);
  assert.equal(f.writes.length,0);
});
test('a lost publication receipt reuses the reserved Drive identity and cannot duplicate a procedure',async()=>{
  const f=setup();
  f.payload.documents.push({id:'C',title:'Added',body:'New procedure',category:'One'});
  const want=desiredFiles(f.payload,formatter);
  let saved=structuredClone(f.book),crashed=false;
  await assert.rejects(publishCopies(f.book,want,f.listing(),f.client,async book=>{
    if(book.files.C&&!crashed){crashed=true;throw Error('Simulated stopped process');}
    saved=structuredClone(book);
  }),/stopped process/);
  const reserved=saved.reservations['file:C'];assert.ok(reserved&&f.store.has(reserved));
  await publishCopies(saved,want,f.listing(),f.client,async()=>{});
  assert.equal(saved.files.C.id,reserved);
  assert.equal(f.writes.filter(id=>id===reserved).length,1);
});
test('Drive comparison follows every page, retries rate limits and refuses incomplete or repeated pages',async()=>{
  for(const mode of ['ok','repeated','incomplete']){
    let n=0;
    const client=driveClient({FHB_NUCLEUS_DRIVE_ACCESS_TOKEN:'fixture'},async target=>{
      const u=new URL(target);
      if(u.pathname.endsWith('/root'))return Response.json({id:'root',name:ROOT_NAME,mimeType:FOLDER,capabilities:{canAddChildren:true}});
      n++;
      if(n===1)return new Response(null,{status:429});
      if(n===2)return Response.json({files:[{id:'first',parents:['root']}],nextPageToken:'next'});
      assert.equal(u.searchParams.get('pageToken'),'next');
      return Response.json({files:[{id:'second',parents:['root']}],incompleteSearch:mode==='incomplete',nextPageToken:mode==='repeated'?'next':null});
    },async()=>{});
    if(mode==='ok')assert.equal((await client.listing({root:'root',folders:{}})).length,2);
    else await assert.rejects(client.listing({root:'root',folders:{}}),/incomplete|repeated/);
  }
});
test('Google tokens renew once, outgoing file edits condition on the verified version, and failures stay visible',async()=>{
  let refreshed=0,uploads=0;
  const client=driveClient({FHB_NUCLEUS_DRIVE_CLIENT_ID:'sample',FHB_NUCLEUS_DRIVE_CLIENT_SECRET:'sample',FHB_NUCLEUS_DRIVE_REFRESH_TOKEN:'sample'},async(target,opt)=>{
    if(target.includes('oauth2.googleapis.com')){refreshed++;return Response.json({access_token:'sample',expires_in:3600});}
    if(opt.method==='PATCH'){uploads++;assert.equal(opt.headers['If-Match'],'tag');assert.equal(opt.method,'PATCH');return new Response(null,{status:412});}
    return Response.json({id:'existing',parents:['parent'],name:'name.md'},{headers:{etag:'tag'}});
  });
  const prior={id:'existing',etag:'tag',capabilities:{canEdit:true},parents:['parent']};
  const input={key:'existing',parent:'parent',source:{name:'name.md',mime:'text/markdown',text:'text'},prior};
  await client.get('existing');await assert.rejects(client.write(input),/changed during publication/);
  await assert.rejects(client.write({...input,prior:{...prior,etag:null}}),/conditionally/);
  assert.equal(refreshed,1);assert.equal(uploads,1);
});
