import { randomBytes } from 'node:crypto';
import { DatabaseSync } from 'node:sqlite';

export class HttpError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

function field(name) {
  if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(name)) throw new HttpError(400, 'Unrecognized field.');
  return name === 'id' ? 'id' : "json_extract(body,'$." + name + "')";
}

function qvalue(value) {
  return typeof value === 'boolean' ? Number(value) : value;
}

function testValue(expected, actual, user) {
  if (expected === '{{user.id}}') return actual === user.id;
  if (expected && typeof expected === 'object') {
    if ('$in' in expected) {
      const member = expected.$in;
      const values = typeof member === 'string' && /^\{\{user\.data\.\w+\}\}$/.test(member)
        ? user[member.slice(12,-2)] : member;
      return Array.isArray(values) && values.includes(actual);
    }
    if ('$ne' in expected) return actual !== expected.$ne;
    return false;
  }
  return expected === actual;
}

function allows(rule, data, user) {
  if (!user) return false;
  if (rule === null) return true;
  if (!rule || typeof rule !== 'object') return false;
  return Object.entries(rule).every(([key, value]) => {
    if (key === '$or') return value.some(item => allows(item, data, user));
    if (key === '$and') return value.every(item => allows(item, data, user));
    if (key === 'user_condition') return Object.entries(value).every(([k,v]) => testValue(v, user[k], user));
    if (key.startsWith('data.')) return testValue(value, data[key.slice(5)], user);
    if (key === 'created_by_id') return testValue(value, data.created_by_id, user);
    return false;
  });
}

