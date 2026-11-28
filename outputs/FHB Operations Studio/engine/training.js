const {program, records} = data;
const definitions = new Map(program.tasks.map(task => [task.id, task]));
const stages = new Map(program.stages.map(stage => [stage.id, stage]));
const quizzes = new Set(program.quizTaskIds);
const people = new Map(records.User.filter(person => !person.status_pending_deletion).map(person => [person.id, person]));
const byStage = task => stages.get(task.stage)?.order ?? Number.MAX_SAFE_INTEGER;
const compare = (a,b) => byStage(a)-byStage(b) || a.order-b.order || a.id.localeCompare(b.id);
const required = program.tasks.filter(task => task.required).sort(compare);
const approvedScript = records.ScriptSelection.some(row => row.script_doc_id === '6ac5811db0fc1ffcd3f1d78b' && row.approved_variant);
const enrollments = records.RepOnboarding.filter(row => !row.legacy_onboarding && row.program_status !== 'Post-Program');
const enrollmentIds = new Set(records.RepOnboarding.map(row => row.id));

line('Current path from the independent Nucleus. Original import '+pt(data.sourceImport)+'. Latest local training edit '+(data.lastEdit ? pt(data.lastEdit) : 'none recorded')+'.');
line('Each row links to the rep’s assignment. A submitted exercise stays with its manager until the manager records the outcome.');
for (const enrollment of enrollments) {
  const rep = people.get(enrollment.rep_id);
  const manager = people.get(enrollment.manager_id);
  const repName = enrollment.rep_name || rep?.full_name || 'Unidentified rep';
  const path = data.origin+'/onboarding?rep='+encodeURIComponent(enrollment.id);
  title(value(repName));
  if (!rep || !manager) {
    line('**Roster check** '+(!rep ? 'Match the enrollment to an eligible joined rep.' : 'Assign an eligible joined manager in Nucleus.')+' [Open training record]('+path+')');
    if (!rep) continue;
  }
  const tasks = records.OnboardingAssignment.filter(row => row.rep_onboarding_id === enrollment.id && row.rep_id === enrollment.rep_id);
  const passed = new Set(records.QuizAttempt.filter(row => row.rep_id === enrollment.rep_id && row.passed === true).map(row => row.task_id));
  const grouped = new Map();
  for (const row of tasks) {
    const group=grouped.get(row.task_id)||[];
    group.push(row);
    grouped.set(row.task_id,group);
  }
  const complete = id => grouped.get(id)?.length === 1 && grouped.get(id)[0].status === 'Reviewed' && (!quizzes.has(id) || passed.has(id));
  const links = task => '['+value(task.task_title)+']('+path+'&assignment='+encodeURIComponent(task.id)+')';
  const requiredDone = required.filter(task => complete(task.id)).length;
  line('**Assigned manager** '+value(manager?.full_name || 'Unassigned')+' · **Current required curriculum** '+requiredDone+' of '+required.length+' complete.');
  const unknown = tasks.filter(task => !definitions.has(task.task_id));
  const duplicate = [...grouped.entries()].filter(([,rows]) => rows.length > 1);
  const missing = required.filter(task => !grouped.has(task.id));
  if (duplicate.length) line('**Record reconciliation** Duplicate assignments for '+duplicate.map(([id])=>value(definitions.get(id)?.title || id)).join(', ')+'. The manager must resolve which record carries the evidence.');
  if (missing.length) line('**Missing assignments** '+missing.map(task=>value(task.title)).join(', ')+'. The manager should restore the missing current assignments before relying on the completion count.');
  if (enrollment.program_version !== program.version) line('**Program version check** The enrollment names '+value(enrollment.program_version || 'no version')+' and the current published curriculum is '+value(program.version)+'. Verify the correct path before approving advancement.');
  const ready = [], held = [], optional = [];
  for (const task of program.tasks.toSorted(compare)) {
    const rows = grouped.get(task.id);
    if (!rows || rows.length !== 1 || complete(task.id)) continue;
    const a = rows[0];
    const prior = [...(task.prerequisites || []), ...required.filter(other => byStage(other)<byStage(task)).map(other=>other.id)];
    const first = prior.find(id=>!complete(id));
    if (first) { held.push([task.id,first]); continue; }
    let owner = a.responsible_person === 'manager' ? manager?.full_name : repName;
    let next;
    if (a.status === 'Blocked') {
      owner = manager?.full_name;
      next = 'Review the recorded blocker with the rep and record who can clear it.';
    } else if (a.status === 'Needs Practice') {
      owner = repName;
      next = 'Complete the manager’s assigned practice and resubmit the evidence.';
    } else if (quizzes.has(task.id) && !passed.has(task.id)) {
      owner = repName;
      next = 'Pass this assignment’s knowledge check. A passing attempt is required for the next stage.';
    } else if (a.task_id === 'chk-live-calling-approval' && !approvedScript) {
      owner = manager?.full_name;
      next = 'Select the approved inbound script version, then review the live-calling checkpoint.';
    } else if (a.status === 'Submitted' || a.completion_type === 'assessment') {
      owner = manager?.full_name;
      next = a.status === 'Submitted' ? 'Review the submitted evidence and record approval or the next practice exercise.' : 'Assess the rep against the checkpoint and record the outcome.';
    } else if (a.completion_type === 'submit') {
      owner = repName;
      next = 'Submit the requested work and its evidence for manager review.';
    } else {
      next = 'Complete the exercise and record completion on the assignment.';
    }
    const row=[value(owner || 'Administrator to assign'),links(a),next,value(a.status)];
    (task.required ? ready : optional).push(row);
  }
  if (ready.length) {
    line('');line('**Ready now**');line('');
    table(['Owner','Assignment','Next step','Recorded status'],ready);
  } else if (requiredDone===required.length) line('All current required assignments have completion evidence.');
  else line('No current required assignment can advance from this evidence. Review the missing records or blockers above.');
  if (held.length) {
    const blockers=new Map();
    for (const [id,first] of held) if (definitions.get(id)?.required) blockers.set(first,(blockers.get(first)||0)+1);
    for (const [id,count] of blockers) line('- '+count+' later required '+(count===1?'assignment waits':'assignments wait')+' first on '+value(definitions.get(id)?.title || id)+'.');
  }
  if (optional.length) {
    line('');line('**Optional work available**');line('');
    table(['Owner','Assignment','Next step','Recorded status'],optional);
  }
  if (unknown.length) {
    const oldBlocked=unknown.filter(a=>a.status==='Blocked');
    line('');line('**Earlier program** '+unknown.length+' preserved assignments fall outside the current curriculum. '+oldBlocked.length+' carry a blocked status.');
    if(oldBlocked.length)line(oldBlocked.map(links).join(' · '));
  }
}
if(!enrollments.length)line('No current onboarding enrollments in the source.');
const archived=records.RepOnboarding.length-enrollments.length;
const unmatched=records.OnboardingAssignment.filter(a=>!enrollmentIds.has(a.rep_onboarding_id)).length;
line('');line('**Coverage** '+enrollments.length+' current enrollment(s), '+archived+' historical or post-program, '+records.OnboardingAssignment.length+' assignments, '+records.QuizAttempt.length+' knowledge-check attempts, '+unmatched+' assignments without a matching enrollment.');
return finish('Training handoffs','Read '+pt(data.prepared)+' · [Open training in Nucleus]('+data.origin+'/onboarding)');
