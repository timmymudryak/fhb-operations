import {readFileSync, statSync, existsSync} from 'node:fs';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {HttpError} from './data.mjs';

const reports = [
  {code:'signed',label:'Signed deals',file:'Signed deal handoff report.md',departments:['Dispositions','Transaction Management']},
  {code:'inventory',label:'Business inventory',file:'Business inventory.md'},
  {code:'library',label:'Operating playbooks',file:'Operating playbooks.md'},
  {code:'portfolio',label:'Leo portfolio inventory',file:'Leo portfolio inventory.md',optional:true},
  {code:'signeddraft',label:'Signed deal evidence drafts',file:'Signed deal evidence drafts.md'},
  {code:'tasks',label:'Task ownership',file:'Task ownership and deadlines.md'},
  {code:'handoffs',label:'Internal handoffs',file:'Internal handoff register.md'},
  {code:'finance',label:'Finance and closings',file:'Finance and closing controls.md'},
  {code:'marketing',label:'Marketing performance',file:'Marketing source and spend.md'},
  {code:'health',label:'Source coverage',file:'Source coverage and freshness.md'},
  {code:'training',label:'Training handoffs',file:'Training handoffs.md'},
  {code:'sourceaudit',label:'Nucleus data reconciliation',file:'Nucleus source reconciliation.md'},
];

export function allowedReports(user) {
  return reports.filter(r=>user.role==='admin'||r.departments?.some(d=>(user.departments||[]).includes(d)));
}

export function readReport(folder,user,code='signed'){
  const available=allowedReports(user);
  const report=available.find(r=>r.code===code);
  if(!report)throw new HttpError(403,'This desk requires an assigned operating role.');
  const libraryFile=fileURLToPath(new URL('./operating-library.json',import.meta.url));
  const library=user.role==='admin' && existsSync(libraryFile)?JSON.parse(readFileSync(libraryFile,'utf8')):null;
  const navigation=available.filter(r=>(r.code!=='library'||library)&&(!r.optional||existsSync(join(folder,r.file))))
    .map(r=>({code:r.code,label:r.label,title:r.file.slice(0,-3)}));
  const libraryTitles=library?library.pages.map(({title,key,group})=>({title,key,group})):[];
  if(code==='library'){
    if(!library)throw new HttpError(409,'Restore the operating playbooks on this host.');
    return {code,label:report.label,markdown:'# Operating playbooks',run:library.version,saved:statSync(libraryFile).mtime.toISOString(),
      reports:navigation,libraryTitles,pages:library.pages};
  }
  const file=join(folder,report.file);
  if(!existsSync(file))throw new HttpError(409,'Refresh the FHB operations reports or restore their encrypted checkpoint.');
  const markdown=readFileSync(file,'utf8');
  const run=code==='inventory'?markdown.match(/^<!-- fhb-inventory ([\w-]+) -->/):markdown.match(/^<!-- fhb-generated ([\w-]+) -->/);
  if(!run)throw new HttpError(409,'The report has no identifiable source capture.');
  let ownerDesk=null;
  if(code==='signed'){
    const packet=join(folder,'Signed deal owner decisions.json');
    if(existsSync(packet)){
      try{
        const data=JSON.parse(readFileSync(packet,'utf8'));
        if(data.schema===1&&data.batch===run[1]&&Array.isArray(data.files))ownerDesk=data;
      }catch{/* Earlier recoveries and a publication in progress can display the verified note. */}
    }
  }
  return {markdown,code,label:report.label,run:run[1],saved:statSync(file).mtime.toISOString(),ownerDesk,
    reports:navigation,libraryTitles};
}
