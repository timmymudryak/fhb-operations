'use strict';
// CLI-only staging node. Fixed policy and synthetic data. No commands or model names from input.
const {execFile}=require('node:child_process');
const run=require('node:util').promisify(execFile);
const path=require('node:path');
class FhbReadOnlyRoute {
  description={
    displayName:'FHB read only routing check',name:'fhbReadOnlyRoute',group:['transform'],version:1,
    description:'Run non-billable synthetic checks on the installed policy',
    defaults:{name:'FHB read only routing check'},inputs:['main'],outputs:['main'],properties:[]
  };
  async execute(){
    if(this.getWorkflow().id!=='FHBRouteTest001'||this.getMode()!=='cli')throw new Error('CLI fixture only');
    if(this.getInputData().length!==1)throw new Error('one fixture required');
    const {stdout}=await run('/usr/bin/python3',['-IsB',path.join(__dirname,'fixtures.py')],{
      env:{LANG:'C.UTF-8',PATH:'/usr/bin:/bin'},timeout:5000,maxBuffer:32768});
    const res=JSON.parse(stdout);
    if(res.status!=='passed'||res.cost_usd!==0||res.inference!==false||res.cases.length!==9)throw new Error('unsafe result');
    return [[{json:{workflow:this.getWorkflow().id,execution:String(this.getExecutionId()),mode:this.getMode(),...res}}]];
  }
}
module.exports={FhbReadOnlyRoute};
