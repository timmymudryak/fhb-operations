import {useEffect,useState} from 'react';
import {unpack} from './location-report.mjs';

const empty=Object.freeze({metrics:[],conversions:[],entries:[],changes:[],settings:{},zeroDays:[],unknownDays:[],
  range:{start:'',end:''},prevRange:{start:'',end:''}});
export function useLocations(period,role,end) {
  const [revision,setRevision]=useState(0);
  const [state,setState]=useState(null);
  const key=[period,role,end,revision].join('|');
  useEffect(()=>{
    const controller=new AbortController();
    async function read(){
      try {
        const url='/local/locations?days='+parseInt(period,10)+'&end='+end;
        const response=await fetch(url,{credentials:'same-origin',signal:controller.signal});
        const report=await response.json();
        if(!response.ok)throw new Error(report.error || 'The Locations report could not be read.');
        for(const name of ['metrics','conversions','entries','changes'])report[name]=unpack(report[name]);
        if(!controller.signal.aborted)setState({key,report});
      } catch(e){
        if(!controller.signal.aborted)setState({key,error:e.message});
      }
    }
    read();
    return ()=>controller.abort();
  },[key,end,period]);
  return {report:state?.key===key && state.report || empty,ready:state?.key===key && !!state.report,
    error:state?.key===key && state.error,reload:()=>setRevision(n=>n+1)};
}
