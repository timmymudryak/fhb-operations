import React,{useEffect,useState} from 'react';
import {api} from '@/api/base44Client';
import SignedReview from '@/components/SignedReview';

const time=value=>new Date(value).toLocaleString(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit',timeZoneName:'short'});
export default function SignedSchedule({onReport}){
  const [info,setInfo]=useState(null),[error,setError]=useState(''),[starting,setStarting]=useState(false);
  useEffect(()=>{
    let active=true;
    async function refresh(){
      try{
        const [status,report]=await Promise.all([api('/local/signed-schedule',{},'GET'),api('/local/operations?desk=signed',{},'GET')]);
        if(active){setInfo(status);onReport(previous=>previous?.run===report.run?previous:report);setError('');}
      }catch(err){if(active)setError(err.message);}
    }
    refresh();
    const timer=setInterval(refresh,20000);return ()=>{active=false;clearInterval(timer);};
  },[onReport]);
  async function check(){
    setStarting(true);
    try{setInfo(await api('/local/signed-schedule',{}));setError('');}
    catch(err){setError(err.message);}
    finally{setStarting(false);}
  }
  async function afterReview(){
    try{
      onReport(await api('/local/operations?desk=signed',{},'GET'));
      setInfo(await api('/local/signed-schedule',{},'GET'));
    }catch(err){setError(err.message);}
  }
  const r=info?.receipt;
  return <section aria-label="Live Leo checks" className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border p-4 text-sm">
    <div>{info?.enabled?<><p className="font-semibold">Live Leo checks</p>
      {r?.lastCapture&&<p>Last capture {time(r.lastCapture)}. {r.verified} of {r.monitored} files reviewed.</p>}
      {r?.nextCheck&&<p>Next check {time(r.nextCheck)}. {r.reason}.</p>}
      {info.running&&<p role="status">Checking Leo and running n8n…</p>}
      {r?.status==='Read failed'&&<p role="status">The latest source read failed. The last successful capture is shown.</p>}
      {r?.draftIssue&&<p role="status">{r.draftIssue}</p>}</>:info&&<p>This host displays the saved reports. The authorized Leo runner is available on the operations host.</p>}
      {(error||info?.error)&&<p role="status">{error||info.error}</p>}</div>
    {info?.enabled&&info.canRefresh&&<button disabled={starting||info.running} onClick={check} className="rounded border px-3 py-2">Check Leo now</button>}
    {info?.canReview&&info.canRefresh&&<div className="w-full"><SignedReview onSaved={afterReview}/></div>}
  </section>;
}
