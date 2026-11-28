import {randomUUID} from 'node:crypto';
import {setTimeout as sleep} from 'node:timers/promises';
import {HttpError} from './data.mjs';
import {FOLDER,ROOT_NAME,FULL,businessDigest,sha} from './drive-plan.mjs';

const files='https://www.googleapis.com/drive/v3/files';
const media='https://www.googleapis.com/upload/drive/v3/files';
const fields='id,name,mimeType,parents,trashed,sha256Checksum,version,capabilities(canAddChildren,canEdit)';
function id(value){
  if(!/^[a-zA-Z0-9_-]+$/.test(value))throw new HttpError(400,'Unexpected Drive file ID.');
  return value;
}
const url=(base,query)=>base+'?'+new URLSearchParams(query);
export function driveClient(env,request=fetch,wait=sleep){
  let token=null,expires=0;
  const renewable=Boolean(env.FHB_NUCLEUS_DRIVE_CLIENT_ID&&env.FHB_NUCLEUS_DRIVE_CLIENT_SECRET&&env.FHB_NUCLEUS_DRIVE_REFRESH_TOKEN);
  async function access(){
    if(!renewable){
      if(!env.FHB_NUCLEUS_DRIVE_ACCESS_TOKEN)throw new HttpError(503,'A Google Drive connection is required.');
      return env.FHB_NUCLEUS_DRIVE_ACCESS_TOKEN;
    }
    if(token&&Date.now()<expires)return token;
    const resp=await request('https://oauth2.googleapis.com/token',{method:'POST',redirect:'error',signal:AbortSignal.timeout(20000),
      body:new URLSearchParams({grant_type:'refresh_token',client_id:env.FHB_NUCLEUS_DRIVE_CLIENT_ID,
        client_secret:env.FHB_NUCLEUS_DRIVE_CLIENT_SECRET,refresh_token:env.FHB_NUCLEUS_DRIVE_REFRESH_TOKEN})});
    if(!resp.ok)throw new HttpError(503,'Google Drive authorization needs attention.');
    const body=await resp.json();
    if(!body.access_token||!(body.expires_in>0))throw new HttpError(503,'Google Drive returned an incomplete authorization.');
    token=body.access_token;expires=Date.now()+1000*Math.max(1,body.expires_in-90);return token;
  }
  async function send(target,options={},allow=[]){
    for(let attempt=0;attempt<4;attempt++){
      let r;
      const auth=await access();
      try{r=await request(target,{...options,redirect:'error',signal:AbortSignal.timeout(35000),
        headers:{...options.headers,Authorization:'Bearer '+auth}});}
      catch{if(attempt===3)throw new HttpError(503,'Drive did not confirm the request. Retry the same operation.');}
      if(r?.ok||allow.includes(r?.status))return r;
      if(r?.status===401&&renewable&&attempt===0){token=null;continue;}
      const detail=r?.status===403?await r.clone().json().catch(()=>({})):null;
      const rateLimited=detail?.error?.errors?.some(e=>['rateLimitExceeded','userRateLimitExceeded'].includes(e.reason));
      if(r&&!rateLimited&&![408,429,500,502,503,504].includes(r.status)){
        if(r.status===412)throw new HttpError(409,'The Drive item changed during publication. Refresh the comparison.');
        throw new HttpError(r.status===403?403:409,'Drive rejected the requested operation (HTTP '+r.status+').');
      }
      if(attempt===3)throw new HttpError(503,'Drive is temporarily unavailable. Retry with the saved file identities.');
      const retry=Number(r?.headers.get('retry-after'));
      await wait(Math.min(10000,Math.max(250*2**attempt,Number.isFinite(retry)?retry*1000:0)));
    }
  }
  async function get(key,optional=false){
    const r=await send(url(files+'/'+id(key),{fields,supportsAllDrives:'true'}),{},optional?[404]:[]);
    if(r.status===404)return null;
    const item=await r.json();
    if(item.id!==key)throw new HttpError(409,'Drive returned an unexpected record.');
    return {...item,etag:r.headers.get('etag')};
  }
  async function children(parent){
    const all=[],seen=new Set(),pages=new Set();
    const args={q:"'"+id(parent)+"' in parents and trashed=false",pageSize:'1000',
      fields:'nextPageToken,incompleteSearch,files('+fields+')',supportsAllDrives:'true',includeItemsFromAllDrives:'true'};
    for(;;){
      const page=await(await send(url(files,args))).json();
      if(page.incompleteSearch||!Array.isArray(page.files))throw new HttpError(409,'The Drive folder listing is incomplete.');
      for(const item of page.files){
        if(!item.id||seen.has(item.id)||!item.parents?.includes(parent))throw new HttpError(409,'Drive folder membership changed during the listing.');
        seen.add(item.id);all.push(item);
      }
      if(!page.nextPageToken)return all;
      if(pages.has(page.nextPageToken))throw new HttpError(409,'Drive returned a repeated page.');
      pages.add(page.nextPageToken);args.pageToken=page.nextPageToken;
    }
  }
  async function listing(book){
    const root=await get(book.root);
    if(root.trashed||root.name!==ROOT_NAME||root.mimeType!==FOLDER||root.capabilities?.canAddChildren!==true)
      throw new HttpError(409,'The registered Drive root is unavailable or cannot receive files.');
    const top=await children(root.id);
    const ids=new Set(Object.values(book.folders));
    const rows=[...top];
    for(const folder of top.filter(f=>ids.has(f.id)&&f.mimeType===FOLDER))rows.push(...await children(folder.id));
    const backup=book.files?.[FULL];
    const full=backup&&rows.find(r=>r.id===backup.id);
    if(full&&full.sha256Checksum&&full.sha256Checksum!==backup.hash){
      const response=await send(url(files+'/'+id(full.id),{alt:'media',supportsAllDrives:'true'}));
      const chunks=[];let size=0;
      for await(const part of response.body){
        size+=part.length;
        if(size>128*1024*1024)throw new HttpError(409,'The full export needs a larger comparison window.');
        chunks.push(part);
      }
      const bytes=Buffer.concat(chunks);
      if(sha(bytes)!==full.sha256Checksum)throw new HttpError(409,'The full Drive export changed during comparison.');
      try{full.meaning=businessDigest(JSON.parse(bytes));}
      catch{throw new HttpError(409,'The full Drive export contains an unrecognized collection or format.');}
    }
    return rows;
  }
  async function reserve(){
    const r=await(await send(url(files+'/generateIds',{count:'1',space:'drive',type:'files'}))).json();
    if(r.ids?.length!==1)throw new HttpError(503,'Drive could not reserve a new file identity.');
    return id(r.ids[0]);
  }
  async function folder(key,name,parent){
    await send(url(files,{fields,supportsAllDrives:'true'}),{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({id:id(key),parents:[id(parent)],name,mimeType:FOLDER})},[409]);
    const item=await get(key);
    if(item.trashed||item.name!==name||item.mimeType!==FOLDER||!item.parents?.includes(parent)||!item.capabilities?.canAddChildren)
      throw new HttpError(409,'The reserved Drive category differs from its receipt.');
    return item;
  }
  async function write({key,source,parent,prior,metadataOnly=false}){
    const target=prior?'/'+id(key):'';
    const args={fields,supportsAllDrives:'true'};
    let metadata={name:source.name};
    const headers={};
    if(prior){
      if(!prior.etag||!prior.capabilities?.canEdit)throw new HttpError(409,'Drive cannot verify and conditionally update this file.');
      headers['If-Match']=prior.etag;
      if(prior.parents?.length!==1)throw new HttpError(409,'The registered Drive file has ambiguous parents.');
      if(!prior.parents.includes(parent)){args.addParents=id(parent);args.removeParents=id(prior.parents[0]);}
    }else metadata={...metadata,id:id(key),parents:[id(parent)],mimeType:source.mime};
    let endpoint,body;
    if(metadataOnly&&prior){
      endpoint=files+target;headers['Content-Type']='application/json';body=JSON.stringify(metadata);
    }else{
      endpoint=media+target;args.uploadType='multipart';
      const boundary='fhb-'+randomUUID();
      headers['Content-Type']='multipart/related; boundary='+boundary;
      body=['--'+boundary,'Content-Type: application/json; charset=UTF-8','',JSON.stringify(metadata),
        '--'+boundary,'Content-Type: '+source.mime+'; charset=UTF-8','',source.text,'--'+boundary+'--',''].join('\r\n');
    }
    await send(url(endpoint,args),{method:prior?'PATCH':'POST',headers,body},prior?[]:[409]);
    return get(key);
  }
  return {configured:renewable||Boolean(env.FHB_NUCLEUS_DRIVE_ACCESS_TOKEN),renewable,get,children,listing,reserve,folder,write};
}
