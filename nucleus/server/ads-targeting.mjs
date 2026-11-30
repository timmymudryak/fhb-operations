// Compare complete daily snapshots. A county's state and the targeting direction
// are part of its identity even when the incoming row has no FIPS or Google ID.
const identity = r => JSON.stringify([r.level, r.action, r.state || '', r.level === 'county' ? r.county : r.raw]);
const changeKey = r => JSON.stringify([r.change, r.level, r.action, r.state || '', r.level === 'county' ? r.county : r.location]);

function reconcile(entity, old, wanted, key) {
  const existing = new Map();
  for (const row of old) {
    const id = key(row);
    if (!existing.has(id)) existing.set(id, []);
    existing.get(id).push(row);
  }
  for (const row of wanted) {
    const group = existing.get(key(row));
    const prior = group?.shift();
    if (!prior) entity.create(row);
    else if (Object.entries(row).some(([k,v]) => k !== 'importedAt' && JSON.stringify(prior[k]) !== JSON.stringify(v)))
      entity.update(prior.id, row);
  }
  for (const group of existing.values()) for (const row of group) entity.delete(row.id);
}

export function saveTargeting(store, date, rows, maps, resolveFips) {
  const db = store.db;
  db.exec(`CREATE TABLE IF NOT EXISTS ads_snapshot_days(day TEXT PRIMARY KEY);
    CREATE INDEX IF NOT EXISTS ads_snapshot_date ON records(json_extract(body,'$.importId')) WHERE entity='GeoEntry';
    CREATE INDEX IF NOT EXISTS ads_changes_date ON records(json_extract(body,'$.date')) WHERE entity='TargetingChange'`);
  const groups = new Map();
  for (const r of rows) {
    const key = identity(r);
    if (!groups.has(key)) groups.set(key, {example:r, campaigns:new Map()});
    if (r.campaignId || r.campaign) groups.get(key).campaigns.set(String(r.campaignId || ''), r.campaign || '');
  }
  const now = new Date().toISOString();
  const entries = Array.from(groups.values(), ({example:r,campaigns}) => {
    const members = [...campaigns].sort(([a],[b]) => a.localeCompare(b));
    const fips = r.fips || (r.level === 'county' ? resolveFips(maps,r.state,r.county) :
      r.level === 'state' ? maps?.stateNameToFips.get((r.state || '').toLowerCase()) : null);
    return {raw:r.raw, action:r.action, level:r.level, state:r.state || null, county:r.county || null, fips:fips || null,
      campaign:members[0]?.[1] || null, campaignId:members[0]?.[0] || null, campaigns:[...new Set(members.map(m=>m[1]))],
      campaignIds:members.map(m=>m[0]), criterionId:r.criterionId || null, clicks:0, impressions:0, cost:0, conversions:0,
      importId:date, importedAt:now};
  });
  const geo = store.entity('GeoEntry', null, true);
  const changes = store.entity('TargetingChange', null, true);
  const byDay = db.prepare("SELECT body FROM records WHERE entity='GeoEntry' AND json_extract(body,'$.importId')=? ORDER BY id");
  const load = d => d ? byDay.all(d).map(r=>JSON.parse(r.body)) : [];
  reconcile(geo, load(date), entries, identity);
  db.prepare('INSERT OR IGNORE INTO ads_snapshot_days VALUES(?)').run(date);
  db.prepare("INSERT INTO geo_snapshot_receipts VALUES(?,'daily',?,?,NULL,?) ON CONFLICT(import_id) DO UPDATE SET row_count=excluded.row_count").run(date,date,now,entries.length);
  // A corrected older snapshot can also change the next snapshot's net difference.
  const neighboring = db.prepare(`SELECT day FROM ads_snapshot_days UNION
    SELECT DISTINCT json_extract(body,'$.importId') FROM records WHERE entity='GeoEntry'
      AND json_extract(body,'$.importId') GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' ORDER BY 1`).all().map(r=>r.day);
  const pos = neighboring.indexOf(date);
  const existingDiff = db.prepare("SELECT body FROM records WHERE entity='TargetingChange' AND json_extract(body,'$.date')=? AND json_extract(body,'$.source')='diff' ORDER BY id");
  for (const i of [pos,pos+1]) {
    if (i >= neighboring.length) break;
    const here = neighboring[i], previous = new Map(load(neighboring[i-1]).map(r=>[identity(r),r]));
    const current = new Map((here===date ? entries : load(here)).map(r=>[identity(r),r]));
    const difference = [];
    for (const [items,other,op] of [[current,previous,'added'],[previous,current,'removed']]) {
      for (const [key,row] of items) if (!other.has(key)) difference.push({date:here, source:'diff', change:op,
        campaignName:row.campaigns?.join(', ') || row.campaign || '', campaignId:row.campaignId || '', location:row.raw,
        action:row.action, level:row.level, fips:row.fips || null, state:row.state || null, county:row.county || null});
    }
    reconcile(changes, existingDiff.all(here).map(r=>JSON.parse(r.body)), difference, changeKey);
  }
}
