import React,{useState} from 'react';
import {api} from '@/api/base44Client';

const routes=['Tim decision','Cris intervention','Prepare for decision','Waiting on third party','Scheduled checkpoint','Routine execution'];
const owners={'Tim decision':'Tim Mudryak','Cris intervention':'Cris Santos'};
const fields={action:'Next action',checkpoint:'When it is due',proof:'What proves completion',waiting_on:'Waiting on',basis:'What the sources establish',escalation:'When an owner steps in'};
const ident=r=>JSON.stringify([r.type,r.id]);
function localDate(iso){
  if(!iso||Date.parse(iso)<=Date.now())return '';
  const d=new Date(iso);
  return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16);
}

function DecisionForm({data,onClose,onSaved}){
  const old=data.previous;
  const [form,setForm]=useState(()=>({
    ...Object.fromEntries(Object.keys(fields).map(k=>[k,old[k]||''])),route:old.route||'',owner:old.owner||'',
    tim_opt_in:old.tim_opt_in,tim_visibility:old.tim_visibility||'',priority:old.priority||'normal',review_after:localDate(old.review_after),
    additional:(old.additional||[]).map(a=>({...a})),monitoring:'continue',release_reason:''}));
  const [selected,select]=useState(new Set());
  const [expanded,setExpanded]=useState(false);
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  const [requestId,setId]=useState(()=>crypto.randomUUID());
  function changed(){setId(crypto.randomUUID());setError('');}
  function field(k,v){changed();setForm(f=>({...f,[k]:v}));}
  function extra(i,k,v){field('additional',form.additional.map((a,j)=>i===j?{...a,[k]:v}:a));}
  const available=new Set(data.sources.map(ident));
  const prior=(old.references||[]).filter(r=>!available.has(ident(r)));
  const sources=[...data.sources,...prior.map(r=>({...r,historical:true}))];
  const shown=expanded?sources:sources.slice(0,12);
  function toggle(r){changed();const next=new Set(selected);if(next.has(ident(r)))next.delete(ident(r));else next.add(ident(r));select(next);}
  function timChoice(action, setChoice){
    if(action.route!=='Tim decision')return null;
    const options=data.sources.filter(s=>selected.has(ident(s))).flatMap(s=>(s.tim_statements||[]).map(quote=>({type:s.type,id:s.id,at:s.at,quote})));
    return <label className="block">Tim’s dated acceptance of this action
      <select required className="block w-full rounded border bg-background p-2" value={options.some(o=>JSON.stringify(o)===JSON.stringify(action.tim_opt_in))?JSON.stringify(action.tim_opt_in):''}
        onChange={e=>setChoice(JSON.parse(e.target.value))}>
        <option value="" disabled>Select Tim’s statement from the cited originals</option>
        {options.map(o=><option key={JSON.stringify(o)} value={JSON.stringify(o)}>{o.at} · {o.quote}</option>)}</select>
      {!options.length&&<small>Select a dated source in which Tim personally accepts this action. Optional visibility is available below.</small>}</label>;
  }
  async function submit(e){
    e.preventDefault();setError('');
    if(!data.sources.some(s=>selected.has(ident(s)))){setError('Select at least one record from this Leo capture.');return;}
    setBusy(true);
    try{
      const decision={...form,owner:owners[form.route]||form.owner,lead_id:data.lead_id,fingerprint:data.fingerprint,
        review_after:form.review_after?new Date(form.review_after).toISOString():null,
        additional:form.additional.map(a=>({...a,owner:owners[a.route]})),
        references:sources.filter(s=>selected.has(ident(s))).map(({type,id,at})=>({type,id,at}))};
      const receipt=await api('/local/signed-review',{request_id:requestId,decision});
      onSaved(receipt);
    }catch(err){setError(err.message);}
    finally{setBusy(false);}
  }
  return <form onSubmit={submit} className="mt-4 space-y-4">
    <h3 className="font-semibold"><a className="underline" href={'https://leo.sm3marketing.com/leads/'+encodeURIComponent(data.lead_id)}>{data.address}</a></h3>
    <p className="text-sm">Check the original record before saving. Earlier wording is available to edit. Source selection starts empty.</p>
    <fieldset disabled={busy} className="space-y-3"><legend className="font-semibold">Evidence reviewed</legend>
      {shown.map(r=><label className="flex items-start gap-2 text-sm" key={ident(r)}>
        <input type="checkbox" checked={selected.has(ident(r))} onChange={()=>toggle(r)}/>
        <span className="break-words">{r.type} · {r.at}{r.changed?' · changed':''}{r.historical?' · earlier external or missing citation':''}
          {r.sourceLeadId&&<a className="block underline" href={'https://leo.sm3marketing.com/leads/'+encodeURIComponent(r.sourceLeadId)} target="_blank" rel="noreferrer">Open the property where Leo filed this message</a>}
          {r.excerpt&&<span className="block">{r.excerpt}</span>}<small className="block">{r.id}</small></span>
      </label>)}
      {sources.length>12&&<button type="button" className="underline" onClick={()=>setExpanded(!expanded)}>{expanded?'Show fewer records':'Show all '+sources.length+' records'}</button>}
    </fieldset>
    <fieldset disabled={busy} className="space-y-3"><legend className="font-semibold">Verified handoff</legend>
      <label className="block">Route<select aria-label="Route" required className="block w-full rounded border bg-background p-2" value={form.route} onChange={e=>field('route',e.target.value)}>
        <option value="">Select a route</option>{routes.map(v=><option key={v}>{v}</option>)}</select></label>
      <label className="block">Accountable person<input required maxLength={180} readOnly={Boolean(owners[form.route])} className="block w-full rounded border bg-background p-2" value={owners[form.route]||form.owner} onChange={e=>field('owner',e.target.value)}/></label>
      {timChoice(form,v=>field('tim_opt_in',v))}
      {Object.entries(fields).map(([k,label])=><label key={k} className="block">{label}
        <textarea required rows={k==='basis'?3:2} maxLength={1800} className="block w-full rounded border bg-background p-2" value={form[k]} onChange={e=>field(k,e.target.value)}/></label>)}
      <label className="block">Material issue Tim may choose to review (optional)
        <textarea maxLength={1000} rows={2} className="block w-full rounded border bg-background p-2" value={form.tim_visibility} onChange={e=>field('tim_visibility',e.target.value)}/></label>
      <label className="block">Priority<select className="ml-2 rounded border bg-background p-2" value={form.priority} onChange={e=>field('priority',e.target.value)}>
        <option value="normal">Normal</option><option value="immediate">Immediate</option></select></label>
      <label className="block">Internal recheck in {Intl.DateTimeFormat().resolvedOptions().timeZone}
        <input type="datetime-local" className="block rounded border bg-background p-2" value={form.review_after} onChange={e=>field('review_after',e.target.value)}/></label>
      {form.additional.map((a,i)=><fieldset className="space-y-2 rounded border p-3" key={i}><legend>Additional owner decision</legend>
        <label className="block">Decision owner<select aria-label="Decision owner" required className="ml-2 rounded border bg-background p-2" value={a.route} onChange={e=>extra(i,'route',e.target.value)}>
          <option value="">Select an owner</option>{Object.keys(owners).filter(r=>r!==form.route).map(r=><option key={r} value={r}>{owners[r]}</option>)}</select></label>
        {timChoice(a,v=>extra(i,'tim_opt_in',v))}
        {['action','checkpoint','proof'].map(k=><label key={k} className="block">{fields[k]}
          <textarea required maxLength={1200} className="block w-full rounded border bg-background p-2" value={a[k]} onChange={e=>extra(i,k,e.target.value)}/></label>)}
        <button type="button" className="underline" onClick={()=>field('additional',form.additional.filter((_,j)=>i!==j))}>Remove additional decision</button>
      </fieldset>)}
      {form.additional.length<Object.keys(owners).filter(r=>r!==form.route).length&&<button type="button" className="underline" onClick={()=>field('additional',[...form.additional,{route:'',action:'',checkpoint:'',proof:''}])}>Add another owner decision</button>}
      {!data.generic&&!owners[form.route]&&!form.additional.length&&<label className="block"><input type="checkbox" checked={form.monitoring==='released'} onChange={e=>field('monitoring',e.target.checked?'released':'continue')}/> Release this file from monitoring</label>}
      {form.monitoring==='released'&&<label className="block">Evidence that all interventions are complete
        <textarea required maxLength={1200} className="block w-full rounded border bg-background p-2" value={form.release_reason} onChange={e=>field('release_reason',e.target.value)}/></label>}
    </fieldset>
    {error&&<p role="alert">{error}</p>}
    <div className="flex gap-2"><button type="submit" disabled={busy} className="rounded bg-primary px-3 py-2 text-primary-foreground">{busy?'Publishing decision…':'Save verified decision'}</button>
      <button type="button" disabled={busy} className="rounded border px-3 py-2" onClick={onClose}>Close review</button></div>
  </form>;
}

