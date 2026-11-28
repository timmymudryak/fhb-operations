import React,{useEffect,useState} from 'react';
import {api} from '@/api/base44Client';

export default function DriveComparison(){
  const [status,setStatus]=useState(null),[result,setResult]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  useEffect(()=>{
    let active=true;
    api('/local/drive-status',{},'GET').then(s=>{if(active)setStatus(s);}).catch(err=>{if(active)setError(err.message);});
    return ()=>{active=false;};
  },[]);
  async function compare(live){
    setBusy(true);setError('');setResult(null);
    try{setResult(await api('/local/drive-preview',{live}));}catch(err){setError(err.message);}finally{setBusy(false);}
  }
  return <details className="rounded-lg border p-4">
    <summary className="cursor-pointer font-semibold">Google Drive procedure backup</summary>
    {status&&<div className="my-3 text-sm"><p>{status.writerEnabled&&status.renewable?'Production publishing enabled.':'Production publishing is off.'}
      {status.lastSuccess?' Last verified publication '+new Date(status.lastSuccess).toLocaleString()+'.':''}</p>
      {status.error&&<p role="status">{status.error}</p>}</div>}
    <div className="my-3 flex flex-wrap gap-3">
      <button className="rounded border px-3 py-2 text-sm" onClick={()=>compare(false)} disabled={busy}>Compare with saved Drive copies</button>
      {status?.connected&&<button className="rounded border px-3 py-2 text-sm" onClick={()=>compare(true)} disabled={busy}>Compare with live Drive</button>}
    </div>
    {busy&&<p role="status">Comparing procedures and the full export…</p>}
    {error&&<p role="status">{error}</p>}
    {result&&<section className="space-y-2 text-sm"><h3 className="font-semibold">{result.source}</h3>
      <p>{result.procedures} procedures and one full export. {result.totals.unchanged} unchanged, {result.totals.create} new, {result.totals.update} updated,
        {' '}{result.totals.adopt} already copied, {result.totals.retire} ready to retain in the removed folder, {result.totals.review} needing review.</p>
      <ul className="list-disc pl-5">{result.items.map(r=><li key={r.key}>{r.category?r.category+' / ':''}{r.name}. {r.reason}</li>)}</ul>
    </section>}
  </details>;
}
