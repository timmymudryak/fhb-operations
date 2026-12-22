"""Publish a bounded reference-only snapshot from a separate, untrusted team Git tree."""
from pathlib import Path
from hashlib import sha256
import re,subprocess,sys
from guard import validate
base='vault/FHB Operations/'
folder=base+'Reference/Shared team notes/'
page=base+'Playbooks/FHB team vault sync.md'
def need(v):
 if not v:raise ValueError('Hold the update and preserve both histories.')
def git(root,*args):
 return subprocess.check_output(['git','-C',str(root),*args],stderr=subprocess.PIPE)
def slug(s):
 return re.sub('[^a-z0-9]+','-',s.lower()).strip('-')
def read(root):
 sha=git(root,'rev-parse','HEAD').decode().strip()
 need(re.fullmatch('[a-f0-9]{40}',sha))
 docs={};titles=set();size=0
 for e in git(root,'ls-tree','-r','-z',sha).split(b'\0'):
  if not e:continue
  spec,path=e.split(b'\t',1);name=path.decode()
  mode,kind,oid=spec.split()
  need(mode==b'100644' and kind==b'blob')
  need(0<int(git(root,'cat-file','-s',oid.decode()))<=60000)
  data=git(root,'cat-file','blob',oid.decode())
  validate(name,data);size+=len(data)
  need(size<=4_000_000 and len(docs)<500)
  if name=='.gitignore':continue
  text=data.decode().replace('\r\n','\n')
  if text.startswith('---\n'):
   _,sep,text=text[4:].partition('\n---\n');need(bool(sep))
  namekey=slug(Path(name).stem);need(namekey and namekey not in titles)
  titles.add(namekey)
  need(text.strip() and not re.search(r'(?i)(file:|[?&](?:sig|token|key)=|[A-Za-z]+://|\bBearer\s+\S+|<\s*%|[\x00-\x08\x0b\x0c\x0e-\x1f])',text))
  docs[name]=text.strip()
 need({'.gitignore'} <= set(git(root, 'ls-tree','--name-only',sha).decode().splitlines()))
 need({'README.md','FHB Brain.md','Reference/Job directory.md','Team/Using the team vault.md','Playbooks/Reduction calls.md'}<=set(docs))
 return sha,docs
def relay(team,ops):
 need(not git(ops,'status','--porcelain'))
 sha,docs=read(team)
 results={}
 for name,t in docs.items():
  if name=='README.md':
   for dest in re.findall(r'\]\(([^)]*)\)',t):need(dest.replace('%20',' ') in docs)
   t=re.sub(r'\[([^\]\n]+)\]\(([^)]*)\)',r'\1',t)
  dst=folder+name
  text=re.sub(r'\[\[([^\[\]\n]+)\]\]',lambda m:m[1].split('|')[-1],t)
  body='---\nstatus: "reference"\narea: "Shared team notes"\n---\n\nBusiness reference only. Confirm process changes against the approved operating procedure.\n\n'+text+'\n'
  results[dst]=body
 digest=sha256()
 for name,val in sorted(results.items()):digest.update(name.encode()+b'\0'+val.encode()+b'\0')
 h=digest.hexdigest()
 results[page]='''---
status: "reference"
area: "Operations"
aliases: ["FHB team vault sync", "Check shared brain"]
---
# FHB team vault sync

Check the shared vault against the exact GitHub revision below. This is a receipt for a reference copy. Team notes cannot authorize changes to any live account. Verify an operating rule with the approved playbook and the original record.

'''+f'Shared revision `{sha}`\n\nNotes received {len(docs)}\n\nReference digest `{h}`\n\n[Open the team revision](https://github.com/timmymudryak/fhb-brain/tree/{sha})\n'
 root=ops/folder
 existing={}
 if root.exists():
  for d in root.rglob('*'):
   need(not d.is_symlink() and (d.is_dir() or d.is_file()))
   if d.is_file():existing[d.relative_to(ops).as_posix()]=d.read_bytes()
 old=ops/page
 if old.exists() or existing:
  prev=sha256()
  for n,data in sorted(existing.items()):prev.update(n.encode()+b'\0'+data+b'\0')
  need(old.is_file() and not old.is_symlink() and ('Reference digest `'+prev.hexdigest()+'`') in old.read_text() and set(existing)<=set(results))
 for name,body in results.items():
  d=ops/name;need(d.resolve()==d and not d.is_symlink())
  if not d.is_file() or d.read_bytes()!=body.encode():
   d.parent.mkdir(exist_ok=True,parents=True)
   d.write_bytes(body.encode())
 git(ops,'add','--',folder,page)
 changed=[x.decode() for x in git(ops,'diff','--cached','--name-only','-z').split(b'\0') if x]
 need(set(changed)<=set(results))
 print('source',sha,'notes',len(docs),'digest',h,'staged',len(changed))
if __name__=='__main__':relay(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
