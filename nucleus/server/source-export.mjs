import {existsSync,readFileSync} from 'node:fs';
import {join} from 'node:path';
import {HttpError} from './data.mjs';
import {sha} from './drive-plan.mjs';

const tables={documents:'updated_date',snippets:'order',script_sections:'section_order',changelog:'created_date',
  onboarding_progress:'created_date',copy_events:'created_date'};
const normalized=value=>{
  if(Array.isArray(value))return value.map(normalized);
  if(value&&typeof value==='object')return Object.fromEntries(Object.keys(value).sort().map(k=>[k,normalized(value[k])]));
  return value;
};
export function sameOriginal(old,row){
  for(const key of new Set([...Object.keys(old),...Object.keys(row)])){
    const a=row[key],b=old[key];
    // The source CSV uses the same empty cell for an absent field, null and an empty string.
    if((a==null||a==='')&&(b==null||b===''))continue;
    if(JSON.stringify(normalized(a))!==JSON.stringify(normalized(b)))return false;
  }
  return true;
}
export function preserveOriginalExport(payload,archive){
  const result={...payload};
  for(const [table,order] of Object.entries(tables)){
    const prior=new Map(archive[table].map((row,i)=>[row.id,{row,index:i}]));
    const items=payload[table].map((row,i)=>{
      const original=prior.get(row.id);
      return {row:original&&sameOriginal(original.row,row)?original.row:row,index:original?.index??archive[table].length+i};
    });
    // Retain the current native sort and restore only ties whose initial order was lost in the CSV.
    const sorted=[];
    for(let i=0;i<items.length;){
      let j=i+1;
      while(j<items.length&&items[i].row[order]===items[j].row[order])j++;
      sorted.push(...items.slice(i,j).sort((a,b)=>a.index-b.index).map(x=>x.row));
      i=j;
    }
    result[table]=sorted;
  }
  return result;
}
export function originalLibrary(system){
  const src=join(system,'source-archive','drive-nightly-20261128.json');
  if(!existsSync(src))return null;
  const data=readFileSync(src);
  const receipt=join(system,'source-archive','drive-publisher-baseline.json');
  if(existsSync(receipt)&&sha(data)!==JSON.parse(readFileSync(receipt)).export.sha256)
    throw new HttpError(409,'The archived procedure order differs from the original receipt.');
  return JSON.parse(data);
}
