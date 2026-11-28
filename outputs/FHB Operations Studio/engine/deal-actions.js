// All business decisions are dated, property-specific records from the private evidence package.
function signedActions(cohort) {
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
  const rows = cohort.map(d => {
    const review = d.actionReview, check = d.evidenceCheck;
    const changed = (check?.complete && review) ? Object.keys(labels).filter(k => check.feeds?.[k]?.sha256 !== review.feeds?.[k]?.sha256) : [];
    const valid = !!(review && check?.complete && check.schema === review.schema && check.fingerprint === review.fingerprint && !changed.length);
    return {d, review, changed, valid};
  });
  const n = route => rows.filter(r => r.valid && (r.review.route === route || (r.review.additional || []).some(a=>a.route===route))).length;
  const open = rows.filter(r => !r.valid).length;
  title('Signed files with only a generic reminder');
  line('Generic-reminder review: '+rows.length+' files · '+n('Tim decision')+' Tim decision · '+n('Cris intervention')+' Cris intervention · '+n('Prepare for decision')+' preparing terms · '+open+' needing evidence review.');
  line('The person doing routine coordination can also be the assigned transaction coordinator. An owner intervention is a separate decision or unresolved blocker. Checkpoint times below are operational follow-ups unless the source states a contractual deadline.');
  for (const route of ['Tim decision','Cris intervention']) {
    const actions = [];
    for (const {d,review,valid} of rows) {
      if (!valid) continue;
      for (const action of [review, ...(review.additional || [])]) {
        if (action.route === route) actions.push([leo(d.id,d.address),value(action.owner),value(action.action),value(action.checkpoint)]);
      }
    }
    if (actions.length) {
      title(route === 'Tim decision' ? 'Tim’s decision queue' : 'Cris’s intervention queue');
      table(['File','Owner','What to do','When'],actions);
    }
  }
  const labelsInOrder = ['Tim decision','Cris intervention','Prepare for decision','Waiting on third party','Scheduled checkpoint','Routine execution','Evidence review'];
  for (const route of labelsInOrder) {
    const group = rows.filter(r => r.valid ? r.review.route === route : route === 'Evidence review');
    if (!group.length) continue;
    title(route);
    for (const {d,review,changed,valid} of group) {
      line('### '+leo(d.id,d.address));
      if (!valid) {
        const owner = d.tc || d.dispo || 'Unassigned';
        line('**Review owner** '+value(owner)+'.');
        const first = Object.keys(nextRead).find(k => changed.includes(k));
        line('**Next action** '+(first ? nextRead[first] : 'Check the current deal evidence, assign the next action and record its proof and checkpoint.'));
        line('**Reason** '+(!d.evidenceCheck?.complete ? 'The current evidence read is incomplete or unavailable.' : !review ? 'This property has entered the generic-reminder queue without an evidence-backed review.' : 'Evidence changed in '+value(changed.map(k=>labels[k]).join(', ') || 'the source definition')+'.'));
        if (review) line('**Last reviewed action, pending recheck** '+value(review.action)+' ('+pt(review.reviewed_at)+').');
      } else {
        line('**Accountable** '+value(review.owner)+' · **Waiting on** '+value(review.waiting_on)+'.');
        line('**Next action** '+value(review.action));
        line('**Checkpoint** '+value(review.checkpoint));
        line('**Completion evidence** '+value(review.proof));
        for (const a of review.additional || []) {
          line('**Additional decision for '+value(a.owner)+'** '+value(a.action));
          line('**Decision checkpoint and proof** '+value(a.checkpoint)+' · '+value(a.proof));
        }
        line('**When an owner steps in** '+value(review.escalation));
        line('**Basis** '+value(review.basis));
        const refs = review.references.map(r => value(r.type)+' '+value(r.at)+' · '+value(r.id)).join(' / ');
        line('**Source records** '+refs+'. Reviewed '+pt(review.reviewed_at)+'.');
      }
      line('');
    }
  }
}
