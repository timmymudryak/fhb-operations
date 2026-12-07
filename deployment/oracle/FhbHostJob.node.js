const { execFile } = require('node:child_process');
const { promisify } = require('node:util');
const path = require('node:path');

const run = promisify(execFile);

class FhbHostJob {
  description = {
    displayName: 'FHB host job', name: 'fhbHostJob', group: ['transform'], version: 1,
    description: 'Run a fixed FHB operation on the restored host',
    defaults: { name: 'FHB host job' }, inputs: ['main'], outputs: ['main'],
    properties: [{
      displayName: 'Operation', name: 'operation', type: 'options', default: 'signed',
      options: [
        { name: 'Check signed files', value: 'signed' },
        { name: 'Reconcile the nightly Slack portfolio', value: 'portfolio' },
        { name: 'Read daily Leo field evidence', value: 'evidence' },
        { name: 'Back up company operations', value: 'backup' },
        { name: 'Check owner handoffs and deliver Slack updates', value: 'handoffs' },
      ],
    }],
  };

  async execute() {
    const operation = this.getNodeParameter('operation', 0);
    if (!['signed', 'backup', 'handoffs', 'evidence', 'portfolio'].includes(operation)) throw new Error('Unknown FHB operation');
    try {
      let args;
      if (operation === 'portfolio') {
        if (this.getWorkflow().id !== 'FHBOCIPortfolio1' || this.getMode() !== 'trigger') throw new Error('Expected nightly workflow clock');
        args = [path.join(__dirname, 'nightly_portfolio.py'), this.getMode(), String(this.getExecutionId())];
      } else if (operation === 'evidence') {
        if (this.getWorkflow().id !== 'FHBOCIEvidence01') throw new Error('Unexpected workflow');
        args = [path.join(__dirname, 'daily_evidence.py'), this.getMode(), String(this.getExecutionId())];
      } else if (operation === 'handoffs') {
        args = [path.join(__dirname, 'operations_dm.py')];
      } else {
        args = [path.join(__dirname, 'job.py'), operation];
      }
      const { stdout } = await run('python3', ['-B', ...args], {
        maxBuffer: 8192,
      });
      return [[{ json: JSON.parse(stdout) }]];
    } catch {
      throw new Error('FHB host job failed. Check the private host log for this operation.');
    }
  }
}
module.exports = { FhbHostJob };
