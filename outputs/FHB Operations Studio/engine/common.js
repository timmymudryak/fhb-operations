const data = $input.first().json.packet;
const lines = [];
const value = s => String(s ?? '').replace(/[\r\n]+/g, ' ').replace(/[\\|\[\]*_`<>#]/g, '\\$&').trim();
const currency = n => (n / 100).toLocaleString('en-US', {style:'currency', currency:'USD'});
const pt = iso => iso ? new Date(iso).toLocaleString('en-US', {timeZone:'America/Los_Angeles',month:'short',day:'numeric',year:'numeric',hour:'numeric',minute:'2-digit'}) + ' PT' : 'Undated';
const leo = (id, label) => id ? '[' + value(label || 'Open in Leo') + '](https://leo.sm3marketing.com/leads/' + encodeURIComponent(id) + ')' : value(label || 'No linked deal');
const line = s => lines.push(s);
const title = s => lines.push('', '## ' + s, '');
function table(headers, rows) {
  if (!rows.length) { line('No matching records in this input.'); return; }
  lines.push('| '+headers.join(' | ')+' |', '| '+headers.map(()=>'---').join(' | ')+' |');
  for (const row of rows) lines.push('| '+row.join(' | ')+' |');
}
function finish(name, source) {
  const body = ['# '+name, '',source,'',...lines,'','[[Operations desk]]'].join('\n');
  return [{json:{batch:data.batch,title:name,markdown:'<!-- fhb-generated '+data.batch+' -->\n'+body+'\n'}}];
}
