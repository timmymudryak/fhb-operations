import {existsSync,readFileSync} from 'node:fs';
import {execFile,spawn} from 'node:child_process';
import {join} from 'node:path';
import {HttpError} from './data.mjs';

export function signedSchedule(env=process.env){
  const script=env.FHB_NUCLEUS_SIGNED_ENGINE&&join(env.FHB_NUCLEUS_SIGNED_ENGINE,'signed_schedule.py');
  const enabled=Boolean(script&&existsSync(script)&&env.FHB_NUCLEUS_SIGNED_HEALTH);
  const operator=enabled&&join(env.FHB_NUCLEUS_SIGNED_ENGINE,'signed_operator.py');
  const settings=Object.fromEntries(Object.entries(env).filter(([k])=>
    ['HOME','PATH','TMPDIR','USER','LOGNAME','LANG','LC_ALL','FHB_RUNTIME','FHB_EXCHANGE','FHB_VAULT','FHB_FOUNDATION','FHB_N8N_BINARY','FHB_LEO_READ_KEY_FILE'].includes(k)));
  let child=null,error=null;
  function state(){
    let receipt=null;
    if(enabled&&existsSync(env.FHB_NUCLEUS_SIGNED_HEALTH)){
      try{receipt=JSON.parse(readFileSync(env.FHB_NUCLEUS_SIGNED_HEALTH,'utf8'));}catch{error='The previous scheduler receipt could not be opened.';}
    }
    return {enabled,running:Boolean(child),canReview:Boolean(operator&&existsSync(operator)),error,receipt};
  }
  function run(force=false){
    if(!enabled||child)return state();
    child=spawn(env.FHB_NUCLEUS_PYTHON||'python3',['-B',script,...(force?['--now']:[])],{env:settings,stdio:'ignore'});
    error=null;
    child.once('error',()=>{error='The signed-deal runner could not start on this host.';});
    child.once('close',code=>{if(code!==0&&!error)error='The signed-deal runner needs attention on this host.';child=null;});
    return state();
  }
  function review(message){
    if(!state().canReview)throw new HttpError(409,'The authorized review desk is available on the operations host.');
    return new Promise((resolve,reject)=>{
      const job=execFile(env.FHB_NUCLEUS_PYTHON||'python3',['-B',operator],{env:settings,timeout:240000,maxBuffer:8*1024*1024},(err,stdout)=>{
        if(err){reject(new HttpError(503,'The review runner was interrupted. Retry the same submission.'));return;}
        try{
          const result=JSON.parse(stdout);
          if(result.ok)resolve(result.data);
          else reject(new HttpError(409,result.error||'Refresh the case and try again.'));
        }catch{reject(new HttpError(503,'The review runner returned an unreadable receipt.'));}
      });
      job.stdin.on('error',()=>{});
      job.stdin.end(JSON.stringify(message));
    });
  }
  const timer=enabled?setInterval(()=>run(false),60000):null;
  timer?.unref();
  if(enabled)setImmediate(()=>run(false));
  return {state,run,review,close:()=>{if(timer)clearInterval(timer);}};
}
