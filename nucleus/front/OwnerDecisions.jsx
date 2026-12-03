import React,{useState} from 'react';
import {useSearchParams} from 'react-router-dom';
import DecisionHistory from './DecisionHistory';

const choices=[['owners','Owner decisions'],['tim','Tim'],['cris','Cris'],['optional','Optional for Tim'],['review','Needs review'],['team','Team and waiting']];
const assigned={tim:'Tim decision',cris:'Cris intervention'};
const ownerAction=a=>a.route==='Cris intervention'||(a.route==='Tim decision'&&a.timOptInVerified===true);
const time=stamp=>new Date(stamp).toLocaleString(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit',timeZoneName:'short'});
function relevant(file,view){
  if(view==='review')return file.state!=='Reviewed';
  if(file.state!=='Reviewed')return false;
  if(view==='optional')return Boolean(file.timVisibility);
  if(view==='team')return !file.actions.some(a=>ownerAction(a));
  if(view==='owners')return file.actions.some(a=>ownerAction(a));
  return file.actions.some(a=>ownerAction(a)&&a.route===assigned[view]);
}

function Evidence({file}){
  return <details className="mt-3">
    <summary className="cursor-pointer text-sm font-medium">Evidence and completion criteria</summary>
    <div className="mt-2 space-y-2 text-sm">
      {file.basis&&<p>{file.basis}</p>}
      {file.waiting&&<p><strong>Waiting on</strong> {file.waiting}</p>}
      {file.escalation&&<p><strong>When to escalate</strong> {file.escalation}</p>}
      {file.reviewed&&<p>Reviewed {time(file.reviewed)}{file.reviewer?' by '+file.reviewer:''}.</p>}
      {!!file.references.length&&<ul className="space-y-1">{file.references.map(r=><li className="break-words" key={r.type+r.id}>{r.type} · {r.at} · {r.id}</li>)}</ul>}
    </div>
  </details>;
}

export default function OwnerDecisions({desk}){
  const [params,setParams]=useSearchParams();
  const [query,setQuery]=useState('');
  const views=desk.history?.length?[...choices,['history','Decision history']]:choices;
  const view=views.some(([key])=>key===params.get('view'))?params.get('view'):'owners';
  const selected=view==='history'?[]:desk.files.filter(file=>relevant(file,view));
  const visible=selected.filter(file=>(file.address||'').toLowerCase().includes(query.trim().toLowerCase()));
  const pending=desk.files.filter(file=>file.state!=='Reviewed');
  const prior=pending.filter(file=>['review','optional'].includes(view)?false:view==='team'?!file.actions.some(a=>ownerAction(a)):
    view==='owners'?file.actions.some(a=>ownerAction(a)):file.actions.some(a=>ownerAction(a)&&a.route===assigned[view]));
  function choose(key,file){const next=new URLSearchParams(params);next.set('view',key);if(file)next.set('file',file);else next.delete('file');setParams(next);setQuery('');}
  return <section aria-label="Signed deal decisions" className="space-y-4">
    <h1 className="text-2xl font-bold">Signed deal decisions</h1>
    <p>Cris Santos owns seller welcome calls and dispositions. Each file shows who can complete its next action.</p>
    <div className="flex flex-wrap gap-2" role="group" aria-label="Filter handoffs">{views.map(([key,label])=>
      <button key={key} type="button" aria-pressed={view===key} onClick={()=>choose(key)}
        className={'rounded-md border px-3 py-2 text-sm '+(view===key?'bg-primary text-primary-foreground':'bg-card')}>
        {label} ({key==='history'?desk.history.length:desk.files.filter(f=>relevant(f,key)).length})</button>)}</div>
    {view==='history'&&<DecisionHistory history={desk.history} initial={params.get('file')}/>}
    {view!=='history'&&prior.length>0&&<button className="rounded-md border p-3 text-left" onClick={()=>choose('review')}>
      {prior.length} previously assigned {prior.length===1?'file needs':'files need'} fresh evidence. Open the review queue.</button>}
    {selected.length>1&&<label className="block text-sm">Find a property
      <input className="ml-2 rounded border bg-background p-2" type="search" value={query} onChange={e=>setQuery(e.target.value)} placeholder="Street or city"/>
    </label>}
    {view!=='history'&&!visible.length&&<p role="status">{query?'No matching property.':view==='review'?'Every monitored file has a current review.':'No current files in this queue.'}</p>}
    {visible.map(file=><article key={file.id} className="space-y-3 rounded-lg border p-4">
      <header><h2 className="text-lg font-semibold"><a className="underline" href={'https://leo.sm3marketing.com/leads/'+encodeURIComponent(file.id)}>{file.address||'Leo file'}</a></h2>
        <p className="text-sm">{[file.immediate?'Immediate attention':null,file.stage,file.state!=='Reviewed'?file.state:null].filter(Boolean).join(' · ')}</p></header>
      {file.state!=='Reviewed'&&<p className="text-sm">{file.changed.length?'Changed sources include '+file.changed.join(', ')+'. ':''}
        {file.actions.length?'The actions below are from the previous review.':'The accountable person and next step need verification.'}</p>}
      {file.timVisibility&&file.state==='Reviewed'&&<p><strong>For Tim’s optional review</strong> {file.timVisibility}</p>}
      {file.actions.filter(a=>a.route!=='Tim decision'||ownerAction(a)).filter(a=>view==='tim'||view==='cris'?a.route===assigned[view]:view==='owners'?ownerAction(a):true).map((a,i)=>
        <section key={a.route+i} className="space-y-1 border-l-2 pl-3">
          <h3 className="font-semibold">{a.owner} · {a.route}</h3>
          <p>{a.action}</p><p className="text-sm"><strong>When</strong> {a.checkpoint}</p>
          {a.proof&&<p className="text-sm"><strong>Done when</strong> {a.proof}</p>}
        </section>)}
      {file.recheck&&<p className="text-sm">Internal recheck {time(file.recheck)}.</p>}
      {(file.basis||file.references.length>0)&&<Evidence file={file}/>}
      {desk.history?.some(h=>h.id===file.id)&&<button type="button" className="text-sm underline" onClick={()=>choose('history',file.id)}>View this property's decision history</button>}
    </article>)}
  </section>;
}
