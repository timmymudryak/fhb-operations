/** Execute the recovered Google Ads script against the running disposable Nucleus. */
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {readFileSync,existsSync} from 'node:fs';
import {join} from 'node:path';
import {DatabaseSync} from 'node:sqlite';
import vm from 'node:vm';

const [system,origin]=process.argv.slice(2);
if(!existsSync(join(system,'.disposable-operator-copy')) || !/^http:\/\/127\.0\.0\.1:\d+$/.test(origin))
  throw Error('The sender drill requires a marked disposable copy on loopback.');
const secret=readFileSync(0,'utf8').trim();
const db=new DatabaseSync(join(system,'nucleus.sqlite'),{readOnly:true});
const code=readFileSync(join(system,'server/google-ads-sender.gs'),'utf8');
const geos={901:['Washington County,Oregon,United States','County'],902:['Washington County,Alabama,United States','County'],
  903:['Oregon,United States','State']};
const geo=id=>'geoTargetConstants/'+id;
const event=(id,operation,type,negative)=>({campaign:{id:'recovery-c1',name:'Recovery campaign'},changeEvent:{
  resourceName:'customers/recovery/changeEvents/'+id,changeDateTime:'2099-02-03 10:00:00',resourceChangeOperation:operation,
  changeResourceName:'customers/recovery/campaignCriteria/recovery-c1~901',userEmail:'',
  [operation==='REMOVE'?'oldResource':'newResource']:{campaignCriterion:{type,negative,...(type==='LOCATION'?{location:{geoTargetConstant:geo(901)}}:{})}}}});
const events=[event('ev1','REMOVE','LOCATION',true),event('ev2','UPDATE','LOCATION',false),event('ev3','CREATE','KEYWORD',false),event('ev4','CREATE','LOCATION',undefined)];
const metrics={impressions:20,clicks:2,costMicros:3000000,conversions:1,conversionsValue:1};
const counts={};
const envelopes=[];
let mode='data', now='2099-02-04T12:00:00Z';
function search(query){
  let rows;
  if(query.includes('FROM change_event')){
    assert.match(query,/change_event\.change_date_time >= '\d{4}-\d{2}-\d{2} 00:00:00' AND change_event\.change_date_time < '/);
    assert.match(query,/ORDER BY change_event\.change_date_time ASC LIMIT 10000/);
    rows=events;
  } else if(query.includes('FROM geo_target_constant')){
    const ids=query.match(/IN \(([^)]+)\)/)[1].split(',');
    rows=ids.map(id=>({geoTargetConstant:{id,canonicalName:geos[id][0],targetType:geos[id][1]}}));
  } else if(query.includes('FROM campaign_criterion')){
    rows=[901,902].map(id=>({campaign:{id:'recovery-c1',name:'Recovery campaign'},campaignCriterion:{
      criterionId:id,location:{geoTargetConstant:geo(id)},negative:false}}));
  } else if(query.includes('FROM conversion_action')){
    rows=[{conversionAction:{id:'recovery-action',name:'Recovery conversion'}}];
  } else if(query.includes('FROM geographic_view')){
    if(mode==='unknown' && !query.includes('segments.conversion_action'))throw Error('Synthetic reporting interruption');
    const segments=query.includes('segments.conversion_action') ? {geoTargetCounty:geo(902),geoTargetState:geo(903),
      conversionAction:'customers/recovery/conversionActions/recovery-action'} : {geoTargetState:geo(903)};
    rows=mode==='data'?[{campaign:{id:'recovery-c1',name:'Recovery campaign'},segments,metrics}]:[];
  } else throw Error('The sender attempted an unexpected Google Ads operation.');
  let i=0;return {hasNext:()=>i<rows.length,next:()=>rows[i++]};
}
function deliver(url,opts){
  const path=new URL(url).pathname;
  assert.ok(['\/local/ads-ingest','\/local/ads-receipt'].includes(path));
  const body=JSON.parse(opts.payload);
  assert.equal(body.secret,secret);
  const response=execFileSync('curl',['--silent','--show-error','--max-time','100','-H','Content-Type: application/json',
    '--data-binary','@-','--write-out','\n%{http_code}',origin+path],{input:opts.payload,encoding:'utf8'});
  const split=response.lastIndexOf('\n'), status=Number(response.slice(split+1)), result=response.slice(0,split);
  counts[path]=(counts[path]||0)+1;
  if(path.endsWith('ingest')){delete body.secret;envelopes.push(body);}
  return {getResponseCode:()=>status,getContentText:()=>result};
}
const waitArray=new Int32Array(new SharedArrayBuffer(4));
class Clock extends Date{constructor(...args){super(...(args.length?args:[now]));}}
const mock={Date:Clock,Logger:{log:()=>{}},AdsApp:{search,currentAccount:()=>({getTimeZone:()=>'UTC'})},UrlFetchApp:{fetch:deliver},
  Utilities:{DigestAlgorithm:{SHA_256:'SHA-256'},computeDigest:(_,s)=>[...createHash('sha256').update(s).digest()],
    formatDate:(date,zone,format)=>date.toISOString().slice(0,format.includes('HH')?19:10).replace('T',' '),
    sleep:()=>Atomics.wait(waitArray,0,0,40)}};
