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
    def test_history_pages_do_not_skip_events_and_archive_survives_reload(self):
        for i in range(455):
            self.manager.store.event(self.jid, {'kind': 'message', 'text': str(i)})
        all_events = self.manager.store.events(job=self.jid, limit=1000)
        page = self.manager.store.event_page(self.jid)
        self.assertEqual(len(page['events']), 200)
        self.assertTrue(page['has_older'])
        loaded = list(page['events'])
        while page['has_older']:
            page = self.manager.store.event_page(self.jid, before=page['events'][0]['id'])
            loaded = page['events'] + loaded
        self.assertEqual(loaded, all_events)
        forward = self.manager.store.event_page(self.jid, after=all_events[0]['id'])
        self.assertTrue(forward['has_newer'])
        self.assertEqual(forward['events'], all_events[1:201])
        with self.assertRaises(ValueError):
            self.manager.store.event_page(self.jid, after=1, before=2)
        self.job['status'] = 'running'
        with self.assertRaises(ValueError):
            self.manager.archive(self.jid, True)
        self.job['status'] = 'blocked'
        self.manager.domains[self.jid] = self.job['domain']
        with self.assertRaises(ValueError):
            self.manager.archive(self.jid, True)
        self.manager.domains.clear()
        self.manager.archive(self.jid, True)
        self.assertTrue(self.manager.store.jobs()[self.jid]['archived'])
        self.manager.archive(self.jid, False)
        self.assertFalse(self.manager.store.jobs()[self.jid]['archived'])
        self.assertNotIn('result', self.manager.public_jobs(summary=True)[0])

    def test_export_preserves_result_decisions_and_source_limits(self):
        import io
        import zipfile
        key = self.event()
        workflows.decide(self.manager, self.jid, {'key': key, 'decision': 'defer', 'reason': '자료 확인 대기'})
        self.job.update(result='합성 결과\n[출처](https://example.org/paper)', review_invalidated=True,
                        required_files=[str(self.project / 'sample.md')])
        raw, mime = workflows.export_result(self.manager, self.jid)
        self.assertEqual(mime, 'application/zip')
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            self.assertEqual(set(archive.namelist()), {'report.md', 'reviews.json', 'decisions.json', 'sources.json'})
            report = archive.read('report.md').decode()
            self.assertIn(self.job['result'], report)
            self.assertIn('자료 확인 대기', report)
            self.assertIn('검토 무효화: True', report)
            self.assertNotIn(self.manager.token, report)
            self.assertEqual(json.loads(archive.read('sources.json'))['reported_links'], ['https://example.org/paper'])
        with self.assertRaises(ValueError):
            workflows.export_result(self.manager, self.jid, '../bad')

    def test_workspace_http_paging_export_and_archive_require_auth(self):
        import threading
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen
        from app import Handler, ThreadingHTTPServer
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.manager.port = server.server_address[1]
        server.manager = self.manager
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        base = '/api/jobs/' + self.jid
        def get(path, body=None, auth=True):
            headers = {'Origin': self.manager.origin, 'Content-Type': 'application/json'}
            if auth: headers['Authorization'] = 'Bearer ' + self.manager.token
            data = None if body is None else json.dumps(body).encode()
            return urlopen(Request(self.manager.origin + path, data=data, headers=headers), timeout=3)
        try:
            for path, body in [(base+'/export', None), (base+'/history', None), (base+'/archive', {'archived': True})]:
                with self.assertRaises(HTTPError) as error: get(path, body, False)
                self.assertEqual(error.exception.code, 403)
                error.exception.close()
            with get(base+'?paged=1') as response: first = json.load(response)
            with get(base+'?paged=1&after='+str(first['events'][-1]['id'])+'&version='+first['version']) as response: second = json.load(response)
            self.assertNotIn('job', second)
            self.assertEqual(second['events'], [])
            with get(base+'/archive', {'archived': True}) as response: self.assertTrue(json.load(response)['ok'])
            with get(base+'/export?format=md') as response: self.assertIn(self.job['request'], response.read().decode())
            other = self.manager.create({'project': str(self.project), 'request': 'Another synthetic job'})
            self.manager.domains[self.jid] = self.job['domain']
            self.assertEqual(self.manager.guidance(other)['job'], self.jid)
        finally:
            self.manager.domains.clear()
            server.shutdown(); server.server_close(); thread.join(timeout=3)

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

    def test_instruction_delivery_completion_and_source_compare_boundaries(self):
        import io
        from unittest.mock import MagicMock
        job = self.job
        job.update(status='running', review='none')
        workflows.instruct(self.manager, self.jid, {'text': 'Synthetic additional direction'})
        self.assertEqual(self.manager.store.jobs()[self.jid]['instructions'][0]['status'], 'pending')
        for text in ('', None, 'x'*4001):
            with self.assertRaises(ValueError): workflows.instruct(self.manager, self.jid, {'text': text})
        proc = MagicMock(pid=12345, returncode=0)
        received = []
        proc.stdin = io.StringIO()
        proc.stdout = io.StringIO(json.dumps({'kind':'result','text':'Synthetic result'})+'\n')
        original_write = proc.stdin.write
        proc.stdin.write = lambda value: received.append(json.loads(value)) or original_write(value)
        with patch('app.subprocess.Popen', return_value=proc), patch('app.Job'), patch('app.git', return_value=None):
            self.manager.run(job)
        self.assertEqual(job['status'], 'completed', job.get('error'))
        self.assertIn('Synthetic additional direction', received[0]['prompt'])
        self.assertIn('Synthetic additional direction', received[0]['user_request'])
        self.assertEqual(job['instructions'][0]['status'], 'delivered')
        self.assertTrue(received[0]['readonly'])
        with self.assertRaises(ValueError): workflows.instruct(self.manager, self.jid, {'text':'after completion'})
        job['status'] = 'running'
        workflows.instruct(self.manager, self.jid, {'text': 'Late direction'})
        with self.assertRaises(ReviewBlocked): self.manager.update(job, status='completed')
        job['status'] = 'blocked'
        with patch('app.subprocess.Popen', side_effect=RuntimeError('Synthetic worker failure')), patch('app.Job'), patch('app.git', return_value=None):
            self.manager.run(job)
        self.assertEqual(job['status'], 'failed')
        self.assertFalse(job['work_done'])
        job['status'] = 'blocked'
        child = workflows.followup(self.manager,self.jid,{'purpose':'supplement'})
        self.manager.jobs[child['id']]['result'] = 'Synthetic amended result'
        compared = workflows.compare(self.manager,child['id'],self.jid)
        self.assertIn('+Synthetic amended result',compared['diff'])
        self.assertEqual(compared['before']['id'],self.jid)
        stranger = self.manager.create({'project':str(self.project),'request':'Unrelated synthetic job'})
        with self.assertRaises(ValueError): workflows.compare(self.manager,child['id'],stranger['id'])
        source = self.project/'source.txt'; source.write_text('Allowed source')
        outside = self.root/'outside.txt'; outside.write_text('Outside source')
        self.assertEqual(workflows.source_file(self.manager,self.jid,'source.txt'),source.resolve())
        with self.assertRaises(ValueError): workflows.source_file(self.manager,self.jid,str(outside))
        (self.project/'alias.txt').symlink_to(outside)
        with self.assertRaises(ValueError): workflows.source_file(self.manager,self.jid,'alias.txt')
        job['required_files']=[str(outside)]
        self.assertEqual(workflows.source_file(self.manager,self.jid,str(outside)),outside.resolve())

    def test_usage_keeps_provider_reports_without_double_count(self):
        for count in (100,200): self.manager.store.event(self.jid,{'kind':'usage','actor':'codex','usage':{'total':{'totalTokens':count}}})
        data=workflows.usage(self.manager,self.jid)
        self.assertEqual(len(data['records']),2); self.assertNotIn('total_tokens',data)


if __name__=='__main__': unittest.main()