export default function SignedReview({onSaved}){
  const [list,setList]=useState(null),[file,setFile]=useState(null),[error,setError]=useState(''),[receipt,setReceipt]=useState(null);
  const [busy,setBusy]=useState(false);
  async function open(id){
    setBusy(true);setError('');
    try{const result=await api('/local/signed-review'+(id?'?lead='+encodeURIComponent(id):''),{},'GET');
      if(id)setFile(result);else{setList(result);setFile(null);}}
    catch(err){setError(err.message);}
    finally{setBusy(false);}
  }
  return <details className="mt-3 rounded border p-3" onToggle={e=>{if(e.currentTarget.open&&!list&&!busy)open();}}>
    <summary className="cursor-pointer font-medium">Review and record a changed handoff</summary>
    {error&&<p role="alert">{error}</p>}{busy&&<p role="status">Reading the current evidence…</p>}
    {receipt&&<p role="status">Decision saved. {receipt.verified} of {receipt.monitored} files have a current review. {receipt.draftIssue||''}</p>}
    {file?<DecisionForm key={file.lead_id+file.fingerprint} data={file} onClose={()=>setFile(null)} onSaved={r=>{setReceipt(r);setFile(null);open();onSaved();}}/>:
      list&&<div className="mt-3 space-y-2">{list.cases.length?list.cases.map(row=><div key={row.lead_id}><button disabled={busy||!row.source_complete} className="underline" onClick={()=>open(row.lead_id)}>{row.address}</button>
        {!row.source_complete?' · awaiting a complete source read':row.checkpoint_due?' · checkpoint due':' · evidence review'}</div>):<p>Every monitored file has a current review.</p>}
        <button type="button" disabled={busy} className="underline" onClick={()=>open()}>Refresh review list</button></div>}
  </details>;
}
