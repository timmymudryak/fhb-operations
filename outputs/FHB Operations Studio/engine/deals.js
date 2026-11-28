const byLead = new Map();
for(const t of data.tasks){const q=byLead.get(t.lead_id)||[];q.push(t);byLead.set(t.lead_id,q);}
const active=data.deals.filter(d=>!d.parked), parked=data.deals.filter(d=>d.parked);
const ops=(d)=>[d.dispo,d.tc].every(Boolean);
const generic=t=>t.title.trim().toLowerCase()==='follow up with seller/agent';
const current=d=>byLead.get(d.id)||[];
function taskType(d){const q=current(d);return q.length===0?'No open task':q.every(generic)?'Generic reminder only':q.filter(t=>!generic(t)).map(t=>value(t.title)).join(' · ');}
line('**'+active.length+' active transactions · '+parked.length+' parked files · '+data.deals.filter(d=>!ops(d)).length+' missing a dispositions or TC assignment.**');
line(active.filter(d=>current(d).length>0&&current(d).every(generic)).length+' active deals have only the generic reminder. '+parked.filter(d=>!current(d).length).length+' parked files have no task. A held file can have a valid reason to stay quiet.');
line('Leo supplies the current task and role assignments. Each reviewed handoff below has its own evidence and review time. The historical review for other files was recorded '+pt(data.reviewAt)+'.');
const genericCohort = active.filter(d => current(d).length && current(d).every(generic));
const inCohort = new Set(genericCohort.map(d => d.id));
const continued=[...data.deals,...(data.outsideDeals||[])].filter(d=>!inCohort.has(d.id)&&d.actionReview&&d.actionReview.monitoring!=='released');
const files=signedActions([...genericCohort,...continued],inCohort);
title('Previously flagged files outside the generic-reminder review');
const cases=data.deals.filter(d=>!inCohort.has(d.id) && ['Tim','Cris'].includes(d.review?.bucket)).sort((a,b)=>Number(b.review.bucket==='Tim')-Number(a.review.bucket==='Tim'));
table(['File','Review owner','Closing target in Leo','Last reviewed next step'], cases.map(d=>[leo(d.id,d.address),value(d.review.bucket),value(d.target||'Unspecified'),value(d.review.action)]));
title('Active deal desk');
table(['File','Stage','Dispositions / TC','Recorded target','Open task coverage'],[...active].sort((a,b)=>(a.target||'9999').localeCompare(b.target||'9999')).map(d=>[leo(d.id,d.address),value(d.stage),value((d.dispo||'Unassigned')+' / '+(d.tc||'Unassigned')),value(d.target||'Unspecified'),taskType(d)]));
title('Parked files');
table(['File','Stage','Tasks','Prior review'],parked.map(d=>[leo(d.id,d.address),value(d.stage),current(d).length,value(d.review?.bucket||'Unreviewed')]));
line('A stage or historical contract date alone cannot establish fully executed terms. Use [[Signed deal to closing]] for the documents to check.');
const captureWindow=data.captureStarted?'Leo records read from '+pt(data.captureStarted)+' through '+pt(data.captured):'Leo transaction desk captured '+pt(data.captured);
const report=finish('Signed deal handoff report',captureWindow+'. Each record reflects its individual read time. The desk includes stuck and memorandum files.');
report[0].json.ownerDesk=JSON.stringify({schema:1,batch:data.batch,captured:data.captured,started:data.captureStarted||null,files});
return report;
