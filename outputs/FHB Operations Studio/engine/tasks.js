const at = Date.parse(data.captured);
const all = data.tasks;
const overdue = all.filter(t => t.due_at && Date.parse(t.due_at)<at);
const noDue = all.filter(t => !t.due_at);
const noOwner = all.filter(t => !t.owners.length);
const generic = t => t.title.trim().toLowerCase()==='follow up with seller/agent';
line('**'+all.length+' open · '+overdue.length+' overdue at capture · '+noOwner.length+' without a named owner · '+noDue.length+' without a due date.**');
line('These are recorded task conditions. Check later completion, contact restrictions and any existing decision in Leo before acting.');
const label=t=>leo(t.lead_id,t.address || 'Leo file');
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
