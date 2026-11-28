import {createHash} from 'node:crypto';
import {readFileSync,writeFileSync,renameSync,mkdtempSync,rmSync} from 'node:fs';
import {join,resolve,dirname} from 'node:path';
import {pathToFileURL} from 'node:url';

const system=resolve(process.argv[2]);
const capture=resolve(process.argv[3]);
const dest=resolve(process.argv[4]);
const root=join(system,'source-archive','drive-markdown');
const manifest=JSON.parse(readFileSync(join(root,'current.json'),'utf8'));
const payload=JSON.parse(readFileSync(capture,'utf8'));
const {docToMarkdown,slugify}=await import(pathToFileURL(join(system,'handlers/syncToDrive.mjs')));
const sha=text=>createHash('sha256').update(text).digest('hex');

function children(rows,sort) {
  const groups=new Map();
  for(const item of rows) {
    if(!groups.has(item.document_id))groups.set(item.document_id,[]);
    groups.get(item.document_id).push(item);
  }
  for(const group of groups.values())group.sort((a,b)=>(a[sort]||0)-(b[sort]||0));
  return groups;
}
const snippets=children(payload.snippets,'order');
const sections=children(payload.script_sections||[],'section_order');
const candidates=new Map();
for(const file of manifest.files) {
  const name=file.category+'/'+file.title;
  if(candidates.has(name))throw Error('Two retained Drive files have the same category and name.');
  candidates.set(name,file);
}
const results=[],expected=new Set();
for(const doc of payload.documents) {
  const name=(doc.category||'Uncategorized')+'/'+(doc.slug||slugify(doc.title))+'.md';
  if(expected.has(name))throw Error('Two source procedures map to the same Drive file.');
  expected.add(name);
  const file=candidates.get(name);
  if(!file){results.push({record:doc.id,name,status:'missing'});continue;}
  const raw=readFileSync(join(root,file.path));
  const want=docToMarkdown(doc,snippets.get(doc.id)||[],sections.get(doc.id)||[]);
  if(sha(raw)!==file.sha256)throw Error('A retained Drive procedure differs from its capture receipt.');
  const exact=raw.equals(Buffer.from(want,'utf8'));
  const sameText=raw.toString('utf8').replaceAll('\r\n','\n').trimEnd()===want.replaceAll('\r\n','\n').trimEnd();
  results.push({record:doc.id,name,drive_id:file.id,source_modified_at:file.modified,
    status:exact?'exact':sameText?'line endings or trailing space':'content differs',
    expected_sha256:sha(want),drive_sha256:file.sha256});
}
const extras=[...candidates.keys()].filter(k=>!expected.has(k));
const counts={};
for(const row of results)counts[row.status]=(counts[row.status]||0)+1;
const result={checked:new Date().toISOString(),driveSnapshot:payload.exported_at,sourceHash:sha(readFileSync(capture)),
  files:manifest.files.length,procedures:payload.documents.length,counts,extras,results};
const temp=mkdtempSync(join(dirname(dest),'.drive-check-'));
try{writeFileSync(join(temp,'receipt'),JSON.stringify(result,null,2)+'\n',{mode:0o600});renameSync(join(temp,'receipt'),dest);}
finally{rmSync(temp,{recursive:true,force:true});}
console.log(JSON.stringify({files:result.files,procedures:result.procedures,counts,extras:extras.length}));
