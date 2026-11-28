"""Regression checks for deployment metadata and saved-versus-published workflow history."""
from pathlib import Path
import json
import sqlite3
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from workflow_export import export

class TrackingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"n8n.sqlite"
        self.db=sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            create table workflow_entity(id,name,active,isArchived,activeVersionId,nodes,connections,settings,description,nodeGroups);
            create table workflow_history(workflowId,versionId,name,nodes,connections,settings,description,nodeGroups);
            create table workflow_published_version(workflowId,publishedVersionId);
        """)
        self.nodes=[{"name":"Sample","id":"1","type":"n8n-nodes-base.httpRequest","parameters":{}}]

    def add(self,*,active=0,archived=0,version=None):
        self.db.execute("insert into workflow_entity values(?,?,?,?,?,?,?,?,?,?)",
                        ("example","Example",active,archived,version,json.dumps(self.nodes),"{}","{}",None,None))
        self.db.commit()

    def files(self):
        return export(self.path,Path("/tmp/example"),"__FHB_EXCHANGE__",{})

    def test_archive_keeps_definition_without_importing_it_on_restore(self):
        self.add(archived=1);files=self.files()
        self.assertIn("n8n/archived/example.json",files)
        self.assertTrue(json.loads(files["deployment/workflows.json"])[0]["archived"])

    def test_separate_published_revision_and_private_credentials(self):
        self.nodes[0]["credentials"]={"sampleCredential":{"name":"private account name","id":"0001"}}
        self.add(active=1,version="published")
        previous=[dict(self.nodes[0],name="Original step")]
        self.db.execute("insert into workflow_history values(?,?,?,?,?,?,?,?)",
                        ("example","published","Example",json.dumps(previous),"{}","{}",None,None))
        self.db.commit();files=self.files();meta=json.loads(files["deployment/workflows.json"])[0]
        self.assertEqual(meta["published_definition"],"n8n/published/example.json")
        self.assertTrue(meta["active"])
        self.assertFalse(json.loads(files["n8n/example.json"])["active"])
        self.assertEqual(meta["credential_bindings"],[{"node":"Sample","credential_type":"sampleCredential"}])
        self.assertNotIn("private account name",json.dumps(files))
        self.assertEqual(json.loads(files[meta["published_definition"]])["nodes"][0]["name"],"Original step")

    def test_hardcoded_auth_requires_review_before_capture(self):
        self.nodes[0]["parameters"]={"headerParameters":{"parameters":[{"name":"Authorization","value":"example only"}]}}
        self.add()
        with self.assertRaisesRegex(ValueError,"Inline authentication"):self.files()

    def test_missing_published_revision_fails_the_whole_export(self):
        self.add(active=1,version="unavailable")
        with self.assertRaisesRegex(ValueError,"Published definition missing"):self.files()

if __name__=="__main__":unittest.main()
