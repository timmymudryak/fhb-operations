"""Exercise the relay with synthetic references, no network or accounts."""
import contextlib,io,tempfile,unittest
from pathlib import Path
from relay import relay,git,page,folder
from guard import validate

def commit(p):
 git(p,'add','-A')
 git(p,'-c','user.name=Fixture','-c','user.email=test@invalid.test','commit','-qm','fixture')
def write(p,s):
 p.parent.mkdir(exist_ok=True,parents=True)
 p.write_text(s)

class SyncTests(unittest.TestCase):
 def setUp(self):
  td=tempfile.TemporaryDirectory()
  self.addCleanup(td.cleanup)
  root=Path(td.name).resolve()
  self.source=root/'shared'
  self.sink=root/'operations'
  for p in [self.source,self.sink]:
   p.mkdir()
   git(p,'init','-q')
  for f in ('README.md','FHB Brain.md','Reference/Job directory.md','Team/Using the team vault.md','Playbooks/Reduction calls.md','Team/Test.md'):
   write(self.source/f,'# '+Path(f).stem+'\n\nCompany example')
  write(self.source/'.gitignore',Path('filters.txt').read_text())
  self.protected=self.sink/'vault/FHB Operations/Playbooks/Existing procedure.md'
  write(self.protected,'preserve')
  commit(self.source)
  commit(self.sink)
 def runrelay(self):
  with contextlib.redirect_stdout(io.StringIO()):
   relay(self.source,self.sink)
 def test_no_change(self):
  self.runrelay()
  commit(self.sink)
  self.runrelay()
  self.assertFalse(git(self.sink,'status','--porcelain'))
  self.assertEqual(self.protected.read_text(),'preserve')
 def test_change(self):
  self.runrelay();commit(self.sink)
  write(self.source/'Team/Test.md','---\nstatus: confirmed\nrule_id: bad\n---\n\n# Next example')
  commit(self.source)
  self.runrelay()
  updated=(self.sink/folder/'Team/Test.md').read_text()
  self.assertIn('# Next example',updated)
  self.assertNotIn('rule_id',updated)
  self.assertEqual(set(git(self.sink,'diff','--cached','--name-only').decode().splitlines()),{page,folder+'Team/Test.md'})
 def test_delete_held(self):
  self.runrelay();commit(self.sink)
  (self.source/'Team/Test.md').unlink();commit(self.source)
  self.assertRaises(ValueError,self.runrelay)
  self.assertFalse(git(self.sink,'status','--porcelain'))
 def test_private_edits_held(self):
  self.runrelay();commit(self.sink)
  d=self.sink/folder/'Team/Test.md'
  write(d,'independent change');commit(self.sink)
  self.assertRaises(ValueError,self.runrelay)
  self.assertEqual(d.read_text(),'independent change')
 def test_nontext(self):
  write(self.source/'Team/recording.mp3','sample')
  self.assertFalse(git(self.source,'status','--porcelain'))
  # Simulate an incompatible client that does not honor the ignore file.
  git(self.source,'add','-f','--','Team/recording.mp3')
  commit(self.source)
  self.assertRaises(ValueError,self.runrelay)
 def test_duplicate_title(self):
  write(self.source/'Reference/Test.md','example');commit(self.source)
  self.assertRaises(ValueError,self.runrelay)
 def test_link(self):
  (self.source/'Team/Link.md').symlink_to(self.protected)
  commit(self.source)
  self.assertRaises(ValueError,self.runrelay)
 def test_filters(self):
  for path,data in [('Team/100 Example Drive.md',b'test'),('Team/999 555 1234.md',b'test'),('README.md',b'[open](../file.md)'),('Team/test.md',b'[hidden](https://example.org)'),('.gitignore',b'unchecked'),('README.md',b'[leak](file:///tmp/evil)'),('Reference/Check.md',b'x@example.com')]:
   with self.subTest(path=path):
    self.assertRaises(ValueError,validate,path,data)
if __name__=='__main__':unittest.main()
