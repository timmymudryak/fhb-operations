import React, {useEffect, useState} from 'react';
import {Link, useSearchParams} from 'react-router-dom';
import ReactMarkdown from 'react-markdown';
import {api} from '@/api/base44Client';
import Page from '@/components/shell/Page';
import ProcedureSources from '@/components/ProcedureSources';
import DriveComparison from '@/components/DriveComparison';
import SignedSchedule from '@/components/SignedSchedule';
import OwnerDecisions from '@/components/OwnerDecisions';

function cells(row) {
  return row.slice(1,-1).split(/(?<!\\)\|/).map(cell=>cell.trim());
}

export function ReportText({text}) {
  const lines=text.split('\n');
  const blocks=[];
  let prose=[];
  function flush(){
    if(prose.length)blocks.push(<ReactMarkdown key={blocks.length}>{prose.join('\n')}</ReactMarkdown>);
    prose=[];
  }
  for(let i=0;i<lines.length;i++){
    if(!lines[i].startsWith('|') || !/^\|[\s:|-]+\|$/.test(lines[i+1]||'')){
      prose.push(lines[i]);continue;
    }
    flush();
    const headers=cells(lines[i]);
    const rows=[];
    i+=2;
    while(i<lines.length && lines[i].startsWith('|')){
      rows.push(cells(lines[i]));i++;
    }
    i--;
    blocks.push(<div className="overflow-x-auto" key={blocks.length}><table className="w-full text-left text-sm">
      <thead><tr>{headers.map((h,j)=><th className="border-b p-2" key={j}>{h}</th>)}</tr></thead>
      <tbody>{rows.map((row,k)=><tr key={k}>{row.map((v,j)=><td className="border-b p-2 align-top" key={j}><ReactMarkdown>{v}</ReactMarkdown></td>)}</tr>)}</tbody>
    </table></div>);
  }
  flush();
  return blocks;
}

function OriginalTraining(){
  const [files,setFiles]=useState([]);
  const [error,setError]=useState('');
  useEffect(()=>{
    let current=true;
    api('/local/original-training',{},'GET').then(rows=>{if(current)setFiles(rows);})
      .catch(err=>{if(current)setError(err.message);});
    return ()=>{current=false;};
  },[]);
  return <details className="rounded-lg border p-4">
    <summary className="cursor-pointer font-semibold">Original acquisition training files{files.length?' ('+files.length+')':''}</summary>
    {error&&<p role="status">{error}</p>}
    <p className="my-2 text-sm">These files preserve the training material delivered to FHB. Use the current playbook when a procedure has changed.</p>
    <ul className="list-disc space-y-1 pl-5">{files.map(file=><li key={file.name}>
      <a className="underline" href={'/local/original-training?file='+encodeURIComponent(file.id)}>{file.name}</a>
    </li>)}</ul>
  </details>;
}

export default function Operations(){
  const [search]=useSearchParams();
  const desk=search.get('desk')||'signed';
  const [report,setReport]=useState(null);
  const [error,setError]=useState('');
  useEffect(()=>{
    let active=true;
    setReport(null);setError('');
    api('/local/operations?desk='+encodeURIComponent(desk),{},'GET')
      .then(data=>{if(active)setReport(data);})
      .catch(err=>{if(active)setError(err.message);});
    return ()=>{active=false;};
  },[desk]);
  if(!report)return <Page><h1>Operations desk</h1><p role="status">{error||'Loading the report…'}</p></Page>;
  const clean=report.markdown.replace(/^<!--[^\n]*-->\s*/,'').replace(/\[\[Operations desk\]\]\s*$/,'');
  const split=desk==='signed'?clean.indexOf('## Previously flagged files outside'):-1;
  return <Page>
    <nav aria-label="Operations reports" className="mb-6 flex flex-wrap gap-2">
      {report.reports.map(item=><Link key={item.code} to={'/operations?desk='+item.code}
        aria-current={desk===item.code?'page':undefined}
        className={'rounded-lg border px-3 py-2 text-sm '+(desk===item.code?'bg-primary text-primary-foreground':'bg-card')}>{item.label}</Link>)}
    </nav>
    {desk==='marketing'&&<nav className="mb-4 flex flex-wrap gap-4 text-sm underline"><Link to="/locations">Google Ads geographic coverage</Link><Link to="/channel-performance?view=archive">Historical Monday channel report</Link></nav>}
    <article className="doc-body mx-auto max-w-4xl space-y-4 pb-12">
      {desk==='signed'&&<SignedSchedule onReport={setReport}/>}
      {desk==='sourceaudit'&&<><DriveComparison/><ProcedureSources/><OriginalTraining/></>}
      {desk==='signed'&&report.ownerDesk?<><OwnerDecisions desk={report.ownerDesk}/>
        <details><summary className="cursor-pointer font-semibold">Full n8n report, active deals and parked files</summary><ReportText text={clean}/></details></>:
        <><ReportText text={split<0?clean:clean.slice(0,split)}/>
          {split>=0&&<details><summary className="cursor-pointer font-semibold">All active and parked files</summary><ReportText text={clean.slice(split)}/></details>}</>}
    </article>
  </Page>;
}
