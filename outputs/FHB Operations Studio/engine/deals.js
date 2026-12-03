const byLead = new Map();
for(const t of data.tasks){const q=byLead.get(t.lead_id)||[];q.push(t);byLead.set(t.lead_id,q);}
const active=data.deals.filter(d=>!d.parked), parked=data.deals.filter(d=>d.parked);
const ops=(d)=>[d.dispo,d.tc].every(Boolean);
const generic=t=>t.title.trim().toLowerCase()==='follow up with seller/agent';
const current=d=>byLead.get(d.id)||[];
function taskType(d){const q=current(d);return q.length===0?'No open task':q.every(generic)?'Generic reminder only':q.filter(t=>!generic(t)).map(t=>value(t.title)).join(' · ');}
line('**'+active.length+' active transactions · '+parked.length+' parked files · '+data.deals.filter(d=>!ops(d)).length+' with a blank native dispositions or TC field.**');
line(active.filter(d=>current(d).length>0&&current(d).every(generic)).length+' active deals have only the generic reminder. '+parked.filter(d=>!current(d).length).length+' parked files have no task. A held file can have a valid reason to stay quiet.');
line('Leo supplies the recorded tasks and profile assignments. Cris is FHB’s dispositions and welcome-call owner across these files. Each reviewed handoff below has its own evidence and review time. The historical review for other files was recorded '+pt(data.reviewAt)+'.');
const genericCohort = active.filter(d => current(d).length && current(d).every(generic));
const inCohort = new Set(genericCohort.map(d => d.id));
const continued=[...data.deals,...(data.outsideDeals||[])].filter(d=>!inCohort.has(d.id)&&d.actionReview&&d.actionReview.monitoring!=='released');
const files=signedActions([...genericCohort,...continued],inCohort);
title('Previously flagged files outside the generic-reminder review');
const cases=data.deals.filter(d=>!inCohort.has(d.id) && ['Tim','Cris'].includes(d.review?.bucket)).sort((a,b)=>Number(b.review.bucket==='Tim')-Number(a.review.bucket==='Tim'));
table(['File','Historically flagged for','Closing target in Leo','Historical instruction'], cases.map(d=>[leo(d.id,d.address),value(d.review.bucket),value(d.target||'Unspecified'),value(d.review.action)]));
title('Active deal desk');
table(['File','Stage','Recorded Leo dispositions / TC','Recorded target','Open task coverage'],[...active].sort((a,b)=>(a.target||'9999').localeCompare(b.target||'9999')).map(d=>[leo(d.id,d.address),value(d.stage),value((d.dispo||'Unassigned')+' / '+(d.tc||'Unassigned')),value(d.target||'Unspecified'),taskType(d)]));
title('Parked files');
table(['File','Stage','Tasks','Prior review'],parked.map(d=>[leo(d.id,d.address),value(d.stage),current(d).length,value(d.review?.bucket||'Unreviewed')]));
line('A stage or historical contract date alone cannot establish fully executed terms. Use [[Signed deal to closing]] for the documents to check.');
const history=(data.signedHistory||[]).filter(h=>h.events?.length).sort((a,b)=>(a.address||'').localeCompare(b.address||''));
if(history.length){
  title('Decision history by property');
  const events=history.flatMap(h=>h.events);
  line(history.length+' properties · '+events.filter(e=>e.kind!=='Recheck scheduled').length+' recorded reviews · '+events.filter(e=>e.kind==='Recheck scheduled').length+' checkpoint changes. Open a property to see its instructions at each review. The current owner queues are above.');
  for(const h of history){
    line('');
    line('> [!info]- '+value(h.address||h.id)+' · '+h.events.length+' records');
    for(const e of [...h.events].reverse()){
      line('>');line('> **'+pt(e.at)+' · '+value(e.kind)+'**');
      line('> '+(e.reviewer?'Reviewed by '+value(e.reviewer)+'.':'Reviewer identity was not recorded.'));
      if(e.changes?.length)line('> Changed since the prior review · '+e.changes.map(value).join(', ')+'.');
      for(const a of e.actions||[]){
        line('>');line('> **'+value(a.owner)+' · '+value(a.route)+'** '+value(a.action));
        if(a.checkpoint)line('> When · '+value(a.checkpoint));
        if(a.proof)line('> Done when · '+value(a.proof));
      }
      if(e.waiting)line('> Waiting on · '+value(e.waiting));
      if(e.basis)line('> Basis · '+value(e.basis));
      if(e.reason)line('> Release reason · '+value(e.reason));
      if(e.recheck)line('> Internal recheck · '+pt(e.recheck));
      if(e.references?.length)line('> Evidence · '+e.references.map(r=>value(r.type)+' '+value(r.id)+' ('+value(r.at)+')').join(' · '));
    }
  }
}
const captureWindow=data.captureStarted?'Leo records read from '+pt(data.captureStarted)+' through '+pt(data.captured):'Leo transaction desk captured '+pt(data.captured);
const report=finish('Signed deal handoff report',captureWindow+'. Each record reflects its individual read time. The desk includes stuck and memorandum files.');
report[0].json.ownerDesk=JSON.stringify({schema:1,batch:data.batch,captured:data.captured,started:data.captureStarted||null,files,history});
return report;
