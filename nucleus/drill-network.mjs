/** Network substitutes for the disposable installation's normal operator checks. */
import {readFileSync,existsSync} from 'node:fs';
import {join} from 'node:path';
const system=process.env.FHB_NUCLEUS_SYSTEM;
if(!system||!existsSync(join(system,'.offline-operator-drill')))throw Error('This fixture needs its disposable installation marker.');
const maps=new Map([
 ['https://raw.githubusercontent.com/kelvins/US-Cities-Database/main/csv/us_cities.csv','cities.csv'],
 ['https://cdn.jsdelivr.net/npm/us-atlas@3/counties-10m.json','topology.json'],
 ['https://eric.clst.org/assets/wiki/uploads/Stuff/gz_2010_us_050_00_500k.json','counties.json'],
]);
globalThis.fetch=async(source,opt={})=>{
 const url=new URL(typeof source==='string'?source:source.url||source);
 if(maps.has(url.href))return new Response(readFileSync(join(system,'maps',maps.get(url.href))));
 if(url.origin==='https://www.loom.com'&&url.pathname==='/v1/oembed')return Response.json({duration:73,thumbnail_url:null});
 if(url.origin==='https://slack.com'&&opt.headers?.Authorization==='Bearer offline-fixture'){
   if(url.pathname==='/api/users.info')return Response.json({ok:true,user:{deleted:false,profile:{email:process.env.FHB_DRILL_MEMBER_EMAIL}}});
   if(url.pathname==='/api/users.lookupByEmail')return Response.json({ok:true,user:{id:'UOFFLINE'}});
   if(url.pathname==='/api/conversations.open')return Response.json({ok:true,channel:{id:'DOFFLINE'}});
   if(url.pathname==='/api/chat.postMessage')return Response.json({ok:true,channel:'DOFFLINE',ts:'123.45'});
 }
 throw Error('An offline recovery drill attempted an unrecognized external operation.');
};
