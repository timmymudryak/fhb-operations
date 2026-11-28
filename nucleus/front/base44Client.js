// Compatibility with the production screens. All operational requests use this installation.
export async function api(path, data, method='POST') {
  const res=await fetch(path,{method,credentials:'same-origin',headers:{'Content-Type':'application/json'},...(method==='GET'?{}:{body:JSON.stringify(data??{})})});
  const json=await res.json();
  if(!res.ok) {const e=new Error(json.error||'The request could not be completed.');e.status=res.status;e.response={status:res.status,data:json};throw e;}
  return json;
}
function entity(name) {
  const call=(method,...args)=>api('/local/entity/'+encodeURIComponent(name),{method,args});
  return {get:id=>call('get',id), list:(...args)=>call('list',...args), filter:(...args)=>call('filter',...args),
    create:data=>call('create',data), update:(id,data)=>call('update',id,data), delete:id=>call('delete',id),
    deleteMany:filter=>call('deleteMany',filter), bulkCreate:rows=>call('bulkCreate',rows),
    subscribe:callback=>{let last;let active=true;async function poll(){try{const s=await api('/local/version',{},'GET');if(active && last!==undefined && s.version!==last)callback({type:'change'});last=s.version;}catch{}}
      poll();const timer=setInterval(poll,20000);return ()=>{active=false;clearInterval(timer);};}};
}
export const base44 = {
  entities:new Proxy({},{get:(_,name)=>entity(name)}),
  functions:{invoke:async(name,data)=>({data:await api('/local/functions/'+encodeURIComponent(name),data)})},
  auth:{me:()=>api('/local/me',{},'GET'),isAuthenticated:async()=>{try{await api('/local/me',{},'GET');return true;}catch{return false;}},
    logout:async()=>{await api('/local/logout',{});window.location.assign('/login');},
    redirectToLogin:()=>window.location.assign('/login'),updateMe:data=>api('/local/profile',data)},
  users:{inviteUser:(email,role)=>api('/local/invitations',{email,role})},
  integrations:{Core:{UploadPrivateFile:async({file})=>{const r=await fetch('/local/upload',{method:'POST',headers:{'X-Upload-Name':encodeURIComponent(file.name),'Content-Type':file.type||'application/octet-stream'},body:file});const v=await r.json();if(!r.ok)throw new Error(v.error);return v;}}},
};
