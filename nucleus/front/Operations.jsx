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

const sectionKey = title => title.normalize('NFKD').toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'');

function linkedText(markdown, report) {
  const desks = new Map(report.reports.map(row => [row.title,row.code]));
  const library = new Map((report.libraryTitles || []).map(row => [row.title,row.key]));
  return markdown.replace(/\[\[([^\]]+)\]\]/g,(_,target) => {
    const [path,label] = target.split('|');
    const [title,section] = path.split('#');
    const shown = label || section || title;
    let url;
    if(title === 'Operations desk') url = '/operations';
    else if(desks.has(title)) {
      const desk = desks.get(title);
      url = '/operations?desk=' + desk;
      if(section && ['inventory','portfolio'].includes(desk)) url += '&section=' + sectionKey(section);
      if(desk === 'signed' && section === 'Decision history by property') url += '&view=history';
    } else if(library.has(title)) url = '/operations?desk=library&page=' + library.get(title);
    else if(title === 'Nucleus knowledge library' && desks.has('Nucleus source reconciliation')) url = '/operations?desk=sourceaudit';
    return url ? '[' + shown + '](' + url + ')' : shown;
  });
}

function Library({report}) {
  const [search,setSearch] = useSearchParams();
  const selected = report.pages.find(page => page.key === search.get('page')) || report.pages[0];
  if (!selected) return <p>No playbooks are available on this host.</p>;
  function choose(event) {
    const next = new URLSearchParams(search);
    next.set('page',event.target.value);
    setSearch(next);
  }
  return <>
    <h1>Operating playbooks</h1>
    <label htmlFor="operating-document" className="flex flex-col gap-1 text-sm font-medium">Document
      <select id="operating-document" value={selected.key} onChange={choose} className="w-full rounded-lg border bg-card px-3 py-2 text-base">
        {Array.from(new Set(report.pages.map(page => page.group))).map(group => <optgroup key={group} label={group}>
          {report.pages.filter(page => page.group === group).map(page => <option key={page.key} value={page.key}>{page.title}</option>)}
        </optgroup>)}
      </select>
    </label>
    <section aria-labelledby="operating-document-title" className="space-y-4">
      <h2 id="operating-document-title">{selected.title}</h2>
      <ReportText text={linkedText(selected.markdown,report)}/>
    </section>
  </>;
}

function InventoryReport({text}) {
  const [search,setSearch] = useSearchParams();
  const [intro,...sections] = text.split(/^## /m);
  const pages = sections.map(section => {
    const end = section.indexOf('\n');
    const title = (end < 0 ? section : section.slice(0,end)).trim();
    const key = sectionKey(title);
    return {title,key,body:end < 0 ? '' : section.slice(end+1)};
  });
  const selected = pages.find(page => page.key === search.get('section')) || pages[0];
  if (!selected) return <ReportText text={text}/>;
  function choose(event) {
    const next = new URLSearchParams(search);
    next.set('section',event.target.value);
    setSearch(next);
  }
  return <>
    <ReportText text={intro}/>
    <label className="flex flex-col gap-1 text-sm font-medium" htmlFor="inventory-section">Inventory section
      <select id="inventory-section" value={selected.key} onChange={choose} className="w-full rounded-lg border bg-card px-3 py-2 text-base">
        {pages.map(page=><option key={page.key} value={page.key}>{page.title}</option>)}
      </select>
    </label>
    <section aria-labelledby="inventory-section-title" className="space-y-4">
      <h2 id="inventory-section-title">{selected.title}</h2>
      <ReportText text={selected.body}/>
    </section>
  </>;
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
  const clean=linkedText(report.markdown.replace(/^(?:<!--[^\n]*-->\s*)+/,'').replace(/\[\[Operations desk\]\]\s*$/,''),report);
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
      {desk==='library'?<Library report={report}/>:desk==='inventory'||desk==='portfolio'?<InventoryReport text={clean}/>:desk==='signed'&&report.ownerDesk?<><OwnerDecisions desk={report.ownerDesk}/>
        <details><summary className="cursor-pointer font-semibold">Full n8n report, active deals and parked files</summary><ReportText text={clean}/></details></>:
        <><ReportText text={split<0?clean:clean.slice(0,split)}/>
          {split>=0&&<details><summary className="cursor-pointer font-semibold">All active and parked files</summary><ReportText text={clean.slice(split)}/></details>}</>}
    </article>
  </Page>;
}
