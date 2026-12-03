const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

function result(key, packet) {
  const file = path.join(__dirname, '..', 'n8n', key + '.json');
  const workflow = JSON.parse(fs.readFileSync(file, 'utf8'));
  const node = workflow.nodes.find(step => step.name === 'Build the report');
  const run = new Function('$input', node.parameters.jsCode);
  return run({first: () => ({json: {packet}})})[0].json;
}
const render=(key,packet)=>result(key,packet).markdown;
const when = '2026-11-27T20:00:00Z';
test('signed case drafts require matched quotes and preserve outstanding owner instructions', () => {
  const workflow=JSON.parse(fs.readFileSync(path.join(__dirname,'..','n8n','signed-draft.json')));
  const gate=workflow.nodes.find(step=>step.name==='Check the quoted evidence');
  const check=new Function('$','$input',gate.parameters.jsCode);
  const source={label:'S1',id:'source-1',kind:'texts.body',when,text:'Please obtain the occupant’s written approval. […] No one has scheduled a visit.'};
  const packet={id:'sample',address:'Example property',batch:'test',sources:[source],immediate:true,
    earlier:{owner:'Case owner',action:'Keep the restriction in place.',additional:[{owner:'Second owner',action:'Verify the signature.'}]}};
  const draft={evidence:[{label:'S1',quote:'written approval.'}]};
  function renderDraft(value,finish='stop'){
    return check(()=>({first:()=>({json:{packet}})}),{first:()=>({json:{choices:[{finish_reason:finish,message:{content:JSON.stringify(value)}}]}})})[0].json.markdown;
  }
  assert.match(renderDraft(draft),/Source excerpts for review/);
  for(const bad of [{...draft,evidence:[]},{...draft,evidence:[{label:'S1',quote:'The occupant approved.'}]},
    {...draft,evidence:[{label:'S1',quote:'approval. […] No one'}]},{...draft,action:'Follow up with seller/agent'},{...draft,proof:''}]){
    const out=renderDraft(bad);
    assert.match(out,/Needs evidence review/);assert.doesNotMatch(out,/Source excerpts for review/);
    assert.match(out,/Verify the signature/);
  }
  assert.match(renderDraft(draft,'length'),/did not finish/);
});
test('reconciliation shows the dated evidence, intentional conversions and recorded exceptions', () => {
  const packet={batch:'example',prepared:when,checked:when,imported:when,driveAt:when,lineageAt:when,
    driveRows:5,trainingFiles:2,summary:{source_rows:21,fields:105,tables:2,missing_rows:0,additional_rows:1,
      different_rows:2,different_rows_with_local_history:1,verified_map_routes:3,credential_fields_separated:1,
      joined_accounts:3,source_invitations:4,roster_fields:18,unmatched_references:1},
    tables:[{name:'Document',export_rows:21,independent_rows:22,missing_count:0,rows_with_field_differences:2}],
    relationships:[{entity:'Snippet',field:'document_id',parent:'Document',unmatched:1,references:10}]};
  const report=render('sourceaudit',packet);
  assert.match(report,/19 of 21 original business records reconciled/);
  assert.match(report,/2 records with changed fields, including 1 with a recorded independent edit/);
  assert.match(report,/3 geography settings/);
  assert.match(report,/2 files matched the original manifest/);
  assert.match(report,/historical fragments/);
  packet['drive-procedures']={files:2,counts:{exact:2},extras:[],checked:when};
  packet['formatted-procedures']={matched:15,spans:16,files:2,embedded_files:1,checked:when};
  packet.adsDelivery={queue:{completed:4,failed:1,pending:2},partialDays:1,lastCompleted:when,latest:{day:'2026-11-26',performance:'unknown'},
    attention:[{receipt:'fixture-receipt',state:'failed',attempts:2,received:when}]};
  packet.geoPeriods={through:'2026-11-26',periods:[{days:30,from:'2026-10-28',performance:6532,conversions:70,changes:83}]};
  const sources=render('sourceaudit',packet);
  assert.match(sources,/6,532/);
  assert.match(sources,/most recent date with saved performance rows/);
  assert.match(sources,/4 stored deliveries · 2 pending · 1 rolled back · 1 incomplete/);
  assert.match(sources,/fixture-receipt/);
  assert.match(sources,/2026-11-26.*unknown/);
  assert.match(render('sourceaudit',{...packet,adsDelivery:{queue:{}}}),/no completed sender delivery/);
  assert.match(sources,/2 of 2 Markdown files/);
  assert.match(sources,/15 of 16 source passages/);
});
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