const sandbox=vm.createContext(mock);
vm.runInContext(code,sandbox);
sandbox.SECRET=secret;sandbox.WEBHOOK_URL='https://staging.example/local/ads-ingest';
sandbox.BACKFILL_FROM='2099-02-02';sandbox.BACKFILL_TO='2099-02-02';
assert.deepEqual(Array.from(sandbox.buildDateList()),['2099-02-02']);
sandbox.BACKFILL_FROM='';sandbox.BACKFILL_TO='';
const rows=(entity,criteria)=>db.prepare("SELECT body FROM records WHERE entity=? AND "+criteria).all(entity).map(r=>JSON.parse(r.body));
const dayRows=(entity,day)=>rows(entity,"json_extract(body,'$.date')='"+day+"'");
sandbox.main();
assert.equal(envelopes.length,1);
assert.equal(envelopes[0].changes.length,1);
assert.equal(envelopes[0].changes[0].change,'removed');
assert.equal(envelopes[0].changes[0].action,'exclude');
assert.equal(envelopes[0].observedChanges.length,3);
const geoRows=()=>rows('GeoEntry',"json_extract(body,'$.importId')='2099-02-04'");
const first=geoRows();assert.equal(first.length,2);
assert.deepEqual(first.map(r=>r.fips).sort(),['01129','41067']);
assert.ok(first.every(r=>r.campaignIds.includes('recovery-c1')));
assert.ok(dayRows('LocationMetric','2099-02-03').some(r=>r.state==='Oregon'&&r.granularity==='state'&&r.cost===3));
assert.ok(dayRows('LocationConversion','2099-02-03').some(r=>r.county==='Washington County'&&r.state==='Alabama'&&r.conversionActionId==='recovery-action'));
sandbox.main();
assert.deepEqual(geoRows().map(r=>r.id).sort(), first.map(r=>r.id).sort());
assert.equal(dayRows('TargetingChange','2099-02-03').filter(r=>r.source==='change_event').length,1);
assert.equal(db.prepare("SELECT count(*) AS n FROM ads_event_history WHERE event_key LIKE 'observed:customers/recovery/%'").get().n,3);
const setting=key=>db.prepare("SELECT json_extract(body,'$.value') AS v FROM records WHERE entity='AppSetting' AND json_extract(body,'$.key')=?").get(key)?.v;
mode='zero';
for(const date of ['05','06']){now='2099-02-'+date+'T12:00:00Z';sandbox.main();}
assert.equal(setting('ads_zero_row_streak'),'2');
now='2099-02-07T12:00:00Z';assert.throws(()=>sandbox.main(),/3 consecutive reporting dates/);
assert.throws(()=>sandbox.main(),/3 consecutive reporting dates/);
assert.equal(setting('ads_zero_row_streak'),'3');
mode='unknown';now='2099-02-08T12:00:00Z';
assert.throws(()=>sandbox.main(),/Queries requiring review: countyPerformance/);
assert.equal(setting('ads_last_data_date'),'2099-02-03');
assert.equal(JSON.parse(setting('ads_ingest_status')).queries.countyPerformance.ok,false);
assert.equal(db.prepare("SELECT result FROM ads_daily_coverage WHERE day='2099-02-07'").get().result,'unknown');
assert.ok(counts['/local/ads-receipt']>=envelopes.length);

