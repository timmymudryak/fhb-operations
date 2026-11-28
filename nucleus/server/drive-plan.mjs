import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {HttpError} from './data.mjs';

export const FOLDER='application/vnd.google-apps.folder';
export const FULL=':full-export:';
export const FULL_NAME='all-encompassing-truth-full-export.json';
export const ROOT_NAME='All-Encompassing Truth Backup';
export const sha=value=>createHash('sha256').update(value).digest('hex');
const read=file=>JSON.parse(readFileSync(file,'utf8'));
const collections=['documents','snippets','script_sections','changelog','onboarding_progress','copy_events'];

function stable(value){
  if(Array.isArray(value))return value.map(stable);
  if(!value||typeof value!=='object')return value;
  return Object.fromEntries(Object.keys(value).sort().map(k=>[k,stable(value[k])]));
}

export function businessDigest(payload){
  const rows={};
  for(const field of collections){
    const list=payload[field];
    if(!Array.isArray(list)||list.some(x=>!x?.id)||new Set(list.map(x=>x.id)).size!==list.length)
      throw new HttpError(409,'The full export contains an incomplete or duplicated collection.');
    rows[field]=[...list].sort((a,b)=>a.id.localeCompare(b.id));
  }
  if(!rows.documents.length)throw new HttpError(409,'The source export contains no procedures.');
  return sha(JSON.stringify(stable(rows)));
}

export function baseline(system){
  const dir=join(system,'source-archive');
  const proof=read(join(dir,'drive-publisher-baseline.json'));
  const source=read(join(dir,'procedure-source-index.json')).records;
  const retained=read(join(dir,'drive-markdown/current.json')).files;
  const lookup=new Map(retained.map(r=>[r.id,r]));
  const folders=Object.fromEntries(proof.folders.map(r=>[r.name,r.id]));
  if(folders._removed===undefined||proof.folder_name!==ROOT_NAME||Object.keys(folders).length!==proof.folders.length)
    throw new HttpError(409,'The retained procedure folder inventory needs review.');
  const files={};
  for(const doc of source){
    const copy=doc.copies.find(c=>c.format==='markdown');
    const raw=copy&&lookup.get(copy.file_id);
    if(!raw||raw.sha256!==copy.sha256||!folders[raw.category]||folders[raw.category]!==raw.parent)
      throw new HttpError(409,'The retained procedure identity is inconsistent.');
    files[doc.record]={id:raw.id,category:raw.category,name:raw.title,hash:raw.sha256,meaning:raw.sha256};
  }
  if(Object.keys(files).length!==retained.length||!retained.length)throw new HttpError(409,'The procedure inventory is incomplete.');
  const raw=readFileSync(join(dir,proof.export.path));
  if(proof.export.name!==FULL_NAME||raw.length!==proof.export.bytes||sha(raw)!==proof.export.sha256)
    throw new HttpError(409,'The retained full Drive export differs from its receipt.');
  files[FULL]={id:proof.export.id,category:'',name:FULL_NAME,hash:sha(raw),meaning:businessDigest(JSON.parse(raw))};
  return {root:proof.root,folders,files};
}

export function desiredFiles(payload,{docToMarkdown,slugify}){
  const meaning=businessDigest(payload);
  function group(rows,field){
    const result=new Map();
    for(const r of rows){
      if(!result.has(r.document_id))result.set(r.document_id,[]);
      result.get(r.document_id).push(r);
    }
    for(const items of result.values())items.sort((a,b)=>(a[field]||0)-(b[field]||0));
    return result;
  }
  const snippets=group(payload.snippets,'order'),sections=group(payload.script_sections,'section_order');
  const files=new Map(),paths=new Set();
  for(const d of payload.documents){
    const category=d.category||'Uncategorized',name=(d.slug||slugify(d.title))+'.md';
    const path=JSON.stringify([category,name]);
    if(paths.has(path)||category==='_removed'||d.id===FULL||!category.trim()||name==='.md')
      throw new HttpError(409,'Two procedures share an output path or a procedure uses a reserved name.');
    paths.add(path);
    const text=docToMarkdown(d,snippets.get(d.id)||[],sections.get(d.id)||[]);
    const hash=sha(text);
    files.set(d.id,{category,name,hash,meaning:hash,text,mime:'text/markdown'});
  }
  const text=JSON.stringify(payload,null,2);
  files.set(FULL,{category:'',name:FULL_NAME,hash:sha(text),meaning,text,mime:'application/json'});
  return files;
}

