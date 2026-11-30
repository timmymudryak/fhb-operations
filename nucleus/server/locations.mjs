import {createHash} from 'node:crypto';
import {HttpError} from './data.mjs';
import {day} from './ads-coverage.mjs';

const fields = {
  LocationMetric: ['date','fips','state','county','campaignId','campaignName','cost','impressions','clicks','conversions','conversionValue'],
  LocationConversion: ['date','fips','state','county','campaignId','conversionActionId','conversions'],
  GeoEntry: ['id','importId','raw','level','action','fips','state','county','campaign','campaigns','lat','lng','cost','impressions','clicks','conversions'],
  TargetingChange: ['id','date','changeTime','fips','state','county','level','change','action','location','campaignId','campaignName','user','criterionId','source'],
};
const importKey="json_extract(body,'$.importId')";
const imported="coalesce(json_extract(body,'$.importedAt'),json_extract(body,'$.created_date'),'')";
const dayPattern="'[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'";
const effective='CASE WHEN '+importKey+' GLOB '+dayPattern+' THEN '+importKey+' ELSE substr('+imported+',1,10) END';
const reportDate="json_extract(body,'$.date')";

export function prepareLocations(store) {
  store.db.exec(`CREATE INDEX IF NOT EXISTS location_snapshot_latest ON records(${effective} DESC,${imported} DESC,id) WHERE entity='GeoEntry';
    CREATE INDEX IF NOT EXISTS ads_snapshot_date ON records(${importKey}) WHERE entity='GeoEntry';
    CREATE TABLE IF NOT EXISTS geo_snapshot_receipts(import_id TEXT PRIMARY KEY, kind TEXT NOT NULL, effective_day TEXT NOT NULL,
      received_at TEXT NOT NULL, content_hash TEXT, row_count INTEGER NOT NULL);
    CREATE INDEX IF NOT EXISTS geo_receipt_order ON geo_snapshot_receipts(effective_day DESC,received_at DESC,import_id);`);
}

function subtract(date, n) {
  const d=new Date(date+'T00:00:00Z');
  d.setUTCDate(d.getUTCDate()-n);
  return d.toISOString().slice(0,10);
}

function columnData(db, kind, clause, args, order) {
  const keys=fields[kind];
  // Families and field names are fixed above. Values and dates remain bound.
  const projection=keys.map(k=>"'$."+k+"'").join(',');
  const query=db.prepare("SELECT json_extract(body,"+projection+") AS values_json FROM records WHERE entity='"+kind+"' AND "+clause+" ORDER BY "+order);
  return {fields:keys, rows:query.all(...args).map(row=>JSON.parse(row.values_json))};
}

function latestSnapshot(db,end) {
  const found=db.prepare("SELECT "+importKey+" AS id,"+effective+" AS day,"+imported+" AS at FROM records WHERE entity='GeoEntry' AND "+effective+"<=? ORDER BY "+effective+" DESC,"+imported+" DESC,id LIMIT 1").get(end);
  const received=db.prepare('SELECT import_id AS id,effective_day AS day,received_at AS at FROM geo_snapshot_receipts WHERE effective_day<=? ORDER BY effective_day DESC,received_at DESC,import_id LIMIT 1').get(end);
  if(!received)return found || null;
  if(!found || received.day>found.day || (received.day===found.day && received.at>=found.at))return received;
  return found;
}

