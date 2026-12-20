"""Synthetic, disposable coverage. No connection or live source required."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import uuid

if __package__:
    from . import archive_cli as cli, raw
else:
    import archive_cli as cli, raw


class ArchiveCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.a = raw.Archive(self.root/"raw")
        self.addCleanup(self.a.close)
        self.path = self.a.root/"evidence.sqlite"
        self.first, self.other = str(uuid.uuid4()), str(uuid.uuid4())
        self.t = "2026-11-20T10:00:00Z"
        self.out = self.root/"answer"
        for lid, city in ((self.first, "Example"), (self.other, "Other")):
            self.a.add("lead", dict(id=lid, propertyLine1="42 Imaginary Rd", propertyUnit="3",
                                    propertyCity=city, propertyState="ZZ", phone="202-555-0101"), self.t)
        self.a.add("note",dict(id="unbound",body="DO-NOT-LEAK"),self.t)
        m = dict(id="later",leadId=self.first,conversationId="shared",body="DO-NOT-LEAK",
                 createdAt="2026-11-19T13:40:00Z",direction="inbound",contactId="alias",fromE164="+12025550122")
        self.a.add("message",m,self.t)
        self.a.add("message",dict(m,body="  START "), "2026-11-21T07:00:00Z")
        self.a.add("message",dict(m,id="earlier",body="STOP",createdAt="2026-11-19T08:32:00-05:00"),self.t)
        self.a.add("message",dict(m,leadId=self.other,fromE164="+12025550144"),self.t)
        self.a.add("message",dict(m,id="different",conversationId="separate",body="Other thread"),self.t)
        self.a.mark("message",self.t)
        self.a.mark("DO-NOT-LEAK",self.t)

    def go(self, mode="timeline", lookup=None, out=None, files=False, **data):
        return cli.execute(mode, dict(lookup=lookup or self.first, **data), archive=self.path,
                           out=out or self.out,include_files=files)

    def test_exact_match_counts(self):
        counts = cli.execute("counts",archive=self.path)
        self.assertEqual(counts["by_kind"]["message"]["current"],4)
        self.assertEqual(counts["unbound"],1)
        self.assertEqual(counts["revisions"],8)
        for query in ("2025550101","42 Imaginary Road 3","42 Imaginary Rd","42 Imaginary Rd 4","Example", "John"):
            with self.assertRaises(cli.Closed):
                self.go(lookup=query)
            self.assertFalse(self.out.exists())
        self.assertEqual(self.go(lookup="42 Imaginary Road 3, Example, ZZ")["records"],4)
        with self.assertRaises(FileExistsError):
            self.go()

    def test_thread_scope_reread_and_signals(self):
        stats = self.go("thread", lookup="(202) 555-0122",conversationId="shared")
        self.assertEqual(stats["records"],2)
        for p in self.out.rglob("*"):
            self.assertEqual(p.stat().st_mode & 0o777,0o700 if p.is_dir() else 0o600)
            if p.is_file():
                for term in ("DO-NOT-LEAK",self.other,"Other thread"):
                    self.assertNotIn(term,p.read_text())
        thread = next((self.out/"Threads").glob("*.md")).read_text()
        self.assertLess(thread.index("STOP"),thread.index("START"))
        signals = (self.out/"Contact signals.md").read_text()
        self.assertEqual(signals.count("Inbound wording"),2)
        self.assertLess(signals.index("earlier"),signals.index("later"))

    def test_links_transcript_and_formats(self):
        self.a.add("call",dict(id="call",hasRecording=True),self.t,lead_id=self.first)
        self.a.add("recording",dict(id="call",machineTranscript={"segments":[{"text":"Recorded here"}]}),
                   self.t,lead_id=self.first,blob=b"ID3"+b"x"*530000)
        for name,body in (("pdf",b"%PDF-"),("jpg",b"\xff\xd8\xff"),("png",b"\x89PNG\r\n\x1a\n")):
            self.a.add("file",dict(id=name,filename="Actual "+name,url="omitted"),self.t,lead_id=self.first,blob=body)
        self.assertEqual(self.go("vault",files=True)["files"],4)
        self.assertNotIn("no saved transcript",(self.out/"Gaps.md").read_text())
        call = (self.out/"Evidence/call-call.md").read_text()
        self.assertIn("[[Evidence/recording-call|Recording and saved transcript]]",call)
        self.assertIn("![[Files/recording-call.mp3]]",(self.out/"Evidence/recording-call.md").read_text())
        self.assertIn("![[Files/file-jpg.jpg]]",(self.out/"Evidence/file-jpg.md").read_text())
        self.assertIn("![[Files/file-png.png]]",(self.out/"Evidence/file-png.md").read_text())
        for p in self.out.rglob("*.md"):
            for target in re.findall(r"\[\[([^\]|]+)",p.read_text()):
                f = self.out/target
                self.assertTrue(f.is_file() or f.with_suffix(".md").is_file(),target)

    def test_item_hash_and_fail_closed(self):
        data = dict(id="../../escape",filename="../demo",body="https://example.com/")
        self.a.add("file",data,self.t,lead_id=self.first,blob=b"abc")
        with self.assertRaises(cli.Closed):
            self.go("item",lookup=self.other,kind="file",id=data["id"])
        self.go("item",kind="file",id=data["id"])
        lines = (self.out/"SHA256SUMS").read_text().splitlines()
        self.assertEqual(len(lines),2)
        for line in lines:
            digest,file = line.split("  ")
            self.assertNotIn("..",file)
            self.assertEqual(sha256((self.out/file).read_bytes()).hexdigest(),digest)
        self.assertNotIn("example.com",next((self.out/"Evidence").iterdir()).read_text())
        self.a.db.execute("UPDATE objects SET bytes=x'72'")
        fail = self.root/"fail"
        with self.assertRaises(cli.Closed):
            self.go("item",kind="file",id=data["id"],out=fail)
        self.assertFalse(fail.exists())
        self.a.db.execute("UPDATE seen SET digest='broken' WHERE kind='file'")
        with self.assertRaises(cli.Closed):
            self.go(out=fail)
        self.assertFalse(fail.exists())

    def test_restricted_output_and_gaps(self):
        self.a.add("call",dict(id="call",hasRecording=True),self.t,lead_id=self.first)
        self.a.add("recording",dict(id="call",transcript="Not from our call"),self.t,lead_id=self.other)
        self.a.add("file",dict(id="missing"),self.t,lead_id=self.first)
        parent = self.root/"existing"
        parent.mkdir(mode=0o700)
        for marker in (".git",".obsidian","FHB Operations"):
            (parent/marker).mkdir()
            with self.assertRaises(cli.Closed):
                self.go(out=parent/"inside")
            (parent/marker).rmdir()
        (self.root/"linked").symlink_to(parent,target_is_directory=True)
        parent.chmod(0o750)
        for bad in (self.root/"linked/new",parent/"inside",self.a.root/"inside"):
            with self.assertRaises(cli.Closed):
                self.go(out=bad)
        self.go()
        gaps = (self.out/"Gaps.md").read_text()
        for issue in ("no saved transcript","audio missing","no binary","capture only"):
            self.assertIn(issue,gaps)

    def test_cli_no_console_data_or_mutations(self):
        before = sha256(self.path.read_bytes()).hexdigest()
        for query, status in (("DO-NOT-LEAK",1),(self.first,0)):
            result = subprocess.run([sys.executable,"-B",cli.__file__,"timeline","--archive",self.path,
                                     "--out",self.out],input=json.dumps({"lookup":query}),capture_output=True,text=True)
            self.assertEqual(result.returncode,status,result.stderr)
            for term in (query,"DO-NOT-LEAK","Imaginary","START","5550","shared"):
                self.assertNotIn(term,result.stdout+result.stderr)
        self.assertEqual(before,sha256(self.path.read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()
