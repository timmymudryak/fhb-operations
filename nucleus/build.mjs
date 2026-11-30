import { cpSync, readFileSync, writeFileSync, mkdirSync, readdirSync, existsSync, rmSync, renameSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { createRequire } from 'node:module';
import { spawnSync } from 'node:child_process';
import {buildLocations} from './locations-build.mjs';
import {currentGuidance} from './current_guidance.mjs';
import {buildLibrary} from './playbook-library.mjs';

const home=resolve(process.argv[2]);
const base=dirname(fileURLToPath(import.meta.url)),original=join(home,'source'), app=join(home,'build-source');
mkdirSync(app,{recursive:true});
for(const f of ['src','index.html','jsconfig.json','tailwind.config.js','postcss.config.js','package.json','package-lock.json'])cpSync(join(original,f),join(app,f),{recursive:true});
const modules=join(original,'node_modules');
const require=createRequire(join(original,'package.json'));
const fs=await import('node:fs');
if(!existsSync(join(app,'node_modules')))fs.symlinkSync(modules,join(app,'node_modules'),'dir');
const front=join(base,'front');
cpSync(join(front,'DriveComparison.jsx'),join(app,'src/components/DriveComparison.jsx'));
cpSync(join(front,'SignedSchedule.jsx'),join(app,'src/components/SignedSchedule.jsx'));
cpSync(join(front,'DecisionHistory.jsx'),join(app,'src/components/DecisionHistory.jsx'));
cpSync(join(front,'OwnerDecisions.jsx'),join(app,'src/components/OwnerDecisions.jsx'));
cpSync(join(front,'SignedReview.jsx'),join(app,'src/components/SignedReview.jsx'));
for(const [name,path] of Object.entries({'AuthContext.jsx':'lib/AuthContext.jsx','base44Client.js':'api/base44Client.js','Login.jsx':'pages/Login.jsx','Operations.jsx':'pages/Operations.jsx'}))cpSync(join(front,name),join(app,'src',path));
for(const name of ['Register','ResetPassword','ForgotPassword','Mfa','OAuthConsent'])writeFileSync(join(app,'src/pages',name+'.jsx'),"export {default} from './Login';\n");
const appFile=join(app,'src/App.jsx');
const onboardingPage=join(app,'src/pages/Onboarding.jsx');
const repSelection='const [selectedRepId, setSelectedRepId] = useState(null);';
let page=readFileSync(onboardingPage,'utf8');
if(!page.includes(repSelection))throw Error('Expected training rep selector was missing.');
writeFileSync(onboardingPage,page.replace(repSelection,"const [selectedRepId, setSelectedRepId] = useState(() => new URLSearchParams(window.location.search).get('rep'));"));
const trainingView=join(app,'src/components/onboarding/OnboardingWorkspace.jsx');
let workspace=readFileSync(trainingView,'utf8');
const pick='const [selected, setSelected] = useState(null);';
const focus='const [focusId, setFocusId] = useState(null);';
if(!workspace.includes(pick)||!workspace.includes(focus))throw Error('Expected training task selector was missing.');
workspace=workspace.replace(pick,"const linkedTask = assignments.find(row => row.id === new URLSearchParams(window.location.search).get('assignment'));\n  const [selected, setSelected] = useState(linkedTask && STAGES.some(s => s.id === linkedTask.stage) ? linkedTask.stage : null);");
writeFileSync(trainingView,workspace.replace(focus,'const [focusId, setFocusId] = useState(linkedTask?.task_id || null);'));
let routing=readFileSync(appFile,'utf8').replace("import { useEffect }", "import Operations from '@/pages/Operations';\nimport { useEffect }");
const workRoute='<Route path="/work"';
if(!routing.includes(workRoute))throw Error('Expected My Work route was missing.');
writeFileSync(appFile,routing.replace(workRoute,'<Route path="/operations" element={<Operations />} />\n          '+workRoute));
const homeFile=join(app,'src/pages/Home.jsx');
let h=readFileSync(homeFile,'utf8');const search='<HomeSearch docs={allDocs} />';
if(!h.includes(search))throw Error('Expected Nucleus home search was missing.');
writeFileSync(homeFile,h.replace(search,search+'\n      {(access.isAdmin || access.departments.some(d=>["Dispositions","Transaction Management"].includes(d))) && <Link to="/operations" className="mt-4 block rounded-xl border border-border bg-card p-4 font-semibold">Signed deal desk</Link>}'));
const performance=join(app,'src/pages/ChannelPerformance.jsx');
const legacy=join(app,'src/pages/HistoricalChannelPerformance.jsx');
cpSync(performance,legacy);
writeFileSync(performance,`import React from 'react';
import {Link,useSearchParams} from 'react-router-dom';
import Historical from './HistoricalChannelPerformance';
import {Navigate} from 'react-router-dom';
export default function ChannelPerformance(){
  const [q]=useSearchParams();
  if(q.get('view')!=='archive')return <Navigate replace to="/operations?desk=marketing" />;
  return <div><div className="p-3"><Link className="underline" to="/operations?desk=marketing">Current FHB marketing report</Link></div><Historical/></div>;
}`);
const ads=join(app,'src/components/geo/AdsWebhookSection.jsx');
writeFileSync(ads,readFileSync(ads,'utf8').replace('"https://fhb-knowledge-core.base44.app/functions/ingestAdsReport"','window.location.origin+"/local/ads-ingest"'));
const settingsPage=join(app,'src/pages/Settings.jsx');
writeFileSync(settingsPage,readFileSync(settingsPage,'utf8').replace('<AdsWebhookSection />',
  '<AdsWebhookSection /><a className="mt-3 inline-block underline" href="/local/ads-sender">Download the Google Ads reporting script</a>'));
const locationsContext=join(app,'src/lib/locationsCtx.js');
const contextSource=readFileSync(locationsContext,'utf8');
if(!contextSource.includes('selectedActions.has(c.conversionActionId)'))throw Error('The source conversion action filter changed.');
writeFileSync(locationsContext,contextSource.replaceAll('selectedActions.has(c.conversionActionId)',
  "(selectedActions.has(c.conversionActionId) || selectedActions.has(String(c.conversionActionId).split('/').pop()))"));
buildLocations(base,app);
writeFileSync(join(app,'vite.config.js'),"import {defineConfig} from 'vite';import react from '@vitejs/plugin-react';import {fileURLToPath} from 'node:url';export default defineConfig({plugins:[react()],resolve:{alias:{'@':fileURLToPath(new URL('./src',import.meta.url))}}});");
const nextServer=join(home,'server-next');
mkdirSync(nextServer,{recursive:true});
currentGuidance(base,app,home,nextServer);
const tmp=join(home,'dist-next');mkdirSync(tmp,{recursive:true});
const proc=spawnSync(process.execPath,[join(modules,'vite/bin/vite.js'),'build','--outDir',tmp,'--emptyOutDir'],{cwd:app,stdio:'inherit'});
if(proc.status!==0)throw Error('The UI build failed.');
const esbuild=require('esbuild'),out=join(home,'handlers-next');mkdirSync(out,{recursive:true});
const functions=join(original,'base44/functions');
const entries=Object.fromEntries(readdirSync(functions).map(n=>[n,join(functions,n,'entry.ts')]));
await esbuild.build({entryPoints:entries,outdir:out,outExtension:{'.js':'.mjs'},bundle:true,platform:'node',target:'node24',format:'esm',
  plugins:[{name:'independent-runtime',setup(b){
    b.onLoad({filter:/\/functions\/manageCallGroup\/entry\.ts$/},args=>{
      let source=readFileSync(args.path,'utf8');
      const block=/const existingParts = await (base44\.asServiceRole\.entities\.RecordedCall)\.filter\(\s*\{ lead_id \},\s*"part_order",\s*500\s*\);\s*const nextOrder = existingParts.length;/;
      if(!block.test(source))throw Error('The recording order calculation changed.');
      source=source.replace(block,'const latest = await $1.filter({ lead_id }, "-part_order", 1);\nconst nextOrder = latest.length ? Number(latest[0].part_order ?? -1) + 1 : 0;');
      return {contents:source,loader:'ts',resolveDir:dirname(args.path)};
    });
    b.onLoad({filter:/\/functions\/importLibrary\/entry\.ts$/},args=>{
      const source=readFileSync(args.path,'utf8');
      if(!source.includes('const DEPARTMENT_BY_CATEGORY'))throw Error('The source import department map changed.');
      return {contents:source+'\nexport {DEPARTMENT_BY_CATEGORY};',loader:'ts',resolveDir:dirname(args.path)};
    });
    b.onLoad({filter:/\/functions\/syncToDrive\/entry\.ts$/},args=>{
      const source=readFileSync(args.path,'utf8');
      if(!source.includes('function docToMarkdown(')||!source.includes('function slugify('))throw Error('The source procedure formatter changed.');
      return {contents:source+'\nexport {docToMarkdown,slugify};',loader:'ts',resolveDir:dirname(args.path)};
    });
    b.onLoad({filter:/(?:\/shared\/exportBuilder\.ts|\/functions\/listRecordedCalls\/entry\.ts)$/},args=>{
      const isExport=args.path.endsWith('/shared/exportBuilder.ts');
      let source=readFileSync(args.path,'utf8');
      const limited=/(base44(?:\.asServiceRole)?\.entities\.\w+)\.list\(("[\w-]+"), 500\)/g;
      if([...source.matchAll(limited)].length!==(isExport?6:2))throw Error('Expected source collection reads changed.');
      source="import {allRows} from '../server/all-rows.mjs';\n"+source.replace(limited,'allRows($1,$2)');
      if(isExport){
        const cap=/return payload\.documents\.length === 500[^;]*;/;
        if(!cap.test(source))throw Error('Expected source limit warning changed.');
        source=source.replace(cap,'return false;');
      }
      return {contents:source,loader:'ts',resolveDir:dirname(args.path)};
    });
    b.onResolve({filter:/^\.\.\/server\/all-rows\.mjs$/},args=>({path:args.path,external:true}));
    b.onLoad({filter:/\/functions\/(?:ingestAdsReport|geocodeCities)\/entry\.ts$/},args=>{
      let source=readFileSync(args.path,'utf8');
      if(!source.includes('await fetch(url)'))throw Error('Expected geography lookup changed.');
      source="import {readMap} from '../server/geography.mjs';\n"+source.replace('await fetch(url)','await readMap(url)');
      if(args.path.includes('/ingestAdsReport/')){
        if(!source.includes('waitUntil(processIngest(base44, body));'))throw Error('Expected ads receipt changed.');
        source=source.replace('waitUntil(processIngest(base44, body));','await processIngest(base44, body);');
        source=source.replace('try { await setSetting(base44, "ads_last_error", new Date().toISOString() + " " + error.message); } catch {}','throw error;');
        source="import {allFiltered,allRows} from '../server/all-rows.mjs';\n"+source;
        source=source.replace(/base44\.asServiceRole\.entities\.(GeoTarget|ConversionAction)\.list\(null, \d+\)/g,
          (_,entity)=>`allRows(base44.asServiceRole.entities.${entity}, "id")`);
        source=source.replace(/base44\.asServiceRole\.entities\.(LocationMetric|LocationConversion)\.filter\(\{ date: reportDate \}\)/g,
          (_,entity)=>`allFiltered(base44.asServiceRole.entities.${entity}, {date:reportDate})`);
        source=source.replace('if (!r.state) return;', 'if (r.state == null && r.granularity !== "none") return;')
          .replace('if (!r.state || !r.conversionActionId) return;', 'if (!r.conversionActionId || (r.state == null && r.granularity !== "none")) return;')
          .replaceAll('state: r.state, county:', 'state: r.state || "", county:')
          .replaceAll('${m.conversionActionId || ""}', '${String(m.conversionActionId || "").split("/").pop()}')
          .replaceAll('${r.state}|', '${r.state || ""}|');
        source+='\nexport {getFipsMaps,resolveFips};';
      }
      return {contents:source,loader:'ts',resolveDir:dirname(args.path)};
    });
    b.onResolve({filter:/^\.\.\/server\/geography\.mjs$/},args=>({path:args.path,external:true}));
    b.onResolve({filter:/^npm:@base44\/sdk(?:@.*)?$/},()=>({path:'../server/sdk.mjs',external:true}));
    b.onResolve({filter:/^base44:runtime$/},()=>({path:'../server/sdk.mjs',external:true}));
  }}]});
cpSync(join(base,'server'),nextServer,{recursive:true});
buildLibrary(dirname(base),nextServer);
const shared=join(original,'base44/shared');
const program=await import(pathToFileURL(join(shared,'onboardingProgram.ts')).href);
const quizzes=await import(pathToFileURL(join(shared,'quizContent.ts')).href);
const curriculum={version:program.PROGRAM_VERSION,stages:program.STAGES.map(({id,title,order})=>({id,title,order})),
  tasks:program.TASKS.map(({id,stage,title,required,prerequisites,order})=>({id,stage,title,required,prerequisites,order})),
  quizTaskIds:quizzes.QUIZ_TASK_IDS};
writeFileSync(join(nextServer,'training-program.json'),JSON.stringify(curriculum));
await esbuild.build({entryPoints:[join(base,'server/google.mjs')],outfile:join(nextServer,'google.mjs'),
  bundle:true,platform:'node',target:'node24',format:'esm',external:['./sdk.mjs','./data.mjs']});
cpSync(join(base,'manage.py'),join(home,'manage.py'));
for(const [from,to] of [[out,'handlers'],[nextServer,'server'],[tmp,'dist']]){
  const current=join(home,to),old=join(home,to+'-previous');
  if(existsSync(old))rmSync(old,{recursive:true});
  if(existsSync(current))renameSync(current,old);
  renameSync(from,current);
}
console.log('Built the original Nucleus screens and '+Object.keys(entries).length+' independent server functions.');
