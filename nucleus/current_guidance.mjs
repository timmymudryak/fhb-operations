import {cpSync,readFileSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';

function edits(file, replacements) {
  let source = readFileSync(file,'utf8');
  for (const [before,after] of replacements) {
    if (!source.includes(before)) throw Error('The original '+file.split('/').pop()+' changed at '+before.slice(0,55));
    source = source.replace(before,after);
  }
  writeFileSync(file,source);
}

export function currentGuidance(base,app,home,serverDir=join(home,'server')) {
  const directory = join(app,'src');
  cpSync(join(base,'front/RepAccess.jsx'),join(directory,'pages/RepAccess.jsx'));
  cpSync(join(base,'../vault/FHB Operations/Playbooks/Rep setup and access verification.md'),join(directory,'pages/RepAccess.md'));
  edits(join(directory,'App.jsx'),[
    ["import Onboarding from '@/pages/Onboarding';","import Onboarding from '@/pages/Onboarding';\nimport RepAccess from '@/pages/RepAccess';"],
    ['<Route path="/onboarding"','<Route path="/onboarding/rep-access" element={<RepAccess />} />\n          <Route path="/onboarding"']
  ]);
  cpSync(join(base,'front/CurrentInstructions.jsx'), join(directory,'components/CurrentInstructions.jsx'));
  cpSync(join(base,'front/ProcedureSources.jsx'),join(directory,'components/ProcedureSources.jsx'));
  const imports = "import CurrentInstructions, {guidanceText} from '@/components/CurrentInstructions';\nimport ProcedureSources from '@/components/ProcedureSources';\nimport {api} from '@/api/base44Client';\n";
  edits(join(directory,'pages/DocumentView.jsx'),[
    ['import { useEffect',imports+'import { useEffect'],
    ['const [doc, setDoc]','const [currentGuidance, setCurrentGuidance] = useState([]);\n  const [doc, setDoc]'],
    ['    ]).then(([d, s, secs]) => {', "      api('/local/document-guidance?id='+encodeURIComponent(id),{},'GET').catch(()=>null),\n    ]).then(([d, s, secs, guidance]) => {"],
    ['      setDoc(d);','      setDoc(d);\n      setCurrentGuidance(guidance);'],
    ['    let text = doc.title','    let text = guidanceText(currentGuidance) + doc.title'],
    ['        <DocHeader doc={doc} reviewDue={reviewDue} />','        <DocHeader doc={doc} reviewDue={reviewDue} />\n        <CurrentInstructions entries={currentGuidance} />\n        {access.isAdmin&&<ProcedureSources record={doc.id}/>}'],
    ['      <CallScriptReader\n','      <CallScriptReader\n        sourceCopies={access.isAdmin?<ProcedureSources record={doc.id}/>:null}\n        currentGuidance={currentGuidance}\n']
  ]);
  edits(join(directory,'components/callscript/CallScriptReader.jsx'),[
    ['export default function CallScriptReader({',"import CurrentInstructions from '@/components/CurrentInstructions';\n\nexport default function CallScriptReader({currentGuidance,sourceCopies,"],
    ['        <CallScriptNav','        <CurrentInstructions entries={currentGuidance} />\n        {sourceCopies}\n        <CallScriptNav']
  ]);
  const rules = JSON.parse(readFileSync(join(base,'../sources/sop-passage-review.json'),'utf8'));
  const guidance={};
  for (const row of rules) {
    const entries=guidance[row.id] ||= [];
    const source='https://github.com/timmymudryak/fhb-operations/blob/main/sources/nucleus/'+encodeURIComponent(row.id)+'.md#L'+row.lines[0];
    if (!entries.some(entry => entry.instruction === row.handling)) entries.push({instruction:row.handling,source});
  }
  writeFileSync(join(serverDir,'current-guidance.json'), JSON.stringify(guidance));
  const account='Grant the rep approved access to Leo, Slack and Nucleus. Verify the rep can open the assigned lead pool, call and text in Leo, locate signing and post-contract records, and open training resources.';
  const access='Test the rep’s approved Leo, Slack and Nucleus access. Check Leo tasks, calls, messages and signing records. Confirm the rep can open assigned recordings and resources. Submit the result for manager review.';
  const revisions = {'mgr-accounts':account,'chk-access-test':access};
  writeFileSync(join(directory,'lib/currentTrainingInstructions.js'),'export default '+JSON.stringify(revisions,null,2)+';\n');
  edits(join(directory,'components/onboarding/TaskItem.jsx'),[
    ['export function TaskItem(', "import currentInstructions from '@/lib/currentTrainingInstructions';\n\nexport function TaskItem("],
    ['  function renderAction() {','  const instructions=currentInstructions[assignment.task_id] || assignment.instructions;\n  function renderAction() {'],
    ['{assignment.instructions && <p','{instructions && <p'],
    ['{assignment.instructions}</p>','{instructions}</p>']
    ,['to={TASK_TO_SECTION[assignment.task_id] ?', 'to={assignment.resource_doc_id === "6ac427a1e21111fccad6866c" ? "/onboarding/rep-access" : TASK_TO_SECTION[assignment.task_id] ?']
    ,['{TASK_TO_SECTION[assignment.task_id] ? "Read in Bible"', '{assignment.resource_doc_id === "6ac427a1e21111fccad6866c" ? "Rep setup and access verification" : TASK_TO_SECTION[assignment.task_id] ? "Read in Bible"']
  ]);
  edits(join(directory,'lib/selfReviewQuestions.js'),[
    ['How comfortable are you with the PandaDoc contract process?', 'How comfortable are you preparing and tracking a contract in Leo?']
  ]);
  edits(join(directory,'lib/navigation.js'),[
    ['label: "Monday Performance"','label: "Channel Performance"'],
    ['title: "Monday Performance"','title: "Channel Performance"']
  ]);
}
