import React,{useState} from 'react';

const time=value=>new Date(value).toLocaleString(undefined,{dateStyle:'medium',timeStyle:'short'});

export default function DecisionHistory({history,initial}){
  const [chosen,setChosen]=useState(initial || history[0]?.id);
  const file=history.find(item=>item.id===chosen) || history[0];
  if(!file)return <p role="status">This report has no saved decision history.</p>;
  return <section aria-label="Decision history" className="space-y-4">
    <label className="block text-sm font-semibold">Property
      <select className="mt-1 block w-full rounded border bg-background p-2" value={file.id} onChange={e=>setChosen(e.target.value)}>
        {history.map(h=><option key={h.id} value={h.id}>{h.address || h.id}</option>)}
      </select>
    </label>
    <p className="text-sm"><a className="underline" href={'https://leo.sm3marketing.com/leads/'+encodeURIComponent(file.id)}>Open this file in Leo</a> · {file.events.length} recorded {file.events.length===1?'event':'events'}</p>
    <ol className="space-y-3">{[...file.events].reverse().map((event,i)=><li className="space-y-2 rounded border p-3" key={event.at+event.kind+i}>
      <h3 className="font-semibold">{event.kind} · <time dateTime={event.at}>{time(event.at)}</time></h3>
      {event.changes?.length>0 && <p className="text-sm">Changed since the previous review · {event.changes.join(', ')}</p>}
      {event.recheck&&<p className="text-sm">Internal recheck <time dateTime={event.recheck}>{time(event.recheck)}</time>.</p>}
      {event.reason&&<p>{event.reason}</p>}
      {event.actions?.map((a,j)=><div className="space-y-1 border-l-2 pl-3" key={j}>
        <p><strong>{a.owner} · {a.route}</strong></p><p>{a.action}</p>
        <p className="text-sm"><strong>When</strong> {a.checkpoint}</p><p className="text-sm"><strong>Done when</strong> {a.proof}</p>
      </div>)}
      <details><summary className="cursor-pointer text-sm font-medium">Review source and attribution</summary>
        <div className="mt-2 space-y-2 text-sm"><p>{event.reviewer?'Recorded by '+event.reviewer+'.':'Reviewer identity was not recorded.'}</p>
          {event.waiting&&<p><strong>Waiting on</strong> {event.waiting}</p>}
          {event.basis&&<p><strong>Basis</strong> {event.basis}</p>}
          {event.references?.length>0&&<ul>{event.references.map(r=><li key={r.type+r.id} className="break-words">{r.type} · {r.at} · {r.id}</li>)}</ul>}
        </div>
      </details>
    </li>)}</ol>
  </section>;
}
