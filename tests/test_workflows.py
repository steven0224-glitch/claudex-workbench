"""Synthetic local workflow regression checks; no paid providers or research files."""
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import subprocess

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import Manager, snapshot, ReviewBlocked
import workflows


class WorkflowTests(unittest.TestCase):
    def test_chat_messages_deduplicate_chain_and_preserve_permissions(self):
        self.job.update(status='running', phase='work', execution={'claude': {'model': 'fable', 'effort': 'medium'}})
        first = workflows.chat_message(self.manager, self.jid, {'text':'Check the next calculation', 'message_id':'a'*32})
        retry = workflows.chat_message(self.manager, self.jid, {'text':'Check the next calculation', 'message_id':'a'*32})
        self.assertEqual(first['id'], retry['id'])
        second = workflows.chat_message(self.manager, self.jid, {'text':'Summarize the limitations', 'message_id':'b'*32})
        self.assertEqual(second['depends_on'], first['id'])
        self.assertEqual(first['depends_on'], self.jid)
        self.assertTrue(first['require_parent_success'])
        self.assertFalse(first['allow_edit'])
        self.assertEqual(first['execution']['claude']['model'], 'fable')
        with self.assertRaises(ValueError):
            workflows.chat_message(self.manager, self.jid, {'text':'Changed content', 'message_id':'a'*32})
        with self.assertRaises(ValueError):
            workflows.chat_message(self.manager, self.jid, {'text':'  ', 'message_id':'c'*32})
        self.job['status']='failed'
        with self.assertRaises(ReviewBlocked):
            self.manager.acquire(self.manager.jobs[first['id']])
        self.assertNotIn(first['id'], self.manager.domains)
        self.job['status']='running'
        def finish_parent(_):
            self.assertNotIn(first['id'], self.manager.domains)
            self.job['status']='completed'
        with patch.object(self.manager.cv, 'wait', side_effect=finish_parent) as wait:
            self.manager.acquire(self.manager.jobs[first['id']])
            wait.assert_called_once()
        self.assertIn(first['id'], self.manager.domains)

    def test_conversation_includes_science_and_children_but_not_other_projects(self):
        sid=workflows.science(self.manager,self.jid,{'action':'prepare'})['handoff']['id']
        workflows.science(self.manager,self.jid,{'action':'return','id':sid,'text':'Synthetic science result'})
        child=workflows.science(self.manager,self.jid,{'action':'continue','id':sid})['child_id']
        unrelated=self.manager.create({'request':'Unrelated private request','project':str(self.project),'kind':'document'})
        self.manager.store.event(child,{'kind':'message','actor':'claude','text':'Synthetic synthesis'})
        self.manager.store.event(child,{'kind':'tool_result','content':'Do not show raw tool logs'})
        data=workflows.conversation(self.manager,child)
        self.assertEqual(data['root'],self.jid)
        self.assertEqual({r['job']['id'] for r in data['jobs']},{self.jid,child})
        self.assertNotIn(unrelated['id'],{r['job']['id'] for r in data['jobs']})
        self.assertEqual(data['science'][0]['text'],'Synthetic science result')
        self.assertEqual([e['kind'] for r in data['jobs'] for e in r['events']],['message'])
        result=self.root/'data'/'runs'/self.jid/'artifacts'/('science-result-'+sid+'.md')
        result.write_text('Changed externally',encoding='utf-8')
        self.assertEqual(workflows.conversation(self.manager,child)['science'][0]['kind'],'failure')

    def test_science_status_and_launch_failures(self):
        with patch.object(Path, 'is_file', return_value=False):
            self.assertEqual(workflows.science_app('status')['state'], 'missing')
        with patch.object(Path, 'is_file', return_value=True), patch('workflows.subprocess.run') as run:
            run.return_value.stdout = '{"running":false}'
            self.assertEqual(workflows.science_app('status')['state'], 'stopped')
            run.side_effect = [subprocess.CompletedProcess([],0,'{"running":false}'),
                               subprocess.CompletedProcess([],0,''),
                               subprocess.CompletedProcess([],0,'{"running":true}')]
            self.assertEqual(workflows.science_app('open')['state'], 'running')
            self.assertEqual(run.call_args_list[-2].args[0][1:], ['serve','--detached'])
            run.side_effect = subprocess.TimeoutExpired('science',15)
            self.assertEqual(workflows.science_app('open')['state'], 'unknown')
            run.side_effect = subprocess.CalledProcessError(1,'science',stderr='private login URL')
            result = workflows.science_app('status')
            self.assertEqual(result['state'], 'error')
            self.assertNotIn('private login URL',result['message'])
            run.side_effect = None; run.return_value.stdout = '{"running":"false"}'
            self.assertEqual(workflows.science_app('status')['state'], 'error')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / 'project'; self.project.mkdir()
        self.manager = Manager(self.root / 'data', opener=lambda _: None)
        self.manager.launch = lambda _: None
        created = self.manager.create({'request': 'Review sample text', 'project': str(self.project), 'kind': 'document'})
        self.job = self.manager.jobs[created['id']]; self.jid = created['id']
        self.job['status'] = 'blocked'

    def test_science_handoff_preserves_result_and_deduplicates_child(self):
        prepared = workflows.science(self.manager, self.jid, {'action':'prepare', 'request':'Check calculations'})
        sid = prepared['handoff']['id']
        self.assertIn('Check calculations', prepared['packet'])
        self.assertNotIn('child_id', self.job['science_handoffs'][0])
        with self.assertRaises(ValueError):
            workflows.science(self.manager, self.jid, {'action':'continue', 'id':sid})
        returned = workflows.science(self.manager, self.jid, {'action':'return', 'id':sid, 'text':'Analysis with sources'})
        with self.assertRaises(ValueError):
            workflows.science(self.manager, self.jid, {'action':'return', 'id':sid, 'text':'Overwrite'})
        child = workflows.science(self.manager, self.jid, {'action':'continue', 'id':sid})['child_id']
        self.assertEqual(workflows.science(self.manager, self.jid, {'action':'continue', 'id':sid})['child_id'], child)
        j = self.manager.jobs[child]
        self.assertEqual((j['lead'],j['review'],j['allow_edit']), ('claude','final',False))
        self.assertEqual(j['parent_id'], self.jid)
        self.assertTrue(any(returned['handoff']['result_file'] in f for f in j['required_files']))

    def tearDown(self):
        self.manager.store.db.close(); self.temp.cleanup()

    def test_science_continues_maximum_request_and_evidence_list(self):
        self.job['request'] = 'x' * 16000
        self.job['required_files'] = [str(self.project / f'source-{i}.md') for i in range(100)]
        sid = workflows.science(self.manager,self.jid,{'action':'prepare'})['handoff']['id']
        workflows.science(self.manager,self.jid,{'action':'return','id':sid,'text':'Synthetic analysis'})
        child = self.manager.jobs[workflows.science(self.manager,self.jid,{'action':'continue','id':sid})['child_id']]
        self.assertEqual(len(child['required_files']),102)
        self.assertTrue(set(self.job['required_files']).issubset(child['required_files']))
        original = next(Path(p) for p in child['required_files'] if Path(p).name.startswith('science-original-'))
        self.assertEqual(original.read_text(encoding='utf-8'),self.job['request'])
        self.assertLessEqual(len(child['request']),16000)

    def event(self):
        self.manager.store.event(self.jid, {'kind': 'review', 'actor': 'codex', 'review': {'verdict': 'REVISE', 'findings': [{'id': 'R1', 'path': 'sample.md', 'evidence': 'Missing context', 'fix': 'Add context'}]}})
        return workflows.findings(self.manager, self.jid)[0]['key']

    def prepared_change(self):
        folder = self.manager.data / 'runs' / self.jid; folder.mkdir(parents=True)
        p=self.project/'sample.md'; p.write_text('before\n',encoding='utf-8')
        before=snapshot(self.project,folder/'baseline-copies')
        p.write_text('after\n',encoding='utf-8')
        after=snapshot(self.project,folder/'final-copies')
        (folder/'baseline.json').write_text(json.dumps(before),encoding='utf-8')
        (folder/'observed-manifest.json').write_text(json.dumps({'baseline':before,'current':after}),encoding='utf-8')
        return p

    def test_decision_then_followup_scope_and_parent_persist(self):
        key=self.event()
        with self.assertRaises(ValueError): workflows.decide(self.manager,self.jid,{'key':key,'decision':'reject'})
        workflows.decide(self.manager,self.jid,{'key':key,'decision':'accept','reason':'Source agrees'})
        with self.assertRaises(ValueError): workflows.followup(self.manager,self.jid,{'purpose':'fix'})
        child=workflows.followup(self.manager,self.jid,{'purpose':'fix','allow_edit':True})
        self.assertEqual(child['parent_id'],self.jid)
        self.assertEqual(child['accepted_findings'],[key])
        self.assertTrue(child['allow_edit'])
        self.assertIn('sample.md',child['request'])
        self.assertEqual(self.manager.store.jobs()[child['id']]['parent_id'],self.jid)
        self.assertEqual(self.job['status'],'blocked')

    def test_recheck_is_readonly_opposite_provider(self):
        child=workflows.followup(self.manager,self.jid,{'purpose':'recheck'})
        self.assertFalse(child['allow_edit']); self.assertEqual(child['lead'],'codex')

    def test_restore_rejects_external_change_then_preserves_backup(self):
        p=self.prepared_change(); preview=workflows.changes(self.manager,self.jid,'sample.md')
        self.assertIn('-before',preview['diff']); self.assertTrue(preview['restorable'])
        p.write_text('outside edit',encoding='utf-8')
        with self.assertRaises(ValueError): workflows.restore(self.manager,self.jid,{'path':'sample.md','expected':preview['expected']})
        self.assertEqual(p.read_text(),'outside edit')
        p.write_text('after\n',encoding='utf-8')
        workflows.restore(self.manager,self.jid,{'path':'sample.md','expected':preview['expected']})
        self.assertEqual(p.read_text(),'before\n'); self.assertTrue(self.job['review_invalidated'])
        backups=list((self.manager.data/'runs'/self.jid/'restore-backups').iterdir())
        self.assertEqual(backups[0].read_text(),'after\n')
        with self.assertRaises(ValueError): workflows.changes(self.manager,self.jid,'../outside')

    def test_restore_blocked_while_project_in_use(self):
        self.prepared_change(); self.manager.domains['other']=self.job['domain']
        with self.assertRaises(ValueError): workflows.restore(self.manager,self.jid,{'path':'sample.md'})

    def test_evidence_version_change(self):
        p=self.prepared_change(); self.assertFalse(workflows.evidence(self.manager,self.jid)['stale'])
        p.write_text('new version',encoding='utf-8')
        self.assertTrue(workflows.evidence(self.manager,self.jid)['stale'])

    def test_limits_no_launch_and_timeout_uses_existing_stop(self):
        with self.assertRaises(ValueError): workflows.limits({'minutes':True})
        self.job.update(limits={'calls':1,'minutes':1},stage_calls=1)
        with self.assertRaises(ReviewBlocked): self.manager.stage(self.job,'work','never launch')
        now=time.monotonic();self.job.update(status='running',active_seconds=50)
        self.manager.workers[self.jid]={'started':now-11,'last_output':now,'seen_output':True}
        stopped=[]; self.manager.stop=lambda jid,reason:stopped.append((jid,reason))
        self.manager.check_timeouts(now);self.assertEqual(stopped[0][0],self.jid)

    def test_usage_keeps_provider_reports_without_double_count(self):
        for count in (100,200): self.manager.store.event(self.jid,{'kind':'usage','actor':'codex','usage':{'total':{'totalTokens':count}}})
        data=workflows.usage(self.manager,self.jid)
        self.assertEqual(len(data['records']),2); self.assertNotIn('total_tokens',data)


if __name__=='__main__': unittest.main()
