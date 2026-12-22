#!/usr/bin/env python3
"""Check an entire staged business snapshot without printing note bodies."""
import subprocess as sp,re,sys,hashlib
from pathlib import PurePosixPath as PP
roots={'Playbooks','Decisions','Reference','Templates','Team'}
bad=re.compile(r'(?i)(https?://|file://|obsidian://|/Users/|/private/var/|[\w.+-]+@[\w.-]+\.[A-z]{2,}|\b(?:xox[baprs]-|sk-(?:proj-)?|gh[pousr]_|github_pat_|AKIA|AGE-SECRET-KEY-)[A-Za-z0-9_\-]{8,}|-----BEGIN|\bBearer\s+\S+|(?:access_token|private.key|password|api.key)\s*[:=]|(?<!\w)\+?1?\W*\d{3}\W*\d{3}\W*\d{4}(?!\w)|\b\d{3}-\d\d-\d{4}\b|\b[\da-f]{8}-[\da-f]{4}-[\da-f]{4}-[\da-f]{4}-[\da-f]{12}\b|!\[|\]\(|\[\[.*?\.(?:png|jpg|pdf|mp3)\]\]|<\s*/?\s*(?:script|iframe|object|embed)|\x00|\b\d{2,6} +[A-Za-z. ]+\b(?:st|street|rd|road|drive|dr|avenue|ave|blvd|court|ln|lane|pkwy|way)\b|^[<=>]{7})',re.M)
def validate(path,data):
 p=PP(path)
 if path=='.gitignore':
  if hashlib.sha256(data).hexdigest()!='027f56195d49636c48b272f86a3ca60d53042abaada6fa6fbc42c33a8fd1af67':
   raise ValueError('Unexpected sharing filters')
  return
 if any(bad.search(x) for x in (*p.parts[:-1],p.stem)):raise ValueError('Private title')
 if path=='README.md':
  clean=re.sub(rb'\]\(((?:(?:Team|Reference(?:/Evidence)?|Playbooks|Decisions|Templates)/)?(?:[a-zA-Z0-9_-]|%20)+\.md)\)',rb']',data)
  data=clean
 if len(p.parts)>5 or len(path)>155 or not(path in ('README.md','FHB Brain.md') or p.parts[0] in roots and len(p.parts)>1) or not path.endswith('.md') or any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 ,()&_-]{0,74}',s) for s in (*p.parts[:-1],p.stem)):
  raise ValueError('Unapproved destination')
 if len(data)>60000 or not data.strip() or bad.search(data.decode('utf-8')):raise ValueError('Private identifiers, links, unmerged content or invalid note')
def staged():
 allnotes=[]
 for item in sp.check_output(['git','ls-files','--stage','-z']).split(b'\0'):
  if not item: continue
  info,raw=item.split(b'\t',1);mode,sha,stage=info.split();path=raw.decode()
  if mode!=b'100644' or stage!=b'0':raise ValueError('Only ordinary text files may be shared')
  validate(path,sp.check_output(['git','cat-file','blob',sha.decode()]))
  allnotes.append(path)
 if not allnotes: raise ValueError('No notes')
def main():
 try:staged()
 except (ValueError,UnicodeError) as ex:sys.exit('FHB Brain held the save. '+str(ex)+'. Keep personal and case details out of this vault.')
if __name__=='__main__':main()
