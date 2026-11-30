/* Read human turns and final replies. The work file stays private to the operator. */
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const readline = require('node:readline');
const zlib = require('node:zlib');
const topics = {
  crm: /\b(leo|crm|carrot|migration)\b/i,
  tasks: /overdue|next (task|action)|open tasks?|task owner|assign(ed|ment)? to/i,
  controls: /owner distribution|operating profit|quickbooks|reconcil|posted bank|P&L|bookkeep/i,
  acquisition: /underwrit|cash offer|concierge|call grad|acqui[sz]ition|offer (&|and) close/i,
  restrictions: /do not (call|contact|text)|don't (call|contact|text)|no.outreach|opt.out|contact restriction|drip/i,
  disposition: /dispo|blind offer|asking price|CMA|photos|buyer marketing/i,
  closing: /closing|title company|escrow|novation|notary|memorandum/i,
  marketing: /\b(PPC|SEO|GHL|attribution|campaign|Carrot)\b/i,
  systems: /\b(SOPs?|Nucleus|Base44|GitHub|Obsidian|n8n|playbooks?|data foundation)\b/i,
  provenance: /verify|verified|evidence|source of truth|handoff|cross.?check|reconcil/i,
};
function actual(text) {
  return text && !/^\s*(?:<|# AGENTS\.md|\[Request interrupted|You are Codex)/.test(text) && !text.includes('<environment_context>');
}
async function index(input) {
  const counts={user:0,assistant:0}, hits={}, examples={};
  let promptedReplies=0;
  const digest=crypto.createHash('sha256'); let first=null,last=null;
  function add(role,text,id,at) {
    if(role==='user' && text.startsWith('<send_user_message_question_reply>')) {
      const content=text.match(/^<send_user_message_question_reply>\s*([\s\S]+?)\s*<\/send_user_message_question_reply>$/);
      if(!content)return;
      let rows;
      try {rows=JSON.parse(content[1]);} catch {return;}
      if(!Array.isArray(rows))return;
      const answers=rows.filter(r=>r && typeof r.question==='string' && typeof r.answer==='string' && r.answer.trim());
      if(!answers.length)return;
      // The question supplies context. Only the answer is the user's statement.
      text=answers.map(r=>'Question: '+r.question+'\nUser answer: '+r.answer).join('\n');
      promptedReplies++;
    }
    if(!actual(text))return;
    counts[role]++;digest.update(JSON.stringify([role,id,text])+'\n');
    if(at){if(!first||at<first)first=at;if(!last||at>last)last=at;}
    for(const [topic,rx] of Object.entries(topics)){
      if(!rx.test(text))continue;
      hits[topic]=(hits[topic]||0)+1;
      if(role==='user' && text.length>=28 && text.length<=1500){
        const list=examples[topic]||[];list.push({id,at,excerpt:text.slice(0,320)});
        examples[topic]=list.slice(-8);
      }
    }
  }
  if(input.record){
    const size=fs.statSync(input.record).size;
    let stream=fs.createReadStream(input.record,size?{end:size-1}:{});
    if(input.record.endsWith('.zst'))stream=stream.pipe(zlib.createZstdDecompress());
    for await(const line of readline.createInterface({input:stream,crlfDelay:Infinity})){
      const header=line.slice(0,550);
      if(!header.includes('"type":"response_item"') || !header.includes('"type":"message"') || !/"role":"(user|assistant)"/.test(header))continue;
      const entry=JSON.parse(line),m=entry.payload;
      if(m.role==='assistant' && m.phase && m.phase!=='final_answer')continue;
      const text=(m.content||[]).filter(x=>['input_text','output_text','text'].includes(x.type)).map(x=>x.text||'').join('\n').trim();
      add(m.role,text,m.id,entry.timestamp);
    }
  }else if(input.cloud){
    for(const turn of [...input.cloud].reverse()){
      for(const item of turn.items){
        if(item.type==='userMessage')add('user',(item.content||[]).map(x=>x.text||'').join(''),item.id,new Date(turn.startedAt*1000).toISOString());
        if(item.type==='agentMessage')add('assistant',item.text,item.id,new Date(turn.completedAt*1000).toISOString());
      }
    }
  }
  return {id:input.id,title:input.title,kind:input.kind,project:input.project,archived:input.archived,counts,promptedReplies,
    hits,examples,first,last,sha256:digest.digest('hex')};
}
(async()=>{
  const [source,out]=process.argv.slice(2);
  const rows=[];
  for(const input of JSON.parse(fs.readFileSync(source,'utf8')))rows.push(await index(input));
  fs.writeFileSync(out,JSON.stringify(rows),{mode:0o600});
  console.log(rows.length+' chats examined; '+rows.filter(x=>x.counts.user>0).length+' contain recovered user text.');
})().catch(e=>{console.error(e.message);process.exit(1);});