function submit(payload){
  const res=deliver(sandbox.WEBHOOK_URL,{payload:JSON.stringify({...payload,secret})});
  assert.equal(res.getResponseCode(),202);
  return JSON.parse(res.getContentText()).receipt;
}
function poll(receipt){
  for(let i=0;i<100;i++){
    const res=deliver(sandbox.WEBHOOK_URL.replace(/ingest$/,'receipt'),{payload:JSON.stringify({secret,receipt})});
    assert.equal(res.getResponseCode(),200);
    const r=JSON.parse(res.getContentText());if(r.status!=='pending')return r;
    Atomics.wait(waitArray,0,0,40);
  }
  assert.fail('The test receipt did not finish.');
}
const threeBefore=setting('ads_last_data_date'), correctedDay='2099-02-05';
const batch={reportDate:correctedDay,snapshotDate:'2099-02-09',runId:'b'.repeat(64),chunkCount:2,
  ingestStatus:{reportDate:correctedDay,queries:{countyPerformance:{ok:true,rows:2}}}};
const second=submit({...batch,chunk:2,conversionActions:[]});
assert.equal(poll(second).coverage.complete,false);
assert.equal(setting('ads_last_data_date'),threeBefore);
const firstPart=submit({...batch,chunk:1,conversionActions:[]});
assert.equal(poll(firstPart).coverage.complete,true);assert.equal(poll(second).coverage.complete,true);
assert.equal(setting('ads_last_data_date'),correctedDay);
assert.equal(JSON.parse(setting('ads_ingest_status')).reportDate,'2099-02-07');
const broken={reportDate:'2099-02-10',conversionActions:[{externalId:'rollback-fixture',name:'Receipt rollback'}],
  changes:[{eventId:'rollback-event',date:'2099-02-10',changeTime:'2099-02-10 10:00:00',campaignName:'Check',campaignId:'rk',
    criterionId:'rk',change:'invalid',action:'target',location:'Sample',level:'state'}]};
const failed=submit(broken);assert.equal(poll(failed).status,'failed');
assert.equal(rows('ConversionAction',"json_extract(body,'$.externalId')='rollback-fixture'").length,0);
assert.equal(submit(broken),failed);assert.equal(poll(failed).attempts,2);
const corrected=structuredClone(broken);corrected.changes[0].change='added';
const recovered=submit(corrected);assert.equal(poll(recovered).status,'completed');
assert.equal(rows('ConversionAction',"json_extract(body,'$.externalId')='rollback-fixture'").length,1);
assert.equal(recovered,submit(corrected));
assert.equal(dayRows('TargetingChange','2099-02-10').filter(r=>r.campaignId==='rk').length,1);

const historical=Array.from({length:52338},(_,i)=>({
  criterionId:String(i%2200),action:'target',level:'county',raw:'Example county '+(i%2200),state:'Example',county:'County '+(i%2200),
  fips:null,campaignId:String(Math.floor(i/2200)),campaign:'Campaign '+Math.floor(i/2200)}));
const grouped=sandbox.groupTargeting(historical);
assert.equal(grouped.groups.reduce((sum,g)=>sum+g.members.length,0),historical.length);
assert.ok(JSON.stringify(grouped).length<JSON.stringify(historical).length/4);
db.close();
console.log('Replacement sender verified through six fixture feeds, correct county identity, event replay, dry days, failed inquiries, reordered parts, transaction rollback and repaired delivery. Grouping retained all 52,338 sample memberships.');
