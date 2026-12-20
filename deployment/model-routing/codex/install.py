"""Install exactly three tested CLI profiles, never replace an existing file."""
import sys
sys.dont_write_bytecode=True
import json, os, tempfile
from pathlib import Path
import probe,policy_probe
from rollback import HERE,HOME,EXPECTED,read,undo,safe
if not __debug__:raise RuntimeError('Validation requires assertions')
os.umask(0o077)
def publish(base,created):
    safe(base)
    if HERE.stat().st_dev!=base.stat().st_dev:raise RuntimeError('Cannot create profiles atomically across volumes')
    if any(os.path.lexists(base/name)for name in EXPECTED):raise FileExistsError('An opt-in profile is already present. Refusing to overwrite.')
    for name in EXPECTED:
        _,data=read(HERE/'profiles',name)
        with tempfile.NamedTemporaryFile(dir=HERE,delete=True) as tf:
            tf.write(data)
            tf.flush()
            os.fsync(tf.fileno())
            inode=os.fstat(tf.fileno()).st_ino
            os.link(tf.name,base/name,follow_symlinks=False)
        current,raw=read(base,name)
        if current['inode']!=inode or raw!=data:raise RuntimeError('Concurrent change')
        created[name]=current
def smoke():
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        target=Path(tmp)
        tmpfiles={}
        publish(target,tmpfiles)
        try:publish(target,{})
        except FileExistsError:pass
        else:raise RuntimeError('no-overwrite test failed')
        assert len(undo(target,tmpfiles,False))==3
        n=next(iter(tmpfiles))
        (target/n).write_text('test-change')
        try:undo(target,tmpfiles,True)
        except RuntimeError:pass
        else:raise RuntimeError('rollback should refuse modified profile')
        assert len(list(target.iterdir()))==3
        (target/n).unlink()
        assert len(undo(target,tmpfiles,True))==2 and not list(target.iterdir())
        tmpfiles={}
        publish(target,tmpfiles)
        assert len(undo(target,tmpfiles,True))==3 and not list(target.iterdir())
def install():
    smoke()
    previous=json.loads((HERE/'policy-receipt.json').read_text())
    if previous['profile_sha256']!=EXPECTED or previous['router_sha256']!=policy_probe.route.BUILD or previous['policy_sha256']!=policy_probe.route.POLICY:raise RuntimeError('Changed test inputs')
    before,old=probe.state()
    assert before['cfg_sha256']==previous['after']['cfg_sha256'] and before['cfg_modified_ns']==previous['after']['cfg_modified_ns']
    doc=dict(before=before,rollback_tests=['refused overwrite','refused removal after modification','removed all three identical fixture profiles','handled missing fixture safely'],installed={})
    if (HERE/'installation.json').exists():raise FileExistsError('Retaining prior installation evidence')
    try:
        publish(HOME,doc['installed'])
        mirrored={name:read(HOME,name)[1]for name in EXPECTED}
        replay=policy_probe.run(installed_bytes=mirrored)
        assert replay['profile_sha256']==EXPECTED and len(replay['runs'])==14 and len(replay['holds'])==8
        assert all(read(HOME,n)==(doc['installed'][n],mirrored[n]) for n in EXPECTED)
        after,new=probe.state()
        doc.update(after=after,isolated_replay='installed-policy-receipt.json',
            replay_sha256=probe.sha((HERE/'installed-policy-receipt.json').read_bytes()),
            installed_at_utc=replay['start'],completed_utc=probe.stamp(),
            effective_profile_models={k:v.decode().split('"')[1]for k,v in mirrored.items()},
            settings_preserved=all(before[k]==after[k] for k in ('cfg_sha256','cfg_modified_ns','settings')),
            existing_threads_missing=len(old.keys()-new.keys()),archive_changes=sum(old[k][0]!=new[k][0] for k in old.keys()&new.keys()),
            unrelated_threads_added=len(new.keys()-old.keys()),probe_threads_created_in_live_home=replay['state_comparison']['new_test_ids_in_real_storage'],
            hosted_tests=0,provider_charge_usd=0,rollback_preview=undo(HOME,doc['installed'],False))
        assert doc['settings_preserved'] and not doc['existing_threads_missing'] and not doc['archive_changes'] and not doc['probe_threads_created_in_live_home']
        with open(HERE/'installation.json','x')as f:
            json.dump(doc,f,indent=2);f.write('\n')
        print('INSTALLED',doc['effective_profile_models'],doc['completed_utc'])
    except BaseException:
        undo(HOME,doc['installed'],True)
        raise
if __name__=='__main__':
    if sys.argv[1:]==['--install-opt-in']:install()
    elif not sys.argv[1:]:smoke();print('Guarded installation and rollback simulation passed. No user files modified.')
    else:raise SystemExit('Default is offline test only.')
