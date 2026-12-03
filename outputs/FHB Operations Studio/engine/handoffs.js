const groups={'Needs information':[],'Tim decision':[],'Optional for Tim':[],'Cris decision':[],'Team action':[],'Waiting':[],'Hold':[],'Closed':[],'Example':[]};
for(const item of data.intake){
  const needs=[];
  if(!item.owner)needs.push('owner');
  if(!item.action)needs.push('next action');
  if(!item.evidence)needs.push('source');
  if(!item.due)needs.push('checkpoint');
  if(item.due && !/^\d{4}-\d{2}-\d{2}$/.test(item.due))needs.push('date format');
  const validStates=['open','waiting','hold','closed','example'];
  if(!validStates.includes(item.status))needs.push('recognized status');
  if(!['Tim','Cris','Team',''].includes(item.decision))needs.push('decision owner');
  let group;
  if(item.status==='example')group='Example';
  else if(item.status==='hold')group='Hold';
  else if(item.status==='closed')group='Closed';
  else if(needs.length)group='Needs information';
  else if(item.status==='waiting')group='Waiting';
  else if(item.decision==='Tim' && item.timAccepted!==true)group='Optional for Tim';
  else if(['Tim','Cris'].includes(item.decision))group=item.decision+' decision';
  else group='Team action';
  const unconfirmedTim = item.decision==='Tim' && item.timAccepted!==true && /^(?:tim|timmy|timothy)(?: mudryak)?$/i.test(item.owner||'');
  groups[group].push([item.link,value(unconfirmedTim?'Next actor unverified':item.owner||'Unassigned'),value(item.action||'Missing'),value(item.due||'Unspecified'),value(needs.length&&group==='Needs information'?needs.join(', '):item.evidence||'—')]);
}
line('This register reads the editable handoff notes in the vault. Status, source and next action stay attached to the original note.');
for(const [k,rows] of Object.entries(groups)){title(k+' · '+rows.length);if(rows.length)table(['Note','Accountable person','Next action','Checkpoint','Source or missing field'],rows);else line('No items.');}
line('[[Internal handoff intake]] · [[Handoff intake template]]');
return finish('Internal handoff register','Local vault intake read '+pt(data.prepared)+'. Example notes are excluded from working queues.');
