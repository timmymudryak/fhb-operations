const at = Date.parse(data.captured);
const all = data.tasks;
const overdue = all.filter(t => t.due_at && Date.parse(t.due_at)<at);
const noDue = all.filter(t => !t.due_at);
const noOwner = all.filter(t => !t.owners.length);
const generic = t => t.title.trim().toLowerCase()==='follow up with seller/agent';
line('**'+all.length+' open · '+overdue.length+' overdue at capture · '+noOwner.length+' without a named owner · '+noDue.length+' without a due date.**');
line('These are recorded task conditions. Check later completion, contact restrictions and any existing decision in Leo before acting.');
const label=t=>leo(t.lead_id,t.address || 'Leo file');
const reviewed = data.taskReview;
title('Which overdue items need Tim or Cris?');
if (!reviewed) {
  line('This snapshot has no dated case review. The live task list below identifies missing owners and deadlines.');
} else {
  const current = new Map(overdue.map(task => [task.id, task]));
  const matched = new Set();
  const decisions = [], holds = [], changed = new Set();
  const sameOwners = (a,b) => JSON.stringify([...(a || [])].sort()) === JSON.stringify([...(b || [])].sort());
  for (const item of reviewed.cases) {
    const eligible = [];
    for (const old of item.tasks) {
      const task = current.get(old.id);
      if (!task || task.lead_id !== item.lead_id) continue;
      if (task.title !== old.title || Date.parse(task.due_at) !== Date.parse(old.due_at) || !sameOwners(task.owners, old.owners)) {
        changed.add(task.id);
        continue;
      }
      matched.add(task.id);
      eligible.push(task);
    }
    if (!eligible.length) continue;
    const row = [label(eligible[0]),value(item.bucket),value(item.title),value(item.action),value(item.condition),pt(item.reviewedAt || reviewed.at)];
    if (['Tim','Cris'].includes(item.bucket)) decisions.push(row);
    if (item.bucket === 'Hold') holds.push(row);
  }
  line('Latest detailed review '+pt(reviewed.at)+'. '+matched.size+' of '+overdue.length+' currently overdue tasks still match their reviewed file, task ID, wording, deadline and owners. '+(overdue.length-matched.size)+' overdue tasks need a fresh case review, including '+changed.size+' whose fields changed.');
  line('A matching task preserves the earlier decision context. Check subsequent calls, documents and payments in Leo before treating the recommendation as open.');
  const headers=['File','Reviewed route','Issue at review','Reviewed next step','When to intervene','File reviewed'];
  if (decisions.length) table(headers,decisions); else line('No matched task carried a Tim or Cris escalation at the dated review.');
  title('Holds recorded in the earlier review');
  if (holds.length) table(headers,holds); else line('No matched task carried a recorded hold at the dated review.');
  title('Overdue tasks outside the matching review');
  table(['File','Open task','Recorded owner','Due'],overdue.filter(t=>!matched.has(t.id)).map(t=>[label(t),value(t.title),value(t.owners.join(', ')||'Unassigned'),pt(t.due_at)]));
}
const ordered=rows=>[...rows].sort((a,b)=>(a.due_at||'9999').localeCompare(b.due_at||'9999')||a.id.localeCompare(b.id));
function detail(t) {return [label(t),value(t.title),value(t.owners.join(', ')||'Unassigned'),pt(t.due_at),value(t.source||'Unknown')];}
title('Owner or deadline missing');
table(['File','Open task','Owner','Due','Origin'],ordered(all.filter(t=>!t.owners.length||!t.due_at)).map(detail));
title('Overdue by person');
const tally={}; for(const t of overdue){for(const u of t.owners.length?t.owners:['Unassigned'])tally[u]=(tally[u]||0)+1;}
table(['Named owner','Overdue tasks'],Object.entries(tally).sort((a,b)=>b[1]-a[1]).map(([k,v])=>[value(k),v]));
line('A shared task appears under each named owner. The overall count uses distinct task IDs.');
title('Open past their recorded deadline');
table(['File','Open task','Owner','Due','Origin'],ordered(overdue).map(detail));
title('Generic reminders');
const genericTasks=all.filter(generic);
line(genericTasks.length+' open tasks have the exact seller/agent reminder title. See [[Signed deal handoff report]] for each deal’s remaining tasks and its last reviewed next step.');
return finish('Task ownership and deadlines','Leo open-task census captured '+pt(data.captured)+'. Due times are Pacific.');
