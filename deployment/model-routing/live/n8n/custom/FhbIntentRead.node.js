'use strict';
const {execFile}=require('node:child_process');
const run=require('node:util').promisify(execFile);
const path=require('node:path');

class FhbIntentRead {
  description={
    displayName:'FHB isolated intent check',name:'fhbIntentRead',group:['transform'],version:1,
    description:'Route seven deidentified requests without calling any external system',
    defaults:{name:'FHB isolated intent check'},inputs:['main'],outputs:['main'],properties:[]
  };
  async execute(){
    const workflow=this.getWorkflow().id;
    if(workflow!=='FHBIsoIntent002'||this.getMode()!=='cli'||this.getInputData().length!==1)
      throw new Error('Isolated CLI only');
    const {stdout}=await run('/usr/bin/python3',['-IsB',path.join(__dirname,'offline.py')],{
      env:{LANG:'C.UTF-8',PATH:'/usr/bin:/bin'},timeout:8000,maxBuffer:32768});
    const rows=JSON.parse(stdout);
    if(!Array.isArray(rows)||rows.length!==7||rows.some(r=>r.provider_calls!==0||r.cost_usd!==0||r.business_writes!==0))
      throw new Error('Invalid offline routing receipt');
    return [rows.map(row=>({json:{workflow,execution:String(this.getExecutionId()),mode:this.getMode(),...row}}))];
  }
}
module.exports={FhbIntentRead};
