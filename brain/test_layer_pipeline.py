"""Use disposable recipients and a local transport in place of any network operations."""
import gzip
import json
from pathlib import Path
import os
import shutil
import subprocess
from unittest import skipUnless

if __package__:
    from . import checkpoint_ship, checkpoint, test_live_refresh
else:
    import checkpoint_ship, checkpoint, test_live_refresh


@skipUnless(shutil.which('age') and shutil.which('age-keygen'),'requires age and age-keygen')
class TestLayerPipeline(test_live_refresh.LiveTest):
    def test_two_independent_recipients(self):
        self.invoke()
        output=self.temp/'out.age'
        recovered=self.temp/'out.sqlite'
        inner=self.temp/'inner.sqlite'
        checkpoint.pack(self.root,self.root/'inbox',self.origin,inner)
        age=shutil.which('age')
        keygen=shutil.which('age-keygen')
        recipients=[]
        for principal in ('operator','recovery'):
            key=self.temp/principal
            subprocess.run([keygen,'-o',key],check=True,stderr=subprocess.DEVNULL)
            pub=self.temp/(principal+'.pub')
            pub.write_bytes(subprocess.check_output([keygen,'-y',key]))
            recipients.extend(['-R',pub])
        with inner.open('rb') as source, output.open('xb') as dest:
            checkpoint_ship.pipeline([(['gzip','-1','-c'],{}),([age,*recipients],{})],src=source,dst=dest)
        for principal in ('operator','recovery'):
            with recovered.open('wb') as f:
                checkpoint_ship.pipeline([([age,'-d','-i',self.temp/principal,output],{}),
                                          (['gzip','-d','-c'],{})],dst=f)
            result=checkpoint.restore(recovered,self.origin)
            self.assertEqual(result['new_objects'],0)
            self.assertTrue(result['new_rows']>0)
            self.assertEqual(checkpoint.checksum(recovered),checkpoint.checksum(inner))
