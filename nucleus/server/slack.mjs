import {createHmac,timingSafeEqual} from 'node:crypto';
import {HttpError} from './data.mjs';

export async function slackSearch(req,store,origin,config=process.env){
  const secret=config.FHB_NUCLEUS_SLACK_SIGNING_SECRET;
  const team=config.FHB_NUCLEUS_SLACK_TEAM_ID;
  const auth=config.FHB_NUCLEUS_SLACK_BOT_TOKEN;
  if(!secret||!team||!auth)throw new HttpError(503,'The Slack connection has not been bound.');
  const ttl=Number(req.headers['x-slack-request-timestamp']);
  if(!Number.isSafeInteger(ttl)||Math.abs(Date.now()/1000-ttl)>300)throw new HttpError(401,'Expired request.');
  const parts=[];let size=0;
  for await(const data of req){size+=data.length;if(size>32000)throw new HttpError(413,'Request too large.');parts.push(data);}
  const body=Buffer.concat(parts).toString('utf8');
  const expect='v0='+createHmac('sha256',secret).update('v0:'+ttl+':'+body).digest('hex');
  const provided=String(req.headers['x-slack-signature']||'');
  if(!/^v0=[0-9a-f]{64}$/.test(provided)||!timingSafeEqual(Buffer.from(expect),Buffer.from(provided)))throw new HttpError(401,'Invalid sender.');
  const form=new URLSearchParams(body);
  if(form.get('team_id')!==team||!/^U[A-Z0-9]+$/.test(form.get('user_id')||''))throw new HttpError(403,'Workspace or user not recognized.');
  const query=(form.get('text')||'').trim().toLowerCase().slice(0,160);
  if(!query)return {response_type:'ephemeral',text:'Use /nucleus followed by a procedure name or keyword.'};
  const response=await fetch('https://slack.com/api/users.info?user='+encodeURIComponent(form.get('user_id')),
    {headers:{Authorization:'Bearer '+auth},signal:AbortSignal.timeout(4500)});
  if(!response.ok)throw new HttpError(503,'Slack could not verify the requesting account.');
  const profile=await response.json();
  const email=profile?.user?.profile?.email;
  if(!profile.ok||profile.user?.deleted||!email)throw new HttpError(403,'A joined account is required.');
  const match=store.db.prepare("SELECT body FROM records WHERE entity='User' AND lower(json_extract(body,'$.email'))=lower(?)").all(email);
  const user=match.length===1?JSON.parse(match[0].body):null;
  if(!user||user.status_pending_deletion)throw new HttpError(403,'A joined account is required.');
  const documents=store.entity('Document',user).filter({status:'Live'},'title',5000);
  const snippets=store.entity('Snippet',user).list('order',20000);
  const matched=new Set(snippets.filter(s=>[s.label,s.body].some(v=>String(v||'').toLowerCase().includes(query))).map(s=>s.document_id));
  const hits=documents.filter(d=>matched.has(d.id)||[d.title,d.category,d.summary,d.body].some(v=>String(v||'').toLowerCase().includes(query))).slice(0,10);
  const escape=v=>String(v).replace(/[&<>|]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','|':' / '})[c]);
  return {response_type:'ephemeral',text:hits.length?hits.map(d=>'<'+origin+'/doc/'+encodeURIComponent(d.id)+'|'+escape(d.title)+'>').join('\n'):'No live procedures matched in your departments.'};
}
