import {copyFileSync,readFileSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';

function replace(source,old,next){
  if(!source.includes(old))throw Error('Locations source changed around '+old.slice(0,70));
  return source.replace(old,next);
}
function section(source,from,to,next){
  const start=source.indexOf(from),end=source.indexOf(to,start);
  if(start<0 || end<start)throw Error('Locations section missing around '+from);
  return source.slice(0,start)+next+source.slice(end);
}

export function buildLocations(base,app) {
  const src=join(app,'src');
  for(const name of ['useLocations.js','location-report.mjs'])copyFileSync(join(base,'front',name),join(src,'lib',name));
  const appFile=join(src,'App.jsx');
  let routing=readFileSync(appFile,'utf8');
  routing=replace(routing,"import Layout from '@/components/Layout';","import Layout from '@/components/Layout';\nimport {lazy,Suspense} from 'react';\nconst Locations=lazy(()=>import('@/pages/Locations'));");
  routing=replace(routing,'<Route path="/settings"', '<Route path="/locations" element={<Suspense fallback={<p role="status">Loading Locations…</p>}><Locations/></Suspense>} />\n          <Route path="/settings"');
  writeFileSync(appFile,routing);
  const settings=join(src,'pages/Settings.jsx');
  let controls=readFileSync(settings,'utf8');
  controls=replace(controls,'<SectionHeader title="Locations"', '<a className="inline-block underline text-sm mb-2" href="/locations">Open geographic coverage</a><SectionHeader title="Locations"');
  writeFileSync(settings,controls);
  const page=join(src,'pages/Locations.jsx');
  let s=readFileSync(page,'utf8');
  s=replace(s,'import { base44 } from "@/api/base44Client";',`import {useLocations} from '@/lib/useLocations';
import {comparisonSeries} from '@/lib/location-report.mjs';
import {matchCountyFips} from '@/lib/geoTopology';`);
  s=section(s,'function rangeFor(period)','export default function Locations','');
  s=section(s,'  const [metrics, setMetrics]','  const [mode,','');
  s=section(s,'  async function loadAll()', '  const flyState =',`  const today=new Date().toISOString().slice(0,10);
  const [end,setEnd]=useState(()=>{
    const supplied=new URLSearchParams(window.location.search).get('through');
    const d=supplied && new Date(supplied+'T00:00:00Z');
    return supplied && Number.isFinite(d.getTime()) && d.toISOString().slice(0,10)===supplied ? supplied : today;
  });
  const {report,ready,error,reload} = useLocations(period,role,end);
  const ctx = useMemo(()=>{
    const settings={...DEFAULT_SETTINGS,...report.settings,conversionActions:new Set((report.settings.conversionActions||[]).map(id=>String(id).split('/').pop()))};
    const input={...report,settings,topo};
    const context=buildLocationsCtx(input);
    const comparison=comparisonSeries(input,matchCountyFips);
    report.zeroDays.forEach(day=>comparison.performanceDays.add(day));
    report.unknownDays.forEach(day=>comparison.performanceDays.delete(day));
    return {...context,...comparison};
  },[report,topo]);

`);
  s=replace(s,'  const legend =',`  if(!ready)return <main id="locations-root" className="shell" aria-busy={!error}>
    <h1>Locations</h1><p role="status">{error || 'Loading geographic coverage and reporting dates…'}</p>
    {error && <button className="pill" onClick={reload}>Retry</button>}
  </main>;
  const legend =`);
  s=replace(s,'<div className="nav-tools">','<div className="nav-tools"><label className="pill">Through <input aria-label="Report through" type="date" value={end} onChange={e=>{if(e.target.value){setEnd(e.target.value);const url=new URL(window.location.href);url.searchParams.set("through",e.target.value);window.history.replaceState({}, "", url);}}} /></label>');
  s=replace(s,'<GeoImport topo={topo} onDone={(stats) => { setCheck(stats); loadAll(); }} />','{isAdmin && <GeoImport topo={topo} onDone={(stats) => { setCheck(stats); reload(); }} />}');
  s=replace(s,'<p className="lede">{ctx.total.toLocaleString()} location entries across all campaigns. Here\'s where all of them sit, what they cover, and what they cost.</p>',
    '<p className="lede">{ctx.total.toLocaleString()} entries in the {report.snapshot?.day || "undated"} targeting snapshot. Performance period {report.range.start} through {report.range.end} (UTC reporting dates). Most recent performance rows {report.latestMetric || "unavailable"}.</p>');
  writeFileSync(page,s);

  const context=join(src,'lib/locationsCtx.js');
  s=readFileSync(context,'utf8');
  s=replace(s,'dailyByFips, dailyLeadsByFips, dailyNational,','dailyByFips, dailyLeadsByFips, dailyNational:dailyNational.get("ALL") || new Map(),');
  s=replace(s,'const natLeads = new Map();','const natLeads = new Map(ctx.nationalUnassigned);');
  writeFileSync(context,s);

  const drawer=join(src,'components/geo/ChangesDrawer.jsx');
  s=readFileSync(drawer,'utf8');
  s=replace(s,'import { useMemo } from "react";','import { useMemo, useState } from "react";\nimport {changeWindow} from "@/lib/location-report.mjs";');
  s=section(s,'function addDays(', 'export function ChangesDrawer','');
  s=replace(s,'  const { groups, unresolved }', `  const [page,setPage]=useState(0);
  const total=ctx.changesByDate.length, pageSize=100;
  const last=Math.max(0,Math.ceil(total/pageSize)-1), active=Math.min(page,last);
  const { groups, unresolved }`);
  s=replace(s,'(ctx.changesByDate || []).forEach', 'ctx.changesByDate.slice(active*pageSize,(active+1)*pageSize).forEach');
  s=replace(s,'}, [ctx.changesByDate]);','}, [ctx.changesByDate,active]);');
  s=replace(s,'windowStats(ctx,','changeWindow(ctx,');
  s=replace(s,'14d before</div>','14d before · {stats.before.days}/14 performance dates</div>');
  s=replace(s,'14d after</div>','14d after · {stats.after.days}/14 performance dates</div>');
  s=replace(s,'<div className="drawer-body">',`<div className="drawer-body">
          {total>0 && <div style={{display:'flex',gap:12,alignItems:'center',marginBottom:12}}>
            {last>0 && <button className="pill" disabled={active===0} onClick={()=>setPage(active-1)}>Previous</button>}
            <span>{(active*pageSize+1).toLocaleString()}–{Math.min(total,(active+1)*pageSize).toLocaleString()} of {total.toLocaleString()} changes</span>
            {last>0 && <button className="pill" disabled={active===last} onClick={()=>setPage(active+1)}>Next</button>}
          </div>}`);
  writeFileSync(drawer,s);

  const form=join(src,'components/geo/GeoImport.jsx');
  s=readFileSync(form,'utf8');
  s=replace(s,'import { base44 }', 'import { api, base44 }');
  s=replace(s,'const CHUNK = 400;','');
  s=section(s,'  async function deleteBatched(', '  async function run()','  const submission=useRef(null);\n\n');
  s=replace(s,'    const importId = String(Date.now());',`    if(!submission.current || submission.current.locFile!==locFile || submission.current.excFile!==excFile){
      submission.current={locFile,excFile,requestId:crypto.randomUUID()};
    }`);
  s=section(s,'      if (withFips.length)', '      const stats =',`      setStatus("Saving the complete targeting snapshot…");
      const saved=await api('/local/locations/import',{requestId:submission.current.requestId,entries:withFips});
      if(saved.rows!==withFips.length)throw new Error("The stored row count differs from the file.");
      submission.current=null;
`);
  s=section(s,'    } catch (e) {\n      try {\n        const existing', '    } finally {','    } catch (e) {\n      setStatus("Import needs attention. " + (e?.message || e));\n');
  writeFileSync(form,s);
}
