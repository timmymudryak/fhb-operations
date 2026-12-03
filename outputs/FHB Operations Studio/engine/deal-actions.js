// All business decisions are dated, property-specific records from the private evidence package.
function signedActions(cohort,activeGenericIds) {
  const labels = {
    deal: 'deal terms or assignment', open_tasks: 'open task', notes: 'Leo note',
    texts: 'text conversation', calls: 'call or transcript', files: 'file list',
    appointments: 'appointment', showings: 'showing or access', retrades: 'retrade', task_history: 'task completion'
  };
  const nextRead = {
    retrades: 'Verify the latest retrade outcome and any executed terms against escrow’s instructions.',
    showings: 'Reconcile the latest showing record with the seller’s access instructions and the agent’s confirmation.',
    files: 'Inspect the newly changed documents for this property, the parties, signatures and effective terms.',
    texts: 'Read the changed conversation. Check whether it changes a commitment, permission, offer or deadline.',
    notes: 'Read the updated note and check any decision it attributes to Tim or Cris.',
    calls: 'Check the changed call or transcript for a fulfilled promise, a new commitment or an unanswered decision.',
    appointments: 'Confirm the appointment status and who is responsible for the outcome.',
    task_history: 'Read the completed task and verify whether its outcome settles the earlier action.',
    open_tasks: 'Verify the task owner, due time and wording against the deal’s current milestone.',
    deal: 'Compare the changed deal terms or assignment against the executed agreement and the accountable person.'
  };
  const namedTim = a => ['tim','tim mudryak','timmy','timmy mudryak','timothy mudryak'].includes((a.owner||'').trim().toLowerCase());
  const timOwner = a => a.route === 'Tim decision' || namedTim(a);
  const accepted = (a, refs) => a.route === 'Tim decision' && namedTim(a) && ['notes','texts'].includes(a.tim_opt_in?.type)
    && typeof a.tim_opt_in.quote==='string' && !!a.tim_opt_in.quote.trim() && !!a.tim_opt_in.id && !!a.tim_opt_in.at && a.tim_opt_in.at!=='Undated in source'
    && (refs||[]).some(r=>['type','id','at'].every(k=>r[k]===a.tim_opt_in[k]));
  const rows = cohort.map(d => {
    const review = d.actionReview, check = d.evidenceCheck;
    const changed = (check?.complete && review) ? Object.keys(labels).filter(k => check.feeds?.[k]?.sha256 !== review.feeds?.[k]?.sha256) : [];
    const ownerVerified = !review || [review,...(review.additional||[])].every(a=>!timOwner(a)||accepted(a,review.references));
    const valid = !!(review && ownerVerified && review.monitoring!=='released' && check?.complete && check.schema === review.schema && check.fingerprint === review.fingerprint && !changed.length);
    const due = valid && review.review_after && Date.parse(data.captured) >= Date.parse(review.review_after);
    return {d, review, changed, valid, due, ownerVerified};
  });
  const n = route => rows.filter(r => r.valid && !r.due && (r.review.route === route || (r.review.additional || []).some(a=>a.route===route))).length;
  const open = rows.filter(r => !r.valid || r.due).length;
  title('Signed files with only a generic reminder');
  line('Generic-reminder review: '+activeGenericIds.size+' files · '+n('Tim decision')+' Tim decision · '+n('Cris intervention')+' Cris intervention · '+n('Prepare for decision')+' preparing terms · '+open+' needing evidence review.');
  const continued=rows.filter(r=>!activeGenericIds.has(r.d.id));
  if(continued.length){
    line(continued.length+' previously reviewed files also remain under review. Owner totals include these files.');
    title('Previously reviewed files whose status or tasks changed');
    table(['File','Current position','Current task and accountable person'],continued.map(({d})=>{
      const tasks=data.tasks.filter(t=>t.lead_id===d.id);
      return [leo(d.id,d.address),value(d.outside_signed_desk?'Outside the signed transaction list · '+(d.stage||'stage unverified'):d.parked?'Parked in Leo':d.stage||'Active'),
        value(tasks.length?tasks.map(t=>t.title+' · '+(t.owners||[]).join(', ')+(t.due_at?' · '+pt(t.due_at):'')).join(' / '):'No open task')];
    }));
  }
  line('Cris Santos owns every seller welcome call and all dispositions. The next action stays with the person who can actually complete it. A routine handoff, missing coordinator or important file does not assign Tim. Tim enters his decision queue only when he personally takes the action. Checkpoint times below are operational follow-ups unless the source states a contractual deadline.');
  const byPriority=(a,b)=>Number(b.review?.priority==='immediate')-Number(a.review?.priority==='immediate')
    || String(a.review?.review_after||'9999').localeCompare(String(b.review?.review_after||'9999'));
  rows.sort(byPriority);
  const unresolved=rows.filter(r=>(!r.valid || r.due) && r.ownerVerified && r.review?.priority==='immediate');
  if(unresolved.length){
    title('Previously reported immediate concerns awaiting verification');
    table(['File','Last accountable person','Last instruction','Evidence to confirm'],
      unresolved.map(({d,review})=>[leo(d.id,d.address),value(review.owner),value(review.action),value(review.proof)]));
  }
  const expired=rows.filter(r=>r.due);
  if(expired.length){
    title('Checkpoints that need fresh confirmation');
    table(['File','Accountable','Recheck was due','Evidence to confirm'],expired.map(({d,review})=>
      [leo(d.id,d.address),value(review.owner),pt(review.review_after),value(review.proof)]));
  }
  for (const route of ['Tim decision','Cris intervention']) {
    const actions = [];
    for (const {d,review,valid,due} of rows) {
      if (!valid || due) continue;
      for (const action of [review, ...(review.additional || [])]) {
        if (action.route === route) actions.push([leo(d.id,d.address),value(action.owner),
          (action===review && review.priority==='immediate'?'**Immediate** ':'')+value(action.action),value(action.checkpoint)]);
      }
    }
    if (actions.length) {
      title(route === 'Tim decision' ? 'Tim’s decision queue' : 'Cris’s intervention queue');
      table(['File','Owner','What to do','When'],actions);
    }
  }
  const labelsInOrder = ['Tim decision','Cris intervention','Prepare for decision','Waiting on third party','Scheduled checkpoint','Routine execution','Evidence review'];
  for (const route of labelsInOrder) {
    const group = rows.filter(r => r.valid && !r.due ? r.review.route === route : route === 'Evidence review');
    if (!group.length) continue;
    title(route);
    for (const {d,review,changed,valid,due,ownerVerified} of group) {
      line('### '+leo(d.id,d.address));
      if (!valid || due) {
        line('**Evidence review** Operations desk.');
        const first = Object.keys(nextRead).find(k => changed.includes(k));
        if (due) {
          line('**Next action** Verify whether the last instruction was completed. Look for '+value(review.proof));
          line('**Recheck due** '+pt(review.review_after)+'. The original evidence still matches the last review.');
        } else {
          line('**Next action** '+(first ? nextRead[first] : 'Check the current deal evidence, assign the next action and record its proof and checkpoint.'));
          line('**Reason** '+(!d.evidenceCheck?.complete ? 'The current evidence read is incomplete or unavailable.' : !ownerVerified ? 'The earlier Tim assignment lacks a dated original showing he took this action.' : !review ? 'This property has entered the generic-reminder queue without an evidence-backed review.' : 'Evidence changed in '+value(changed.map(k=>labels[k]).join(', ') || 'the source definition')+'.'));
        }
        if (review && (!timOwner(review)||accepted(review,review.references))) line('**Last reviewed action, pending recheck** '+value(review.action)+' ('+pt(review.reviewed_at)+').');
        for (const action of review?.additional || []) {
          if (timOwner(action) && !accepted(action,review.references)) continue;
          line('**Last reviewed action for '+value(action.owner)+', pending recheck** '+value(action.action));
        }
        if (d.changedRecords?.length) {
          line('**Records that changed since the last decision**');
          table(['Source','Change','Source timestamp','Record'],d.changedRecords.map(item=>[
            value(labels[item.type]||item.type),value(item.change+(item.fields.length?' · '+item.fields.join(', '):'')),
            value((item.at?pt(item.at):'Undated')+(item.date_field?' · '+item.date_field:'')),value(item.id)
          ]));
        }
      } else {
        line('**Accountable** '+value(review.owner)+' · **Waiting on** '+value(review.waiting_on));
        line('**Next action** '+value(review.action));
        line('**Checkpoint** '+value(review.checkpoint));
        if(review.review_after) line('**Internal evidence recheck** '+pt(review.review_after)+'.');
        line('**Completion evidence** '+value(review.proof));
        for (const a of review.additional || []) {
          line('**Additional decision for '+value(a.owner)+'** '+value(a.action));
          line('**Decision checkpoint and proof** '+value(a.checkpoint)+' · '+value(a.proof));
        }
        line('**When an owner steps in** '+value(review.escalation));
        if (review.tim_visibility) line('**For Tim’s optional review** '+value(review.tim_visibility));
        line('**Basis** '+value(review.basis));
        const refs = review.references.map(r => value(r.type)+' '+value(r.at)+' · '+value(r.id)).join(' / ');
        line('**Source records** '+refs+'. Reviewed '+pt(review.reviewed_at)+'.');
      }
      line('');
    }
  }
  return rows.map(({d,review,valid,due,changed,ownerVerified})=>{
    const state=!d.evidenceCheck?.complete?'Source incomplete':!review?'First review':!ownerVerified?'Ownership review':!valid?'Evidence changed':due?'Checkpoint due':'Reviewed';
    const actions=[...(review?[review]:[]),...(review?.additional||[])].filter(a=>!timOwner(a)||accepted(a,review.references)).map(a=>({
      route:a.route,owner:a.owner,action:a.action,checkpoint:a.checkpoint,proof:a.proof,
      ...(a.route==='Tim decision'?{timOptInVerified:true}:{})
    }));
    return {id:d.id,address:d.address,stage:d.stage,coordinator:d.tc||d.dispo||null,dispositionOwner:'Cris Santos',welcomeCallOwner:'Cris Santos',
      timVisibility:valid&&!due?review.tim_visibility||null:null,generic:activeGenericIds.has(d.id),state,
      immediate:review?.priority==='immediate',reviewed:review?.reviewed_at||null,reviewer:review?.reviewed_by?.name||null,recheck:review?.review_after||null,
      waiting:review?.waiting_on||null,basis:review?.basis||null,escalation:ownerVerified?review?.escalation||null:null,actions,
      changed:changed.map(k=>labels[k]),references:(review?.references||[]).map(({type,id,at})=>({type,id,at}))};
  });
}
