import {existsSync,readFileSync} from 'node:fs';
import {spawn} from 'node:child_process';
import {join} from 'node:path';

export function signedSchedule(env=process.env){
  const script=env.FHB_NUCLEUS_SIGNED_ENGINE&&join(env.FHB_NUCLEUS_SIGNED_ENGINE,'signed_schedule.py');
  const enabled=Boolean(script&&existsSync(script)&&env.FHB_NUCLEUS_SIGNED_HEALTH);
  let child=null,error=null;
  function state(){
    let receipt=null;
    if(enabled&&existsSync(env.FHB_NUCLEUS_SIGNED_HEALTH)){
      try{receipt=JSON.parse(readFileSync(env.FHB_NUCLEUS_SIGNED_HEALTH,'utf8'));}catch{error='The previous scheduler receipt could not be opened.';}
    }
    return {enabled,running:Boolean(child),error,receipt};
  }
  function run(force=false){
    if(!enabled||child)return state();
    const settings=Object.fromEntries(Object.entries(env).filter(([k])=>
      ['HOME','PATH','TMPDIR','USER','LOGNAME','LANG','LC_ALL','FHB_RUNTIME','FHB_EXCHANGE','FHB_VAULT','FHB_FOUNDATION','FHB_N8N_BINARY','FHB_LEO_READ_KEY_FILE'].includes(k)));
    child=spawn(env.FHB_NUCLEUS_PYTHON||'python3',['-B',script,...(force?['--now']:[])],{env:settings,stdio:'ignore'});
    error=null;
    child.once('error',()=>{error='The signed-deal runner could not start on this host.';});
    child.once('close',code=>{if(code!==0&&!error)error='The signed-deal runner needs attention on this host.';child=null;});
    return state();
  }
  const timer=enabled?setInterval(()=>run(false),60000):null;
  timer?.unref();
  if(enabled)setImmediate(()=>run(false));
  return {state,run,close:()=>{if(timer)clearInterval(timer);}};
}