test('signed deal decisions require current matching evidence and generic tasks', () => {
  const feeds={texts:{sha256:'v1'}};
  const ref={type:'notes',id:'acceptance',at:when};
  const review={tim_opt_in:{...ref,quote:'I will take ownership of the JV.'},schema:1, fingerprint:'original',feeds,route:'Tim decision',owner:'Tim',waiting_on:'Agent',action:'Review the written JV',checkpoint:'Before signing',proof:'Decision in file',escalation:'Named signer',basis:'Tim personally took the JV',references:[ref],reviewed_at:when};
  const d={id:'a',address:'Practice file',parked:false,tc:'Cris',dispo:'Cris',stage:'In escrow',actionReview:review,evidenceCheck:{schema:1,complete:true,fingerprint:'original',feeds}};
  const base={batch:'demo',captured:when,reviewAt:when,deals:[d],tasks:[{id:'t',lead_id:'a',title:'Follow up with seller/agent'}]};
  assert.match(render('deals',base),/1 files · 1 Tim decision/);
  const old={...review,tim_opt_in:null};
  const legacy=JSON.parse(result('deals',{...base,deals:[{...d,actionReview:old}]}).ownerDesk).files[0];
  assert.equal(legacy.state,'Ownership review');
  assert.equal(legacy.actions.length,0);
  const outside={...review,route:'Waiting on third party',owner:'Seller',tim_opt_in:undefined,tim_visibility:'Documented access issue for optional review.'};
  const optional=JSON.parse(result('deals',{...base,deals:[{...d,tc:null,dispo:null,actionReview:outside}]}).ownerDesk).files[0];
  assert.equal(optional.welcomeCallOwner,'Cris Santos');
  assert.equal(optional.dispositionOwner,'Cris Santos');
  assert.equal(optional.actions[0].owner,'Seller');
  assert.equal(optional.timVisibility,outside.tim_visibility);
  const shared={...d,actionReview:{...review,additional:[{owner:'Cris',route:'Cris intervention',action:'Resolve the access hold',checkpoint:'Before the visit'}]}};
  const both=render('deals',{...base,deals:[shared]});
  const ownerDesk=JSON.parse(result('deals',{...base,deals:[shared]}).ownerDesk);
  assert.equal(ownerDesk.batch,base.batch);
  assert.equal(ownerDesk.files.length,1);
  assert.deepEqual(ownerDesk.files[0].actions.map(a=>a.owner),['Tim','Cris']);
  assert.match(both.split('## Tim’s decision queue')[1].split('## Cris’s intervention queue')[0],/Review the written JV/);
  assert.match(both.split('## Cris’s intervention queue')[1].split('## Tim decision')[0],/Resolve the access hold/);
  const due={...d,actionReview:{...review,priority:'immediate',review_after:'2026-11-27T19:00:00Z'}};
  const expired=result('deals',{...base,deals:[due]});
  assert.equal(JSON.parse(expired.ownerDesk).files[0].state,'Checkpoint due');
  assert.doesNotMatch(expired.markdown,/## Tim’s decision queue/);
  assert.doesNotMatch(expired.markdown,/^## Tim decision$/m);
  assert.match(expired.markdown,/^## Evidence review$/m);
  assert.match(expired.markdown,/Previously reported immediate concerns awaiting verification/);
  assert.match(expired.markdown,/\*\*Evidence review\*\* Operations desk/);
  assert.match(expired.markdown,/Look for Decision in file/);
  const bothDue=render('deals',{...base,deals:[{...due,actionReview:{...shared.actionReview,review_after:due.actionReview.review_after}}]});
  assert.match(bothDue,/Last reviewed action for Cris, pending recheck\*\* Resolve the access hold/);
  assert.doesNotMatch(bothDue,/^## (Tim decision|Cris intervention)$/m);
  assert.match(render('deals',{...base,deals:[due]}),/Checkpoints that need fresh confirmation/);
  assert.doesNotMatch(render('deals',{...base,captured:'2026-11-27T18:59:59Z',deals:[due]}),/Checkpoints that need fresh confirmation/);
  assert.match(render('deals',{...base,deals:[{...due,evidenceCheck:null}]}),/Previously reported immediate concerns awaiting verification/);
  const left=render('deals',{...base,deals:[],outsideDeals:[{...due,outside_signed_desk:true,stage:'Current stage',evidenceCheck:null}]});
  assert.match(left,/Generic-reminder review: 0 files/);
  assert.match(left,/Previously reviewed files whose status or tasks changed/);
  assert.match(left,/Previously reported immediate concerns awaiting verification/);
  assert.match(left,/Outside the signed transaction list/);
  for(const altered of [{...d,evidenceCheck:null},{...d,evidenceCheck:{...d.evidenceCheck,fingerprint:'later',feeds:{texts:{sha256:'v2'}}}},{...d,actionReview:null}]){
    const out=render('deals',{...base,deals:[altered]});
    assert.match(out,/1 needing evidence review/);assert.doesNotMatch(out,/## Tim decision/);
  }
  for(const packet of [{...base,deals:[{...d,parked:true}]},{...base,tasks:[]},{...base,tasks:[...base.tasks,{id:'t2',lead_id:'a',title:'Obtain written lender clearance'}]}]){
    assert.match(render('deals',packet),/Generic-reminder review: 0 files/);
  }
});

test('training hands an eligible submission to its manager and preserves a prior required knowledge check', () => {
  const program={version:'v1',stages:[{id:'first',order:0},{id:'next',order:1}],
    tasks:[{id:'read',title:'Learn the procedure',stage:'first',order:0,required:true,prerequisites:[]},
      {id:'submit',title:'Submit the exercise',stage:'next',order:0,required:true,prerequisites:['read']}],quizTaskIds:['read']};
  const enrollment={id:'path',rep_id:'rep',rep_name:'Practice rep',manager_id:'mgr',program_version:'v1'};
  const a=(id,status,kind)=>({id,rep_onboarding_id:'path',rep_id:'rep',task_id:id,task_title:program.tasks.find(t=>t.id===id).title,status,
    responsible_person:'rep',completion_type:kind});
  const records={User:[{id:'rep',full_name:'Practice rep'},{id:'mgr',full_name:'Practice manager'}],RepOnboarding:[enrollment],
    OnboardingAssignment:[a('read','Reviewed','read'),a('submit','Submitted','submit')],QuizAttempt:[],ScriptSelection:[]};
  const packet={batch:'test',prepared:when,sourceImport:when,origin:'http://127.0.0.1:5797',program,records};
  let result=render('training',packet);
  assert.match(result,/Practice rep \| \[Learn the procedure/);
  assert.match(result,/0 of 2 complete/);
  assert.doesNotMatch(result,/Review the submitted evidence/);
  records.QuizAttempt.push({rep_id:'rep',task_id:'read',passed:true});
  result=render('training',packet);
  assert.match(result,/Practice manager \| \[Submit the exercise/);
  assert.match(result,/Review the submitted evidence/);
  records.User[0].status_pending_deletion=true;
  assert.doesNotMatch(render('training',packet),/Review the submitted evidence/);
});

test('dated decision history survives release without returning a property to an owner queue',()=>{
  const file={id:'demo',address:'Practice file',events:[{at:when,kind:'Monitoring released',reason:'Filed closing evidence.',
    actions:[{owner:'Tim',route:'Tim decision',action:'Read the deed.',checkpoint:'Before signing',proof:'Signed copy'}],references:[]}]};
  const out=result('deals',{batch:'history',captured:when,reviewAt:when,deals:[],tasks:[],signedHistory:[file]});
  const published=JSON.parse(out.ownerDesk);
  assert.equal(published.files.length,0);
  assert.deepEqual(published.history,[file]);
  assert.match(out.markdown,/Decision history by property/);
  assert.match(out.markdown,/Reviewer identity was not recorded/);
  assert.match(out.markdown,/Filed closing evidence/);
});

test('portfolio uses individual profiles for contact methods and separates current roles from historic boards', () => {
  const base = {started:when, ended:when, lastPages:1, changedPerPass:[0]};
  const roles = {acquisitions:'alice',dispositions:null,transaction_coordinator:null,underwriter:null};
  const lead = {id:'01',board:'Active Leads',archived:false,roles,marketing:{channel:'Search',vendor:null,source:null},
    entryMethod:'manual',phone:{count:0},tracking:[],moneyFields:['offer_amount'],offerDate:null,contractDate:null,hasComps:false};
  const packet = {batch:'example',portfolio:{schema:1,roster:[{id:'alice',name:'Alice Example'}],
    leads:{...base,kind:'leads',profiles:[lead,{...lead,id:'02',archived:true}]},
    contacts:{...base,kind:'contacts',profiles:[{id:'c1',kind:'realtor',phones:{count:1},email:false,listPhone:false},
      {id:'c2',kind:'realtor',phones:{count:0},email:false,listPhone:false}]}}};
  const report = render('portfolio',packet);
  assert.match(report,/1 on-board deals and 2 dispositions contacts/);
  assert.match(report,/1 contact profiles held a phone number absent from their list row/);
  assert.match(report,/1 profiles had neither a saved phone nor an email/);
  assert.match(report,/\| Alice Example \| 1 \| 0 \| 0 \| 0 \|/);
  assert.throws(() => render('portfolio',{...packet,portfolio:{...packet.portfolio,
    contacts:{...packet.portfolio.contacts,changedPerPass:[2]}}}),/Incomplete contacts census/);
});

test('an intake request for Tim stays optional until his exact current action is evidenced', () => {
  const item={link:'Example',owner:'Seller',action:'Confirm access',due:'2027-01-01',evidence:'Dated file',status:'open',decision:'Tim'};
  const output=render('handoffs',{batch:'demo',prepared:when,intake:[item]});
  assert.match(output,/Optional for Tim · 1/);
  assert.match(output,/Tim decision · 0/);
  assert.match(output,/Seller/);
  assert.match(render('handoffs',{batch:'demo',prepared:when,intake:[{...item,owner:'Tim',timAccepted:true}]}),/Tim decision · 1/);
});
