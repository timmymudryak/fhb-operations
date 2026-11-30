const source = data.portfolio;
if (!source || source.schema !== 1 || !source.leads || !source.contacts) {
  throw new Error('Complete deal and contact captures are required.');
}
function profiles(part, kind) {
  if (part.kind !== kind || !Array.isArray(part.profiles) || !part.ended || !part.lastPages ||
      !Array.isArray(part.changedPerPass) || part.changedPerPass.at(-1) !== 0) {
    throw new Error('Incomplete ' + kind + ' census.');
  }
  const ids = new Set(part.profiles.map(row => row.id));
  if (ids.has(undefined) || ids.size !== part.profiles.length || !ids.size) {
    throw new Error('Missing or repeated profile IDs in ' + kind + '.');
  }
  return part.profiles;
}
function group(rows, get) {
  const groups = new Map();
  for (const row of rows) {
    const key = get(row) || 'Unspecified';
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
  }
  return [...groups].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
}
const count = (rows, check) => rows.filter(check).length;
const number = n => n.toLocaleString('en-US');
const deals = profiles(source.leads, 'leads');
const directory = profiles(source.contacts, 'contacts');
const current = deals.filter(row => !row.archived);
if (current.some(row => !row.roles || !row.marketing || !row.phone || !row.moneyFields)) {
  throw new Error('An on-board deal has no individual profile evidence.');
}
const roles = ['acquisitions', 'dispositions', 'transaction_coordinator', 'underwriter'];
const byBoard = group(current, row => row.board);
const none = row => roles.every(role => !row.roles[role]);
const phones = row => row.phones.count > 0;
const hidden = row => !row.listPhone && phones(row);
const noMethod = row => !phones(row) && !row.email;
const noRole = count(current, none);
const withChannel = count(current, row => row.marketing.channel);
const withSource = count(current, row => row.marketing.source);
const withoutMethod = count(directory, noMethod);
line(number(current.length) + ' on-board deals and ' + number(directory.length) +
  ' dispositions contacts were checked individually. The lead list also returned ' + number(deals.length - current.length) + ' archived records.');
line('');
line('**Ownership.** ' + number(noRole) +
  ' on-board deals had no named acquisitions, dispositions, transaction coordinator or underwriting role. See the board breakdown before interpreting this as missing work.');
line('');
line('**Marketing.** ' + number(withChannel) + ' on-board records had a channel and ' + number(withSource) +
  ' had a detailed source. Leo records the method of entry separately.');
line('');
line('**Contact coverage.** ' + number(count(directory, hidden)) +
  ' contact profiles held a phone number absent from their list row. ' + number(withoutMethod) +
  ' profiles had neither a saved phone nor an email. The presence of a contact method does not establish permission to use it.');

title('Ownership by board');
table(['Board','Deals','Acquisitions','Dispositions','TC','Underwriter','None of these roles'],
  byBoard.map(([board, rows]) => [value(board), number(rows.length), ...roles.map(role => number(count(rows, row => row.roles[role]))), number(count(rows, none))]));
line('Each role column counts properties. The same person may fill several roles on the same property. A parked or closed file can retain a historical assignment.');

const workBoards = new Set(['Active Leads','Offer Follow-Up','Under Contract']);
const working = current.filter(row => workBoards.has(row.board));
const people = new Map((source.roster || []).map(user => [user.id, user.name]));
const workload = new Map();
for (const row of working) {
  for (const role of roles) {
    const id = row.roles[role];
    if (!id) continue;
    if (!workload.has(id)) workload.set(id, new Map());
    const assignments = workload.get(id);
    assignments.set(role, (assignments.get(role) || 0) + 1);
  }
}
title('Current role holders on Active Leads, Offer Follow-Up and Under Contract');
table(['Person on file','Acquisitions','Dispositions','TC','Underwriting'],
  [...workload].sort(([a], [b]) => (people.get(a)||a).localeCompare(people.get(b)||b)).map(([id, counts]) =>
    [value(people.get(id) || ('Other recorded user ' + id.slice(0,8))), ...roles.map(role => number(counts.get(role) || 0))]));
line('The table uses the person assigned in Leo at the read time. An individual decision for Tim or Cris has its own dated source in [[Signed deal handoff report]].');

title('Intake and underwriting evidence');
table(['Board','Channel','Vendor','Detailed source','Click ID or tracking tag','Offer amount entered','Offer dated','Comps present','Contract date entered'],
  byBoard.map(([board, rows]) => [value(board), ...['channel','vendor','source'].map(k => number(count(rows, r => r.marketing[k]))),
    number(count(rows, r => r.tracking.length)), number(count(rows, r => r.moneyFields.includes('offer_amount'))),
    number(count(rows, r => r.offerDate)), number(count(rows, r => r.hasComps)), number(count(rows, r => r.contractDate))]));
line('Amounts include recorded zero values. A recorded offer amount does not establish delivery, a contract date does not establish execution, and a comparison on file does not establish approval.');

title('Recorded marketing sources');
table(['Channel','Vendor','Detailed source','On-board deals'], group(current,
  r => JSON.stringify([r.marketing.channel || 'Unspecified', r.marketing.vendor || 'Unspecified', r.marketing.source || 'Unspecified']))
  .map(([fields, rows]) => [...JSON.parse(fields).map(value), number(rows.length)]));
line('Entry methods across the same files were ' + group(current, r => r.entryMethod).map(([name, rows]) =>
  value(name) + ' ' + number(rows.length)).join(', ') + '. [[Business inventory]] provides the funded-file evidence and the recent PPC inquiry matching window.');

title('Dispositions directory');
table(['Kind','Profiles','Phone on profile','Email on profile','Phone or email','Neither','Phone omitted on list'],
  group(directory, r => r.kind).map(([kind, rows]) => [value(kind), number(rows.length), number(count(rows, phones)),
    number(count(rows, r => r.email)), number(count(rows, r => !noMethod(r))),
    number(count(rows, noMethod)), number(count(rows, hidden))]));
line('A seller’s contact record is attached to the deal. This directory contains the people tracked on the dispositions side. Phone coverage uses saved numbers from the individual profiles.');

title('What each read covered');
line('The full deal list and contact list were checked again after reading the individual profiles. The final changed-since pass returned zero records in both collections. These sources have separate read windows.');
table(['Source','Started (Pacific)','Finished (Pacific)','Final list pages'], [
  ['Leo deal profiles', pt(source.leads.started), pt(source.leads.ended), String(source.leads.lastPages)],
  ['Leo dispositions contacts', pt(source.contacts.started), pt(source.contacts.ended), String(source.contacts.lastPages)]
]);
line('Source time is the time of the census. Sending, consent, recent reachability, performance credit and actual owner decisions require their own evidence.');
return finish('Leo portfolio inventory', 'Saved Leo profile inventory. [[Business inventory]] · [[Business inventory map]]');
