import React from 'react';

export function guidanceText(entries) {
  if (!Array.isArray(entries)) return 'Current operating instructions could not be loaded. Check the FHB operations playbook.\n\n';
  if (!entries.length) return '';
  return 'Current operating instructions\n' + entries.map(entry => '• ' + entry.instruction).join('\n') + '\n\n';
}

export default function CurrentInstructions({entries}) {
  if (Array.isArray(entries) && !entries.length) return null;
  return <aside aria-label="Current operating instructions" className="my-4 rounded-lg border border-border bg-muted/50 p-4 text-sm">
    <h2 className="mb-2 font-semibold">Current operating instructions</h2>
    {entries ? <ul className="list-disc space-y-1 pl-5">{entries.map(entry =>
      <li key={entry.source}>{entry.instruction} <a className="underline" href={entry.source} target="_blank" rel="noreferrer">Reviewed passage</a></li>
    )}</ul> : <p>Open the FHB operating playbook to check the current instruction. The source review is unavailable.</p>}
  </aside>;
}
