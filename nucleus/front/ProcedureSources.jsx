import React, {useEffect,useState} from 'react';
import {api} from '@/api/base44Client';

function Downloads({row}){
  return <span className="inline-flex flex-wrap gap-3">{row.formats.map(format=>
    <a className="underline" key={format} href={'/local/procedure-sources?record='+encodeURIComponent(row.record)+'&format='+format}>
      {format==='word'?'Formatted Word copy':'Drive Markdown'}</a>)}</span>;
}

export default function ProcedureSources({record}){
  const [rows,setRows]=useState([]);
  const [filter,setFilter]=useState('');
  const [error,setError]=useState('');
  useEffect(()=>{
    let mounted=true;
    setRows([]);setError('');
    api('/local/procedure-sources'+(record?'?record='+encodeURIComponent(record):''),{},'GET')
      .then(items=>{if(mounted)setRows(items);})
      .catch(err=>{if(mounted)setError(err.message);});
    return ()=>{mounted=false;};
  },[record]);
  if(record)return rows.length?<div className="my-3 text-sm print:hidden"><Downloads row={rows[0]}/></div>:null;
  const eligible=rows.filter(r=>[r.title,r.category,r.status].join(' ').toLowerCase().includes(filter.trim().toLowerCase()));
  return <details className="rounded-lg border p-4">
    <summary className="cursor-pointer font-semibold">Original procedure copies{rows.length?' ('+rows.length+')':''}</summary>
    {error&&<p role="status">{error}</p>}
    <label className="my-3 block text-sm">Find a procedure
      <input className="mt-1 block w-full rounded border bg-background px-3 py-2" value={filter} onChange={e=>setFilter(e.target.value)}/>
    </label>
    <ul className="divide-y">{eligible.map(row=><li key={row.record} className="py-2 text-sm">
      <div className="font-medium">{row.title}</div><div>{row.status} · {row.category}</div><Downloads row={row}/>
    </li>)}</ul>
    {rows.length>0&&!eligible.length&&<p role="status">No matching procedure.</p>}
  </details>;
}
