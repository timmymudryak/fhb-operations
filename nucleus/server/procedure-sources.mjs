import {createHash} from 'node:crypto';
import {existsSync,lstatSync,readFileSync} from 'node:fs';
import {join} from 'node:path';
import {HttpError} from './data.mjs';

const formats={
  word:{folder:'formatted-procedures',ext:'.docx',mime:'application/vnd.openxmlformats-officedocument.wordprocessingml.document'},
  markdown:{folder:'drive-markdown',ext:'.md',mime:'text/markdown; charset=utf-8'},
};

export function procedureSources(system,user,record,format) {
  if (user.role!=='admin') throw new HttpError(403,'Administrator access is required for the original procedure archive.');
  const file=join(system,'source-archive','procedure-source-index.json');
  if(!existsSync(file))throw new HttpError(409,'Restore the source procedures to open their original copies.');
  const index=JSON.parse(readFileSync(file,'utf8'));
  if (!format) {
    const rows=record?index.records.filter(r=>r.record===record):index.records;
    return rows.map(({record,title,category,status,copies})=>({record,title,category,status,formats:copies.map(c=>c.format)}));
  }
  const row=index.records.find(r=>r.record===record);
  const copy=row?.copies.find(c=>c.format===format);
  if(!copy || !Object.hasOwn(formats,format))throw new HttpError(404,'This source copy is unavailable.');
  if(!/^[\w-]+$/.test(copy.file_id)||!/^([a-f0-9]{64})$/.test(copy.sha256))throw new HttpError(409,'The source index needs verification.');
  const info=formats[format];
  const item=join(system,'source-archive',info.folder,'files',copy.file_id,copy.sha256+info.ext);
  const stat=lstatSync(item,{throwIfNoEntry:false});
  if(!stat?.isFile()||stat.size!==copy.bytes)throw new HttpError(409,'Restore the verified source copy.');
  const bytes=readFileSync(item);
  if(createHash('sha256').update(bytes).digest('hex')!==copy.sha256)throw new HttpError(409,'The source copy differs from the archive.');
  const name=row.title.replace(/[\\/\u0000-\u001f]/g,' ').slice(0,150)+info.ext;
  return {name,type:info.mime,bytes};
}
