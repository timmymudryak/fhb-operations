import {createHash} from 'node:crypto';

export function adsEvents(store) {
  const db = store.db;
  db.exec('CREATE TABLE IF NOT EXISTS ads_event_history(event_key TEXT PRIMARY KEY, observation TEXT NOT NULL, record_id TEXT UNIQUE)');
  const insert = db.prepare('INSERT INTO ads_event_history VALUES(?,?,?)');
  const seen = db.prepare('SELECT 1 FROM ads_event_history WHERE event_key=?');
  const changes = store.entity('TargetingChange', null, true);
  const targets = store.entity('GeoEntry', null, true);
  return function record(items, observations) {
    for (const entry of observations || []) {
      if (!entry.eventId || seen.get('observed:' + entry.eventId)) continue;
      insert.run('observed:' + entry.eventId, JSON.stringify(entry), null);
    }
    for (const e of items || []) {
      const legacy = [e.changeTime, e.campaignId, e.criterionId, e.change, e.action, e.user];
      const key = e.eventId || createHash('sha256').update(JSON.stringify(legacy)).digest('hex');
      if (seen.get(key)) continue;
      const match = {source:'change_event', changeTime:e.changeTime, campaignId:e.campaignId, criterionId:e.criterionId,
        action:e.action, change:e.change};
      const prior = changes.filter(match, 'id', 10).find(r => !db.prepare('SELECT 1 FROM ads_event_history WHERE record_id=?').get(r.id));
      if (prior) { insert.run(key, JSON.stringify(e), prior.id); continue; }
      const lookup = !e.location && e.criterionId ?
        targets.filter({campaignId:e.campaignId, criterionId:e.criterionId}, '-importId', 1)[0] : null;
      const created = changes.create({...match, date:e.date, campaignName:e.campaignName || lookup?.campaign || '',
        location:e.location || lookup?.raw || 'unresolved', level:lookup?.level || e.level || 'unknown',
        fips:e.fips || lookup?.fips || null, state:e.state || lookup?.state || null, county:e.county || lookup?.county || null,
        user:e.user || ''});
      insert.run(key, JSON.stringify(e), created.id);
    }
  };
}