export function locationsReport(store, user, end, days) {
  if(!user || Object.keys(fields).some(kind=>store.schemas.get(kind)?.rls?.read!==null))
    throw new HttpError(403,'This installation restricts access to the Locations report.');
  if(!day(end) || ![7,30,90].includes(days))throw new HttpError(400,'Choose a valid date and a 7, 30 or 90 day period.');
  const db=store.db, start=subtract(end,days-1), previousStart=subtract(start,days);
  const range=reportDate+' BETWEEN ? AND ?';
  const first=previousStart<subtract(start,14)?previousStart:subtract(start,14);
  const latest=latestSnapshot(db,end);
  const entries=columnData(db,'GeoEntry',latest ? importKey+' IS ?':'0',latest?[latest.id]:[],'id');
  const byDate=reportDate+' DESC,id';
  const metrics=columnData(db,'LocationMetric',range,[first,end],byDate);
  const conversions=columnData(db,'LocationConversion',range,[first,end],byDate);
  const changes=columnData(db,'TargetingChange',range,[start,end],byDate);
  const latestMetric=db.prepare("SELECT max("+reportDate+") AS day FROM records WHERE entity='LocationMetric' AND "+reportDate+"<=?").get(end).day;
  const settings={};
  if(user.role==='admin'){
    const config=store.entity('AppSetting',user);
    for(const [key,field] of [['locations_target_cpl','targetCpl'],['locations_min_spend','minSpend'],['locations_min_leads','minLeads']]){
      const n=Number(config.filter({key},'id',1)[0]?.value);
      if(Number.isFinite(n) && n>0)settings[field]=n;
    }
    const selected=config.filter({key:'locations_conversion_actions'},'id',1)[0]?.value;
    if(selected){
      let ids;
      try{ids=JSON.parse(selected);}catch{}
      if(!Array.isArray(ids))throw new HttpError(409,'Review saved conversion action selections in Locations settings.');
      settings.conversionActions=ids.map(String);
    } else {
      settings.conversionActions=store.entity('ConversionAction',user).filter({selected:true},'id',250000).map(row=>String(row.externalId));
    }
  }
  const coverage=db.prepare('SELECT day,result FROM ads_daily_coverage WHERE day BETWEEN ? AND ?').all(first,end);
  const zeroDays=new Set(coverage.filter(r=>r.result==='zero').map(r=>r.day));
  const unknownDays=coverage.filter(r=>r.result==='unknown').map(r=>r.day);
  // The original Base44 result is the pre-transfer source for confirmed empty dates.
  const status=db.prepare("SELECT json_extract(body,'$.value') AS value FROM records WHERE entity='AppSetting' AND json_extract(body,'$.key')='ads_ingest_status' LIMIT 1").get();
  if(status){
    let saved;try{saved=JSON.parse(status.value);}catch{}
    const q=saved?.queries?.countyPerformance;
    if(q?.ok===true && q.rows===0 && saved.reportDate>=first && saved.reportDate<=end &&
      !coverage.some(row=>row.day===saved.reportDate))zeroDays.add(saved.reportDate);
  }
  return {zeroDays:[...zeroDays],unknownDays,range:{start,end},prevRange:{start:previousStart,end:subtract(start,1)},latestMetric,snapshot:latest,
    metrics,conversions,entries,changes,settings};
}

export function importLocations(store,user,input) {
  if(user.role!=='admin')throw new HttpError(403,'Administrator required to import targeting.');
  if(!Array.isArray(input?.entries) || !input.entries.length)throw new HttpError(422,'The files contain no targeting rows.');
  if(!/^[a-f0-9-]{36}$/.test(input.requestId || ''))throw new HttpError(422,'Missing import identity.');
  const id='manual-'+input.requestId;
  const digest=createHash('sha256');
  const allowed=['raw','level','action','state','county','fips','campaign','lat','lng','cost','clicks','impressions','conversions'];
  const rows=input.entries.map(item=>{
    if(!item || typeof item.raw!=='string' || !item.raw.trim() || !['target','exclude'].includes(item.action) ||
       !['county','state','country','city'].includes(item.level))throw new HttpError(422,'A targeting row is missing its location, level or direction.');
    const row=Object.fromEntries(allowed.filter(key=>item[key]!=null).map(key=>[key,item[key]]));
    digest.update(JSON.stringify(row)+'\n');
    return row;
  });
  const sum=digest.digest('hex'), db=store.db;
  const previous=db.prepare('SELECT content_hash,row_count FROM geo_snapshot_receipts WHERE import_id=?').get(id);
  if(previous){
    if(previous.content_hash!==sum)throw new HttpError(409,'The same import identity was used for different files.');
    return {importId:id,rows:previous.row_count};
  }
  const instant=new Date().toISOString(), entity=store.entity('GeoEntry',user);
  for(const row of rows)entity.create({...row,importId:id,importedAt:instant});
  db.prepare('INSERT INTO geo_snapshot_receipts VALUES(?,?,?,?,?,?)').run(id,'manual',instant.slice(0,10),instant,sum,rows.length);
  return {importId:id,rows:rows.length};
}