export function retainedListing(book){
  return [
    ...Object.entries(book.folders).map(([name,id])=>({id,name,parents:[book.root],mimeType:FOLDER})),
    ...Object.entries(book.files).map(([key,r])=>({id:r.id,name:r.name,parents:[r.category?book.folders[r.category]:book.root],
      mimeType:key===FULL?'application/json':'text/markdown',sha256Checksum:r.hash,meaning:r.meaning})),
  ];
}

export function plan(book,wanted,listing){
  const live=new Map(listing.map(r=>[r.id,r]));
  if(live.size!==listing.length)throw new HttpError(409,'Drive returned the same file more than once.');
  const slots=new Map();
  for(const row of listing){
    for(const parent of row.parents||[]){
      const slot=JSON.stringify([parent,row.name]);
      slots.set(slot,[...(slots.get(slot)||[]),row.id]);
    }
  }
  const entries=[];
  const all=new Set([...wanted.keys(),...Object.keys(book.files)]);
  for(const key of all){
    const old=book.files[key],source=wanted.get(key);
    const category=source?.category??'_removed',name=source?.name??old.name;
    const parent=category?book.folders[category]:book.root;
    const folder=category&&parent?live.get(parent):null;
    const r=old&&live.get(old.id);
    const row={key,id:old?.id||null,category,name};
    const add=(action,reason)=>entries.push({...row,action,reason});
    if(category&&!parent&&(slots.get(JSON.stringify([book.root,category]))||[]).some(id=>id!==book.reservations?.['folder:'+category])){
      add('review','An unregistered item already uses this category name in Drive.');continue;
    }
    if(category&&parent&&(!folder||folder.mimeType!==FOLDER||folder.name!==category||!folder.parents?.includes(book.root))){
      add('review','The registered category folder changed in Drive.');continue;
    }
    const occupied=parent?slots.get(JSON.stringify([parent,name]))||[]:[];
    if(occupied.some(id=>id!==(old?.id||book.reservations?.['file:'+key]))){
      add('review','The destination name is already in use by another file.');continue;
    }
    if(!old){add('create','A new procedure needs a Drive copy.');continue;}
    if(!r||!r.sha256Checksum||r.mimeType===FOLDER){
      add('review','The registered file is missing or has no verifiable content checksum.');continue;
    }
    const at=(cat,n)=>r.name===n&&r.parents?.length===1&&r.parents[0]===(cat?book.folders[cat]:book.root);
    const located=at(category,name);
    const desired=source&&(r.sha256Checksum===source.hash||key===FULL&&r.meaning===source.meaning);
    if(!at(old.category,old.name)&&!located){
      add('review','The registered file was moved or renamed independently.');continue;
    }
    if(r.sha256Checksum!==old.hash&&!desired&&!(key===FULL&&r.meaning===old.meaning)){
      add('review','Drive contains an independent content change.');continue;
    }
    if(!source){
      add(located?'unchanged':'retire',located?'Already retained in the removed folder.':'Retain the removed procedure with its original Drive ID.');continue;
    }
    const priorContentStillCurrent=source.meaning===old.meaning&&r.sha256Checksum===old.hash;
    if(!located||(!desired&&!priorContentStillCurrent))add('update','The local content, title or category changed.');
    else if(r.sha256Checksum!==old.hash||old.category!==category||old.name!==name)add('adopt','Drive already contains the requested version.');
    else add('unchanged','The source and retained Drive file agree.');
  }
  return entries;
}
