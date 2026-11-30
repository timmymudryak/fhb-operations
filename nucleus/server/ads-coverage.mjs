import {HttpError} from './data.mjs';

export function day(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const instant = new Date(value + 'T00:00:00Z');
  return Number.isFinite(instant.getTime()) && instant.toISOString().slice(0, 10) === value;
}

function daysBefore(value, offset) {
  const instant = new Date(value + 'T00:00:00Z');
  instant.setUTCDate(instant.getUTCDate() - offset);
  return instant.toISOString().slice(0, 10);
}

export function adsCoverage(store) {
  const db = store.db;
  const settings = store.entity('AppSetting', null, true);
  db.exec(`CREATE TABLE IF NOT EXISTS ads_delivery_parts(
    run_id TEXT NOT NULL, part INTEGER NOT NULL, total INTEGER NOT NULL, receipt TEXT NOT NULL UNIQUE,
    PRIMARY KEY(run_id,part));
    CREATE TABLE IF NOT EXISTS ads_receipt_results(receipt TEXT PRIMARY KEY,body TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS ads_daily_coverage(day TEXT PRIMARY KEY, result TEXT NOT NULL);`);
  const get = key => settings.filter({key}, 'id', 1)[0];
  function put(key, value) {
    const row = get(key);
    if (!row) settings.create({key, value});
    else if (row.value !== value) settings.update(row.id, {value});
  }
  const remember = db.prepare('INSERT OR IGNORE INTO ads_daily_coverage VALUES(?,?)');
  function seed() {
    if (db.prepare('SELECT 1 FROM ads_daily_coverage LIMIT 1').get()) return;
    let old;
    try { old = JSON.parse(get('ads_ingest_status')?.value || 'null'); } catch { return; }
    if (!old || !day(old.reportDate)) return;
    const last = get('ads_last_data_date')?.value;
    if (day(last) && last <= old.reportDate) remember.run(last, 'data');
    const query = old.queries?.countyPerformance;
    if (query?.ok === true && Number.isInteger(query.rows) && query.rows > 0) remember.run(old.reportDate, 'data');
    if (query?.ok === true && query.rows === 0) {
      const n = Number(old.zeroRowStreak);
      const length = Number.isInteger(n) && n > 0 ? n : 1;
      for (let i = 0; i < length; i++) {
        const date = daysBefore(old.reportDate, i);
        if ((day(last) && date <= last) || date < '2000-01-01') break;
        remember.run(date, 'zero');
      }
    }
  }
  function summary(reportDate) {
    const prior=db.prepare('SELECT day,result FROM ads_daily_coverage WHERE day<=? ORDER BY day DESC');
    let streak=0;
    for(const item of prior.iterate(reportDate)){
      if(item.result!=='zero' || item.day!==daysBefore(reportDate,streak))break;
      streak++;
    }
    const last=db.prepare("SELECT max(day) AS last FROM ads_daily_coverage WHERE result='data' AND day<=?").get(reportDate).last;
    return {zeroRowStreak:streak,lastDataDate:last || ''};
  }
  function record(payload, receipt, run) {
    if (!payload.ingestStatus) return;
    const part = payload.chunk ?? 1, total = payload.chunkCount ?? 1;
    const existing = db.prepare('SELECT receipt,total FROM ads_delivery_parts WHERE run_id=? AND part=?').get(run, part);
    if (existing && (existing.receipt !== receipt || existing.total !== total))
      throw new HttpError(409, 'The sender reused a report part for different contents.');
    db.prepare('INSERT OR IGNORE INTO ads_delivery_parts VALUES(?,?,?,?)').run(run, part, total, receipt);
    const progress = db.prepare('SELECT count(*) AS count,min(total) AS low,max(total) AS high FROM ads_delivery_parts WHERE run_id=?').get(run);
    if (progress.low !== total || progress.high !== total) throw new HttpError(409, 'The report part count changed.');
    const result = {reportDate: payload.reportDate, complete: progress.count === total, receivedParts: progress.count, expectedParts: total};
    if (result.complete && !payload.isBackfill) {
      seed();
      const query = payload.ingestStatus.queries?.countyPerformance;
      const outcome = query?.ok === true && Number.isInteger(query.rows) && query.rows >= 0
        ? (query.rows ? 'data' : 'zero') : 'unknown';
      db.prepare('INSERT INTO ads_daily_coverage VALUES(?,?) ON CONFLICT(day) DO UPDATE SET result=excluded.result')
        .run(payload.reportDate, outcome);
      Object.assign(result, {performance: outcome},summary(payload.reportDate));
      const latest = db.prepare('SELECT max(day) AS d FROM ads_daily_coverage').get().d;
      const current=summary(latest);
      let details;
      if(latest===payload.reportDate) details={...payload.ingestStatus,reportDate:payload.reportDate,
        receivedAt:new Date().toISOString(),chunk:part,chunkCount:total};
      else {try{details=JSON.parse(get('ads_ingest_status')?.value || 'null');}catch{}}
      put('ads_zero_row_streak',String(current.zeroRowStreak));
      put('ads_last_data_date',current.lastDataDate);
      if(details?.reportDate===latest)put('ads_ingest_status',JSON.stringify({...details,...current}));
    }
    db.prepare('INSERT INTO ads_receipt_results VALUES(?,?)').run(receipt, JSON.stringify(result));
  }
  function result(receipt) {
    const row = db.prepare('SELECT body FROM ads_receipt_results WHERE receipt=?').get(receipt);
    if (!row) return null;
    const saved=JSON.parse(row.body);
    if(saved.complete) return saved;
    const finished=db.prepare(`SELECT r.body FROM ads_receipt_results r JOIN ads_delivery_parts p ON p.receipt=r.receipt
      WHERE p.run_id=(SELECT run_id FROM ads_delivery_parts WHERE receipt=?) AND json_extract(r.body,'$.complete')=1 LIMIT 1`).get(receipt);
    return finished ? JSON.parse(finished.body) : saved;
  }
  return {record, result};
}
