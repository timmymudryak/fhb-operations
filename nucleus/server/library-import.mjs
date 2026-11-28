import {HttpError} from './data.mjs';
import {sameOriginal} from './source-export.mjs';

function same(row,fields){
  return Object.entries(fields).every(([k,v])=>JSON.stringify(row[k]??null)===JSON.stringify(v??null));
}
function grouped(input,name,docs){
  if(input[name]===undefined)return null;
  if(!Array.isArray(input[name]))throw new HttpError(400,'Expected a list of '+name+'.');
  const result=new Map();
  for(const r of input[name]){
    if(!docs.has(r.document_id))throw new HttpError(400,'An imported child does not refer to a supplied procedure.');
    if(!result.has(r.document_id))result.set(r.document_id,[]);
    result.get(r.document_id).push(r);
  }
  return result;
}
function childValues(kind,item,doc){
  const body=typeof item.body==='string'?item.body:'';
  const shared={document_id:doc.id,department:doc.department,body};
  if(kind==='Snippet')return {...shared,label:item.label,order:Number(item.order)||0};
  const details=Object.fromEntries(['platform','video_url','purpose'].filter(k=>Object.hasOwn(item,k)).map(k=>[k,item[k]]));
  return {...shared,...details,section_label:item.section_label||'',section_order:Number(item.section_order)||0};
}
function syncChildren(store,user,kind,items,doc){
  if(!Array.isArray(items))throw new HttpError(400,'Expected a list of procedure children.');
  const entity=store.entity(kind,user,true);
  const current=store.db.prepare('SELECT body FROM records WHERE entity=? AND json_extract(body,\'$.document_id\')=? ORDER BY id').all(kind,doc.id).map(r=>JSON.parse(r.body));
  const kept=new Set(),explicit=new Set();
  const identity=kind==='Snippet'?['label','order']:['section_label','section_order'];
  let changed=0;
  for(const item of items){
    if(!item||typeof item!=='object'||(item.id&&explicit.has(item.id)))throw new HttpError(400,'Invalid or repeated child record.');
    if(item.id)explicit.add(item.id);
    let match=item.id&&store.raw(kind,item.id);
    if(match&&match.document_id!==doc.id)throw new HttpError(409,'The imported child is registered under a different procedure.');
    const payload=childValues(kind,item,doc);
    if(!match){
      const candidates=current.filter(c=>!kept.has(c.id)&&identity.every(k=>c[k]===payload[k])&&(!Object.hasOwn(payload,'platform')||c.platform===payload.platform));
      if(candidates.length>1)throw new HttpError(409,'Choose stable source IDs for equally named and ordered procedure children.');
      match=candidates[0];
    }
    if(match&&kept.has(match.id))throw new HttpError(409,'Two imported children resolve to the same record.');
    if(!match){match=entity.create(payload);changed++;}
    else if(!sameOriginal(item,match)&&!same(match,payload)){entity.update(match.id,payload);changed++;}
    kept.add(match.id);
  }
  for(const r of current)if(!kept.has(r.id)){entity.delete(r.id);changed++;}
  return changed;
}
export function importLibrary(store,user,input,departments){
  const docs=input.documents;
  if(!Array.isArray(docs)||!docs.length)throw new HttpError(400,'No documents in payload.');
  const ids=new Set(docs.map(r=>r.id).filter(Boolean));
  const groups={snippets:grouped(input,'snippets',ids),sections:grouped(input,'script_sections',ids)};
  const slugs=new Set(),sourceIDs=new Set(),targets=new Set();
  const documents=store.entity('Document',user,true);
  const report={created:0,updated:0,unchanged:0,snippets_written:0,sections_written:0,errors:[]};
  for(const d of docs){
    const byId=d?.id&&store.raw('Document',d.id);
    if(!d||(!byId&&(!d.slug||typeof d.slug!=='string'))||(d.slug&&slugs.has(d.slug))||d.id&&sourceIDs.has(d.id))
      throw new HttpError(400,'Each imported procedure needs a distinct source identity and slug.');
    if(d.slug)slugs.add(d.slug);if(d.id)sourceIDs.add(d.id);
    let department=Object.hasOwn(departments,d.category)?departments[d.category]:null;
    if(!department){
      const values=store.db.prepare("SELECT DISTINCT json_extract(body,'$.department') AS department FROM records WHERE entity='Document' AND json_extract(body,'$.category')=?").all(d.category);
      if(values.length!==1||!values[0].department)throw new HttpError(400,'An imported procedure has an unknown or ambiguous department.');
      department=values[0].department;
    }
    const slugMatch=d.slug?documents.filter({slug:d.slug},'id',2):[];
    if(slugMatch.length>1||byId&&slugMatch[0]&&byId.id!==slugMatch[0].id)throw new HttpError(409,'The procedure ID and slug identify different existing records.');
    const previous=byId||slugMatch[0];
    if(previous&&targets.has(previous.id))throw new HttpError(409,'Two incoming procedures identify one destination.');
    const fields={title:d.title,slug:d.slug,category:d.category,doc_type:d.doc_type,department,
      body:typeof d.body==='string'?d.body:'',summary:typeof d.summary==='string'?d.summary:'',video_url:d.video_url||null,
      tags:Array.isArray(d.tags)?d.tags:[],state_scope:Array.isArray(d.state_scope)?d.state_scope:[],status:d.status||'Draft',
      sort_order:Number(d.sort_order)||0,onboarding_order:Number.isFinite(d.onboarding_order)?d.onboarding_order:999,version:Number(d.version)||1,last_reviewed:d.last_reviewed||null};
    const changed=!previous||(!sameOriginal(d,previous)&&!same(previous,fields));
    const doc=previous?(changed?documents.update(previous.id,fields):previous):documents.create(fields);
    targets.add(doc.id);
    let children=0;
    for(const [key,kind,output] of [['snippets','Snippet','snippets_written'],['sections','ScriptSection','sections_written']]){
      const flat=groups[key]?.get(d.id)||[];
      if(d[key]!==undefined&&groups[key]&&JSON.stringify(d[key])!==JSON.stringify(flat))
        throw new HttpError(400,'The flat and nested procedure children disagree.');
      if(d[key]===undefined&&!groups[key])continue;
      const list=d[key]??flat;
      children+=syncChildren(store,user,kind,list,doc);
      report[output]+=list.length;
    }
    if(!previous||changed||children){
      report[previous?'updated':'created']++;
      store.entity('ChangeLog',user,true).create({action:'imported',document_id:doc.id,document_title:doc.title,
        user_name:user.full_name||user.email||'',details:previous?'Updated via import':'Created via import'});
    }else report.unchanged++;
  }
  return report;
}
