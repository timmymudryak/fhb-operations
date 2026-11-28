const { test } = require('node:test');
const assert = require('node:assert/strict');
const workflow = require('./Team Onboarding.n8n.json');

const input = workflow.nodes.find(node => node.name === 'Example hires');
const settings = JSON.parse(input.parameters.jsonOutput);
const draft = workflow.nodes.find(node => node.name === 'Draft onboarding tasks');
const makeTasks = new Function('$input', draft.parameters.jsCode);

function run(hires) {
  return makeTasks({ first: () => ({ json: { hires } }) }).map(item => item.json);
}

test('drafts the five outstanding tasks for the two example hires', () => {
  const rows = run(settings.hires);
  assert.equal(rows.length, 5);
  assert.deepEqual(rows.map(row => row.due), [
    '2026-12-04', '2026-12-07', '2026-12-07', '2026-12-09', '2026-12-09'
  ]);
  assert.deepEqual(rows.filter(row => !row.owner), [{
    hire: 'Sample hire B', task: 'Walk through the operations playbook',
    owner: null, due: '2026-12-07', status: 'Choose an owner'
  }]);
});

test('skips completed steps and keeps the provided owners', () => {
  assert.deepEqual(run([{ ...settings.hires[0], completedSteps: ['access', 'practice'] }]), [{
    hire: 'Sample hire A', task: 'Walk through the operations playbook',
    owner: 'Morgan', due: '2026-12-07', status: 'Ready to assign'
  }]);
});
