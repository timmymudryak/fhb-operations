const packet=$('Read the input packet').first().json.packet;
const reply=$input.first().json;
const escape=s=>String(s??'').replace(/[\r\n]+/g,' ').replace(/[\\|\[\]*_\x60<>#]/g,'\\$&').trim();
let choice=null;
try{choice=JSON.parse(reply.choices?.[0]?.message?.content||'null');}catch{}
const problems=[];
if(reply.choices?.[0]?.finish_reason!=='stop')problems.push('The local model did not finish.');
const refs=Array.isArray(choice?.evidence)?choice.evidence:[];
if(!refs.length||refs.length>2)problems.push('No usable source citations were supplied.');
if(choice && Object.keys(choice).some(k=>k!=='evidence'))problems.push('The response contained material outside the source selection.');
const quotes=[],seen=new Set();
for(const item of refs){
 const source=packet.sources.find(s=>s.label===item?.label);
 const quote=typeof item?.quote==='string'?item.quote.trim():'';
 if(!source||seen.has(source.label)||quote.length<10||quote.length>800||quote.includes('[omitted]')||quote.includes('[…]')||!source.text.includes(quote)){
  problems.push('A quoted passage did not uniquely match its source.');continue;
 }
 quotes.push({source,quote});seen.add(source.label);
}
const lines=['### '+escape(packet.address),'',escape(packet.reason),''];
const prior=packet.earlier;
if(prior.reviewed_at||packet.immediate){
 lines.push((packet.immediate?'**Previously verified immediate action** ':'**Last reviewed action** ')+escape(prior.owner)+' · '+escape(prior.action),'');
 for(const x of prior.additional||[])lines.push('**Also assigned** '+escape(x.owner)+' · '+escape(x.action),'');
 if(prior.checkpoint)lines.push('**Prior checkpoint** '+escape(prior.checkpoint),'');
 if(prior.proof)lines.push('**Proof to verify** '+escape(prior.proof),'');
 lines.push('**Reviewed** '+escape(prior.reviewed_at||'See the signed handoff report')+' · '+escape(prior.route),'');
}else lines.push('**Accountable owner** Unconfirmed. Establish ownership from the file.','');
if(problems.length)lines.push('**Needs evidence review.** '+[...new Set(problems)].join(' '));
else{
 lines.push('**Source excerpts for review**','');
 for(const {source,quote} of quotes)lines.push('- “'+escape(quote)+'” · '+escape(source.label)+' · '+escape(source.kind)+' · '+escape(source.direction||'Direction unspecified')+' · '+escape(source.when||'Undated')+' · '+escape(source.id));
}
lines.push('','Verify whether these records change the last action, owner, or completion proof.','',
 '[Open the Leo file](https://leo.sm3marketing.com/leads/'+encodeURIComponent(packet.id)+')');
return [{json:{batch:packet.batch,markdown:'<!-- fhb-generated '+packet.batch+' -->\n'+lines.join('\n')+'\n'}}];
