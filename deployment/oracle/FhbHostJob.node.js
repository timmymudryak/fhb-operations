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
        { name: 'Back up company operations', value: 'backup' },
        { name: 'Check owner handoffs and deliver Slack updates', value: 'handoffs' },
      ],
    }],
  };

  async execute() {
    const operation = this.getNodeParameter('operation', 0);
    if (!['signed', 'backup', 'handoffs'].includes(operation)) throw new Error('Unknown FHB operation');
    try {
      const args = operation === 'handoffs' ? [path.join(__dirname, 'operations_dm.py')] : [path.join(__dirname, 'job.py'), operation];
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