export function openStore(filename,archive=null) {
  const db = new DatabaseSync(filename);
  db.exec('PRAGMA busy_timeout=8000; PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON');
  if(archive){
    db.exec('CREATE TEMP TABLE original_order(entity TEXT,id TEXT,position INTEGER,PRIMARY KEY(entity,id))');
    const add=db.prepare('INSERT INTO original_order VALUES(?,?,?)');
    for(const [kind,rows] of [['ScriptSection',archive.script_sections],['Snippet',archive.snippets]])
      rows.forEach((row,i)=>add.run(kind,row.id,i));
  }
  const schemas = new Map(db.prepare('SELECT entity,body FROM schemas').all().map(r=>[r.entity,JSON.parse(r.body)]));
  const single = db.prepare('SELECT body FROM records WHERE entity=? AND id=?');
  const insert = db.prepare('INSERT INTO records(entity,id,body) VALUES(?,?,?)');
  const update = db.prepare('UPDATE records SET body=? WHERE entity=? AND id=?');
  const remove = db.prepare('DELETE FROM records WHERE entity=? AND id=?');
  const log = db.prepare('INSERT INTO changes(at,actor,entity,record_id,action) VALUES(?,?,?,?,?)');
  const raw = (kind,id) => { const r=single.get(kind,id); return r ? JSON.parse(r.body) : null; };
  function accessAfterWrite(kind, actor) {
    if (kind!=='User' && kind!=='RepOnboarding') return;
    const managers=new Set(db.prepare("SELECT DISTINCT json_extract(body,'$.manager_id') AS id FROM records WHERE entity='RepOnboarding'").all().map(r=>r.id));
    const now=new Date().toISOString();
    for(const {body} of db.prepare("SELECT body FROM records WHERE entity='User'").all()){
      const row=JSON.parse(body);
      const departments=[...new Set([...(row.departments||[]),'Shared'])];
      const manager=managers.has(row.id)||row.role==='admin';
      const categories=(row.manager_categories||[]).filter(c=>c!=='Hiring');
      if(manager)categories.push('Hiring');
      if(JSON.stringify(row.departments)===JSON.stringify(departments) &&
         JSON.stringify(row.manager_categories)===JSON.stringify(categories))continue;
      Object.assign(row,{departments,manager_categories:categories,updated_date:now});
      update.run(JSON.stringify(row),'User',row.id);
      log.run(now,actor,'User',row.id,'sync department and manager access');
    }
  }

  function entity(kind, user, privileged=false) {
    const schema = schemas.get(kind);
    if (!schema) throw new HttpError(404,'Unknown entity.');
    function permitted(action,row) {
      if (privileged) return true;
      if (kind === 'User') return user && (user.role === 'admin' || (action === 'read' && row.id === user.id));
      return Object.hasOwn(schema.rls ?? {}, action) && allows(schema.rls[action], row, user);
    }
    function required(action,row) {
      if (!row) throw new HttpError(404,'Record unavailable.');
      if (!permitted(action,row)) throw new HttpError(403,'This account cannot perform that action.');
    }
    function list(filter={}, sort='-created_date', limit=100, skip=0) {
      const where=['entity=?'], args=[kind];
      for (const [name,value] of Object.entries(filter || {})) {
        const f=field(name);
        if (value === null) where.push(f+' IS NULL');
        else if (typeof value === 'object') {
          if (!Array.isArray(value.$in) || Object.keys(value).length!==1 || value.$in.length>5000) throw new HttpError(400,'Unsupported filter.');
          where.push(f+' IN ('+value.$in.map(()=>'?').join(',')+')');args.push(...value.$in.map(qvalue));
        } else { where.push(f+' = ?'); args.push(qvalue(value)); }
      }
      const order=String(sort || '-created_date');
      const col=field(order.replace(/^[-+]/,''));
      const max=Math.min(250000,Math.max(0,Number(limit ?? 100)));
      const offset=Math.max(0,Number(skip || 0));
      if (!Number.isSafeInteger(max)||!Number.isSafeInteger(offset)) throw new HttpError(400,'Invalid page.');
      const allVisible=privileged||schema.rls?.read===null||(kind==='User'&&user?.role==='admin');
      const sourceOrder=archive&&((kind==='ScriptSection'&&col===field('section_order'))||(kind==='Snippet'&&col===field('order')))
        ?',coalesce((SELECT position FROM original_order o WHERE o.entity=records.entity AND o.id=records.id),2147483647)':'';
      const query='SELECT body FROM records WHERE '+where.join(' AND ')+' ORDER BY '+col+(order.startsWith('-')?' DESC':' ASC')+sourceOrder+',id ASC';
      if (allVisible) return db.prepare(query+' LIMIT ? OFFSET ?').all(...args,max,offset).map(r=>JSON.parse(r.body));
      const result=[];let visible=0;
      for(const record of db.prepare(query).iterate(...args)) {
        if(result.length===max)break;
        const data=JSON.parse(record.body);
        if (permitted('read',data) && visible++>=offset) result.push(data);
      }
      return result;
    }
    function clean(input) {
      if (!input || typeof input!=='object' || Array.isArray(input)) throw new HttpError(400,'Expected record fields.');
      return Object.fromEntries(Object.entries(input).filter(([name])=>!['id','created_date','updated_date','created_by','created_by_id','__proto__','constructor','prototype'].includes(name)));
    }
    function validate(row,previous=null) {
      for(const key of schema.required||[]){
        if(row[key]==null && (!previous || previous[key]!=null))throw new HttpError(422,'Missing '+key+'.');
      }
      for(const [key,spec] of Object.entries(schema.properties||{})) {
        const v=row[key];if(v==null)continue;
        if(spec.type==='string' && typeof v!=='string')throw new HttpError(422,'Expected text for '+key+'.');
        if(spec.enum&&!spec.enum.includes(v))throw new HttpError(422,'Invalid '+key+'.');
        if(spec.type === 'array' && !Array.isArray(v))throw new HttpError(422,'Expected a list for '+key+'.');
        if(['integer','number'].includes(spec.type) && (typeof v!=='number'||!Number.isFinite(v)||(spec.type==='integer'&&!Number.isInteger(v))))throw new HttpError(422,'Expected a number for '+key+'.');
        if(spec.type==='boolean' && typeof v!=='boolean')throw new HttpError(422,'Expected true or false for '+key+'.');
      }
    }
    function preserveAdministrator(before, after) {
      if (kind !== 'User' || before.role !== 'admin' || before.status_pending_deletion
          || (after?.role === 'admin' && !after.status_pending_deletion)) return;
      const other = db.prepare("SELECT 1 FROM records WHERE entity='User' AND id<>? AND json_extract(body,'$.role')='admin' AND coalesce(json_extract(body,'$.status_pending_deletion'),0)=0 LIMIT 1").get(before.id);
      if (!other) throw new HttpError(409,'Another active administrator must take ownership first.');
    }
    const actor=user?.id||'system';
    return {
      list:(sort,limit,skip)=>list({},sort,limit,skip), filter:list,
      get:(id)=>{const row=raw(kind,id);required('read',row);return row;},
      create:(input)=>{
        const now=new Date().toISOString();
        const defaults=Object.fromEntries(Object.entries(schema.properties||{}).filter(([,s])=>s.default!==undefined).map(([k,s])=>[k,s.default]));
        const row={...defaults,...clean(input),id:randomBytes(12).toString('hex'),created_by_id:actor,created_date:now,updated_date:now};
        required('create',row);validate(row);insert.run(kind,row.id,JSON.stringify(row));log.run(now,actor,kind,row.id,'create');accessAfterWrite(kind,actor);return kind==='User'?raw(kind,row.id):row;
      },
      update:(id,input)=>{
        const before=raw(kind,id);required('update',before);
        const row={...before,...clean(input),updated_date:new Date().toISOString()};
        required('update',row);validate(row,before);preserveAdministrator(before,row);update.run(JSON.stringify(row),kind,id);log.run(row.updated_date,actor,kind,id,'update');accessAfterWrite(kind,actor);return kind==='User'?raw(kind,id):row;
      },
      delete:(id)=>{const row=raw(kind,id);required('delete',row);preserveAdministrator(row,null);remove.run(kind,id);log.run(new Date().toISOString(),actor,kind,id,'delete');accessAfterWrite(kind,actor);return {id};},
      bulkCreate:(rows)=>{if(!Array.isArray(rows))throw new HttpError(400,'Expected a list.');return rows.map(row=>entity(kind,user,privileged).create(row));},
      bulkUpdate:(rows)=>{
        if (!Array.isArray(rows)) throw new HttpError(400,'Expected a list.');
        return rows.map(({id,...fields})=>entity(kind,user,privileged).update(id,fields));
      },
      deleteMany:(filter)=>{
        const target=entity(kind,user,privileged);let deleted=0;
        for(;;){
          const rows=list(filter,'id',1000,0);
          for(const row of rows)target.delete(row.id);
          deleted+=rows.length;
          if(rows.length<1000)return {deleted};
        }
      },
    };
  }
  return {db,schemas,raw,entity};
}
