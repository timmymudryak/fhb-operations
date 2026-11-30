import {createHash, timingSafeEqual} from 'node:crypto';
import {HttpError} from './data.mjs';
import {adsCoverage,day} from './ads-coverage.mjs';
import {adsEvents} from './ads-events.mjs';

const allowed = ['geoTargets','locationMetrics','conversionMetrics','conversionActions','targeting','changes'];
const hash = value => createHash('sha256').update(value).digest();

function stable(value){
  if (Array.isArray(value)) return value.map(stable);
  if (!value || typeof value !== 'object') return value;
  return Object.fromEntries(Object.keys(value).sort().map(key=>[key,stable(value[key])]));
}

export function adsInbox(store, tx, execute){
  const db=store.db;
  db.exec(`CREATE TABLE IF NOT EXISTS ads_inbox(
    id TEXT PRIMARY KEY, payload TEXT, status TEXT NOT NULL, received_at TEXT NOT NULL,
    completed_at TEXT, attempts INTEGER NOT NULL DEFAULT 0, error TEXT)`);
  const configured=()=>store.entity('AppSetting',null,true).filter({key:'ads_webhook_secret'},'id',1)[0]?.value;
  const coverage=adsCoverage(store);
  const events=adsEvents(store);

  function authenticate(body){
    const secret=configured();
    if (!secret) throw new HttpError(503,'The Ads intake has not been connected.');
    if (typeof body?.secret!=='string' || !timingSafeEqual(hash(body.secret),hash(secret))) throw new HttpError(401,'Invalid sender.');
  }
  function receipt(body){
    authenticate(body);
    if (!/^[a-f0-9]{64}$/.test(body.receipt || '')) throw new HttpError(422,'Expected a delivery receipt.');
    const row=db.prepare('SELECT status,attempts,received_at,completed_at,error FROM ads_inbox WHERE id=?').get(body.receipt);
    if(!row)throw new HttpError(404,'Unknown delivery receipt.');
    return {receipt:body.receipt,...row,coverage:coverage.result(body.receipt)};
  }
  async function accept(body){
    authenticate(body);
    const {secret:discard,...payload}=body;
    if (!day(payload.reportDate || payload.snapshotDate) || (payload.snapshotDate && !day(payload.snapshotDate))) throw new HttpError(422,'Expected a reporting date.');
    if (payload.ingestStatus && (!day(payload.reportDate) || !payload.ingestStatus.queries ||
        (payload.ingestStatus.reportDate && payload.ingestStatus.reportDate!==payload.reportDate))) throw new HttpError(422,'The query status needs a matching report date.');
    const part=payload.chunk??1, total=payload.chunkCount??1;
    if(!Number.isSafeInteger(part)||!Number.isSafeInteger(total)||part<1||part>total)throw new HttpError(422,'Invalid report part number.');
    if(payload.runId!=null && !/^[a-f0-9]{64}$/.test(payload.runId))throw new HttpError(422,'Invalid report run identifier.');
    if (!allowed.some(key=>Array.isArray(payload[key])) && !payload.ingestStatus && !Array.isArray(payload.targetGroups)) throw new HttpError(422,'No recognized report contents.');
    if(payload.targetGroups!=null && (payload.targeting!=null || !Array.isArray(payload.targetGroups) || !Array.isArray(payload.campaignNames)))throw new HttpError(422,'Invalid grouped targeting snapshot.');
    for (const key of allowed) if(payload[key]!=null && !Array.isArray(payload[key])) throw new HttpError(422,'Invalid report section.');
    if(payload.observedChanges!=null && !Array.isArray(payload.observedChanges))throw new HttpError(422,'Invalid change-event observations.');
    const encoded=JSON.stringify(stable(payload)), id=hash(encoded).toString('hex');
    await tx(()=>{
      db.prepare("INSERT INTO ads_inbox(id,payload,status,received_at) VALUES(?,?,'pending',?) ON CONFLICT(id) DO NOTHING").run(id,encoded,new Date().toISOString());
      db.prepare("UPDATE ads_inbox SET status='pending',error=NULL WHERE id=? AND status='failed' AND attempts<3").run(id);
    });
    const record=db.prepare('SELECT status FROM ads_inbox WHERE id=?').get(id);
    return {ok:record.status!=='failed',accepted:record.status!=='failed',receipt:id,status:record.status};
  }

  let working=false;
  async function drain(){
    if(working || !configured())return;
    working=true;
    try {
      const job=db.prepare("SELECT id,payload FROM ads_inbox WHERE status='pending' ORDER BY received_at,id LIMIT 1").get();
      if(!job)return;
      try {
        await tx(async()=>{
          const fresh=db.prepare("SELECT status FROM ads_inbox WHERE id=?").get(job.id);
          if(fresh?.status!=='pending')return;
          const payload=JSON.parse(job.payload);
          const {ingestStatus,changes,observedChanges,targetGroups,campaignNames,...records}=payload;
          if(targetGroups){
            const names=new Map(campaignNames);
            records.targeting=targetGroups.flatMap(({members,...geo})=>members.map(campaignId=>{
              if(!names.has(campaignId))throw new Error('The targeting snapshot refers to an unknown campaign.');
              return {...geo,campaignId,campaign:names.get(campaignId)};
            }));
          }
          if(records.targeting && (ingestStatus?.queries?.targeting?.ok===false ||
              (ingestStatus?.queries?.targeting && ingestStatus.queries.targeting.rows!==records.targeting.length) ||
              (!records.targeting.length && ingestStatus?.queries?.targeting?.ok!==true))) delete records.targeting;
          await execute({...records,secret:configured()});
          if (!payload.isBackfill) events(changes,observedChanges);
          if(ingestStatus){
            const legacy=payload.chunkCount>1?hash(JSON.stringify(stable([payload.reportDate,payload.snapshotDate,payload.isBackfill,payload.chunkCount,ingestStatus]))).toString('hex'):job.id;
            coverage.record(payload,job.id,payload.runId||legacy);
          }
          db.prepare("UPDATE ads_inbox SET status='completed',attempts=attempts+1,completed_at=?,payload=NULL,error=NULL WHERE id=?").run(new Date().toISOString(),job.id);
        });
      } catch {
        await tx(()=>db.prepare("UPDATE ads_inbox SET status='failed',attempts=attempts+1,error=? WHERE id=? AND status='pending'").run('The report was rolled back. Check its format and retry.',job.id));
      }
    } finally {working=false;}
  }
  return {accept,drain,receipt};
}
