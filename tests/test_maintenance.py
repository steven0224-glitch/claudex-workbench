import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile
import app
import maintenance
import providers
import workflows

class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.data=Path(self.temp.name)
        self.manager=app.Manager(self.data,opener=lambda _:None)
        self.job={'id':'a'*32,'title':'Synthetic title','project':str(self.data/'project'),'created':1,'status':'completed','request':'needle request','result':'result phrase','stage_calls':2,'active_seconds':0,'limits':{}}
        self.manager.jobs[self.job['id']]=self.job;self.manager.store.save(self.job)
        self.run=self.data/'runs'/self.job['id'];self.run.mkdir(parents=True);(self.run/'result.md').write_text('original output')
    def tearDown(self):
        self.manager.store.db.close();self.temp.cleanup()
    def test_backup_restore_preserves_safety_copy(self):
        b=maintenance.backup(self.manager,{'compose':{'request':'draft'},'projects':{}})
        self.assertEqual(maintenance.inspect_backup(self.manager,b['name'])['jobs'],1)
        self.job['result']='modified';self.manager.store.save(self.job);(self.run/'result.md').write_text('modified output')
        result=maintenance.restore(self.manager,b['name'])
        self.assertEqual(self.manager.jobs[self.job['id']]['result'],'result phrase')
        self.assertEqual((self.run/'result.md').read_text(),'original output')
        self.assertTrue((self.data/'backups'/result['safety_backup']).exists())
        self.assertEqual(result['preferences']['compose']['request'],'draft')
    def test_busy_rejected_and_traversal_rejected(self):
        self.job['status']='queued'
        with self.assertRaises(ValueError):maintenance.backup(self.manager)
        self.job['status']='completed'
        with self.assertRaises(ValueError):maintenance.inspect_backup(self.manager,'../outside.zip')
        b=maintenance.backup(self.manager)
        with zipfile.ZipFile(self.data/'backups'/b['name'],'a') as z:z.writestr('../outside','bad')
        with self.assertRaises(ValueError):maintenance.inspect_backup(self.manager,b['name'])
    def test_checksum_failure_never_changes_current_data(self):
        b=maintenance.backup(self.manager)
        path=self.data/'backups'/b['name'];copy=self.data/'changed.zip'
        with zipfile.ZipFile(path) as source,zipfile.ZipFile(copy,'w') as dest:
            for name in source.namelist():dest.writestr(name,b'corrupt' if name.endswith('result.md') else source.read(name))
        copy.replace(path)
        with self.assertRaises(ValueError):maintenance.restore(self.manager,b['name'])
        self.assertEqual((self.run/'result.md').read_text(),'original output')
    def test_search_request_result_review_and_usage(self):
        self.manager.store.event(self.job['id'],{'kind':'review','review':{'summary':'review keyword'}})
        for term,field in [('needle','request'),('phrase','result'),('keyword','review')]:
            self.assertEqual(maintenance.search(self.manager,term)['matches'][0]['field'],field)
        for state in ('started','completed','started','failed'):self.manager.store.event(self.job['id'],{'kind':'subagent','state':state})
        u=workflows.usage(self.manager,self.job['id']);self.assertEqual(u['observed_calls'],4);self.assertEqual(u['subagents'],{'started':2,'completed':1,'failed':1})
    def test_settings_native_status_and_sol_defaults(self):
        maintenance.settings(self.manager,{'native_notifications':True,'limit':3})
        self.assertTrue(maintenance.native_status(self.manager)['notification_enabled'])
        self.assertEqual(providers.execution_settings({'tier':'basic'})['codex']['model'],'gpt-6.1-sol')
        self.assertEqual(providers.execution_settings({'tier':'standard'})['codex']['model'],'gpt-6.1-sol')
    def test_shutdown_rejects_new_work_and_resume(self):
        self.manager.closing=True
        self.job['status']='blocked'
        with self.assertRaises(ValueError): self.manager.resume(self.job['id'])
        self.assertEqual(self.job['status'],'blocked')

    def test_diagnostics_no_provider_turn(self):
        with patch('providers.cli_path',return_value=None),patch('providers.installed_runner',side_effect=RuntimeError('missing')),patch('providers.codex') as turn:
            result=maintenance.diagnostics(self.manager,str(self.data));turn.assert_not_called()
        self.assertTrue(any(c['name']=='프로젝트 폴더' and c['state']=='ok' for c in result['checks']))
    def test_restore_failure_rolls_back_db_and_files(self):
        b=maintenance.backup(self.manager)
        self.job['result']='modified';self.manager.store.save(self.job);(self.run/'result.md').write_text('modified output')
        original=maintenance.settings
        def fail(manager,changes=None):
            if changes is None:raise OSError('synthetic restore error')
            return original(manager,changes)
        with patch('maintenance.settings',side_effect=fail):
            with self.assertRaises(OSError):maintenance.restore(self.manager,b['name'])
        self.assertEqual(self.manager.jobs[self.job['id']]['result'],'modified')
        self.assertEqual((self.run/'result.md').read_text(),'modified output')

    def test_storage_preview_changed_busy_and_preserved_data(self):
        log=self.run/'work-fixture.stderr.log';log.write_text('synthetic stderr')
        outside=self.data/'outside.stderr.log';outside.write_text('external original')
        (self.run/'linked.stderr.log').symlink_to(outside)
        artifacts=self.run/'artifacts';artifacts.mkdir();(artifacts/'result.pdf').write_bytes(b'synthetic result')
        folder=self.data/'backups';folder.mkdir();old=folder/'workbench-20000101.zip';old.write_bytes(b'old');latest=folder/'workbench-20000102.zip';latest.write_bytes(b'latest')
        usage=maintenance.storage(self.manager);choices={c['id'] for c in usage['candidates']}
        self.assertIn('logs:'+self.job['id'],choices);self.assertIn('backup:'+old.name,choices);self.assertNotIn('backup:'+latest.name,choices)
        self.assertEqual(usage['jobs'][0]['logs'],log.stat().st_size)
        for selected in [['backup:'+latest.name],['backup:../outside'],['logs:invalid']]:
            with self.assertRaises(ValueError):maintenance.storage_preview(self.manager,selected)
        keys=['logs:'+self.job['id'],'backup:'+old.name];plan=maintenance.storage_preview(self.manager,keys)
        self.assertEqual({r['path'] for r in plan['files']},{log.relative_to(self.data).as_posix(),old.relative_to(self.data).as_posix()})
        log.write_text('changed since preview')
        with self.assertRaises(ValueError):maintenance.storage_cleanup(self.manager,keys,plan['fingerprint'])
        plan=maintenance.storage_preview(self.manager,keys);self.manager.workers[self.job['id']]=None
        self.assertTrue(maintenance.storage(self.manager)['busy']);self.assertFalse(maintenance.native_status(self.manager)['can_shutdown'])
        with self.assertRaises(ValueError):maintenance.storage_cleanup(self.manager,keys,plan['fingerprint'])
        self.manager.workers.clear();trash=self.data/'synthetic-trash';trash.mkdir()
        def move(argv,**kwargs):
            self.assertEqual(argv[1],'--trash-items')
            paths=json.loads(kwargs['input']);self.assertEqual(set(paths),{str(log),str(old)})
            for path in paths:Path(path).rename(trash/Path(path).name)
            from types import SimpleNamespace
            return SimpleNamespace(stdout=json.dumps({'moved':len(paths)}),returncode=0)
        with patch('maintenance.subprocess.run',side_effect=move),patch('maintenance.Path.is_file',autospec=True,side_effect=lambda p:True if p.name=='Workbench' else p.exists() and not p.is_dir()):
            result=maintenance.storage_cleanup(self.manager,keys,plan['fingerprint'])
        self.assertEqual(result['moved'],2);self.assertFalse(log.exists());self.assertFalse(old.exists())
        self.assertTrue(latest.exists());self.assertEqual(outside.read_text(),'external original')
        self.assertEqual((self.run/'result.md').read_text(),'original output');self.assertTrue((artifacts/'result.pdf').exists())
        self.assertEqual(self.manager.store.jobs()[self.job['id']]['result'],'result phrase')

if __name__=='__main__':unittest.main()
