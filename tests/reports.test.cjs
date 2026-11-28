const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

function render(key, packet) {
  const file = path.join(__dirname, '..', 'n8n', key + '.json');
  const workflow = JSON.parse(fs.readFileSync(file, 'utf8'));
  const node = workflow.nodes.find(step => step.name === 'Build the report');
  const run = new Function('$input', node.parameters.jsCode);
  return run({first: () => ({json: {packet}})})[0].json.markdown;
}
const when = '2026-11-27T20:00:00Z';
function task(id, extra = {}) {
  return {id, lead_id: 'case-' + id, title: 'Check evidence ' + id, owners: ['Sample rep'], due_at: '2026-11-26T19:00:00Z', address: 'Sample ' + id, ...extra};
}
function reviewed(t, bucket, extra = {}) {
  return {lead_id: t.lead_id, bucket, title: 'Reviewed ' + t.id, action: 'Confirm evidence ' + t.id, condition: 'Ask only on changed terms', tasks: [t], ...extra};
}
function pack(tasks, cases) {
  return {batch:'demo', prepared:when, captured:when, tasks, taskReview:{at:'2026-11-26T20:00:00Z',cases}};
}

test('keeps owner decisions and seller holds distinct from routine overdue tasks', () => {
  const a=task('a'), b=task('b'), c=task('c'), fresh=task('new');
  const out=render('tasks',pack([a,b,c,fresh],[reviewed(a,'Cris'),reviewed(b,'Hold'),reviewed(c,'Rep queue')]));
  assert.match(out,/3 of 4 currently overdue/);
  const decisions=out.split('Which overdue items need Tim or Cris?')[1].split('## Holds recorded')[0];
  assert.match(decisions,/Confirm evidence a/);assert.doesNotMatch(decisions,/Confirm evidence b|Confirm evidence c/);
  const holds=out.split('## Holds recorded')[1].split('## Overdue tasks outside')[0];
  assert.match(holds,/Confirm evidence b/);assert.doesNotMatch(holds,/Confirm evidence a/);
  const unreviewed=out.split('## Overdue tasks outside')[1].split('## Owner or deadline')[0];
  assert.match(unreviewed,/Sample new/);assert.doesNotMatch(unreviewed,/Sample a/);
});

test('retired, reassigned, renamed, newly dated and future tasks never inherit the old owner decision', () => {
  const t=task('sample');
  for (const modified of [[],[task('sample',{owners:['New owner']})],[task('sample',{title:'Different action'})],
    [task('sample',{due_at:'2026-11-25T19:00:00Z'})],[task('sample',{due_at:'2026-11-29T12:00:00Z'})],
    [task('sample',{lead_id:'another-case'})],[task('unrelated',{lead_id:t.lead_id})]]) {
    const out=render('tasks',pack(modified,[reviewed(t,'Tim')]));
    assert.match(out,/No matched task carried a Tim or Cris escalation/);
    assert.doesNotMatch(out,/Confirm evidence sample/);
  }
});

test('owner order and equivalent offsets preserve a match; old captures work without review data', () => {
  const t=task('shared',{owners:['Team A','Team B']});
  const current={...t,owners:['Team B','Team A'],due_at:'2026-11-26T11:00:00-08:00'};
  assert.match(render('tasks',pack([current],[reviewed(t,'Tim')])),/1 of 1 currently overdue/);
  const p=pack([t],[]);delete p.taskReview;
  assert.match(render('tasks',p),/no dated case review/);
});
