import {createHash} from 'node:crypto';
import {readFileSync, readdirSync, writeFileSync} from 'node:fs';
import {join, relative, resolve} from 'node:path';

export const sectionKey = value => value.normalize('NFKD').toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'');

// The source is the versioned vault. Only these operating folders are exposed to the authenticated library.
export function buildLibrary(repo, server) {
  const base=join(repo,'vault','FHB Operations');
  const pages=[];
  const keys=new Set();
  for(const group of ['Playbooks','Reference','Decisions','Templates']){
    for(const entry of readdirSync(join(base,group),{withFileTypes:true}).sort((a,b)=>a.name.localeCompare(b.name,'en'))){
      if(!entry.isFile()||!entry.name.endsWith('.md'))continue;
      const title=entry.name.slice(0,-3);
      const key=sectionKey(title);
      if(!key||keys.has(key))throw Error('Two operating documents have the same link: '+title);
      keys.add(key);
      const source=readFileSync(join(base,group,entry.name),'utf8');
      const body=source.replace(/^---\r?\n[\s\S]*?\r?\n---\s*\n/,'').replace(/^# [^\n]+\n/,'').trim();
      // Relative links in the GitHub copy describe repository files. Retain a working versioned reference on a recovered host.
      const markdown=body.replace(/\]\((\.\.?\/[^)\n]+)\)/g,(original,target)=>{
        const [path,anchor]=target.split('#');
        const item=relative(repo,resolve(base,group,decodeURIComponent(path)));
        if(item.startsWith('..'))throw Error('Operating library link leaves its repository');
        const url='https://github.com/timmymudryak/fhb-operations/blob/main/'+item.split('/').map(encodeURIComponent).join('/');
        return ']('+url+(anchor?'#'+anchor:'')+')';
      });
      pages.push({title,key,group,markdown,sha256:createHash('sha256').update(source).digest('hex')});
    }
  }
  if(!pages.length)throw Error('The versioned operating library is empty');
  const version=createHash('sha256').update(JSON.stringify(pages.map(p=>[p.group,p.title,p.sha256]))).digest('hex');
  writeFileSync(join(server,'operating-library.json'),JSON.stringify({schema:1,version,pages}));
}
