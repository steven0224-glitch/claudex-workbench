"""Offline boundary/state checks. Stubbed provider results here are not live-model proof."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from http.client import HTTPConnection
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import Manager, Handler, ThreadingHTTPServer, project_domain, overlaps, snapshot, delta, download_path, route, observed_level
from providers import redact


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / 'project'
        self.project.mkdir()
        self.opened = []
        self.manager = Manager(self.root / 'data', opener=self.opened.append)
        self.manager.launch = lambda _job: None

    def tearDown(self):
        self.manager.closing = True
        with self.manager.cv:
            self.manager.cv.notify_all()
        self.manager.store.db.close()
        self.temp.cleanup()

    def create(self, project=None, **values):
        created = self.manager.create({'project': str(project or self.project), 'request': '제공한 연구 자료 검토', 'kind': 'research', **values})
        return self.manager.jobs[created['id']]

    def test_routing_and_observed_escalation(self):
        self.assertEqual(route('research', '검토')[1:], ('claude', 'final'))
        self.assertEqual(route('code', '오타 수정')[1:], ('codex', 'none'))
        self.assertEqual(route('code', '배포 구조 설계')[2], 'full')
        self.assertEqual(route('research', '검토', 'codex')[1], 'codex')
        self.assertEqual(observed_level(['a.py', 'b.py'], 'none'), 'final')
        self.assertEqual(observed_level(['migrations/001.sql'], 'final'), 'full')

    def test_explicit_review_selection_is_respected(self):
        for kind in ('code', 'research', 'document'):
            for requested in ('none', 'final', 'full'):
                with self.subTest(kind=kind, review=requested):
                    self.assertEqual(route(kind, 'Synthetic task', 'codex', requested)[2], requested)
        # Actual risky changes still require review even with a lighter initial choice.
        self.assertEqual(observed_level(['deploy/config.yaml'], 'none'), 'full')

    def test_initial_budget_rejected_before_project_access(self):
        for review, calls in [('final', 1), ('full', 3), ('auto', 1)]:
            with self.subTest(review=review), patch('app.project_domain') as probe:
                with self.assertRaisesRegex(ValueError, '최소.*단계'):
                    self.create(review=review, limits={'calls': calls})
                probe.assert_not_called()
        self.assertEqual(len(self.manager.jobs), 0)
        for review, calls in [('none', 1), ('final', 2), ('full', 4), ('full', 0)]:
            with self.subTest(review=review, calls=calls):
                self.assertEqual(self.create(review=review, limits={'calls': calls})['review'], review)

    def test_git_timeout_returns_actionable_http_error_without_job(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.manager.port = server.server_address[1]
        server.manager = self.manager
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        conn = HTTPConnection('127.0.0.1', self.manager.port, timeout=3)
        headers = {'Origin': self.manager.origin, 'Content-Type': 'application/json',
                   'Authorization': 'Bearer ' + self.manager.token}
        try:
            with patch('app.subprocess.run', side_effect=subprocess.TimeoutExpired('git', 5)) as run:
                conn.request('POST', '/api/jobs', json.dumps({'project': str(self.project),
                    'request': 'Synthetic task', 'kind': 'document', 'review': 'none'}), headers)
                with conn.getresponse() as response:
                    self.assertEqual(response.status, 400)
                    self.assertIn('폴더', json.load(response)['error'])
                self.assertEqual(run.call_args.kwargs['timeout'], 5)
                self.assertEqual(len(self.manager.jobs), 0)
        finally:
            conn.close(); server.shutdown(); server.server_close(); thread.join(timeout=3)

    def test_git_siblings_and_mixed_parent_overlap(self):
        subprocess.run(['git', 'init', str(self.project)], check=True, capture_output=True)
        a, b = self.project / 'a', self.project / 'b'
        a.mkdir(); b.mkdir()
        _, domain_a = project_domain(str(a))
        _, domain_b = project_domain(str(b))
        self.assertEqual(domain_a, domain_b)
        self.assertTrue(overlaps(str(self.root), domain_a))
        with self.assertRaises(ValueError):
            project_domain(str(self.project), app_root=a)

    def test_dirty_baseline_and_observed_delta(self):
        p = self.project / 'a.txt'
        p.write_text('already edited by the user', encoding='utf-8')
        before = snapshot(self.project, self.root / 'before')
        p.write_text('already edited by the user\napp change', encoding='utf-8')
        after = snapshot(self.project, self.root / 'after')
        self.assertEqual(delta(before, after), ['a.txt'])
        self.assertEqual(Path(before['files']['a.txt']['copy']).read_text(), 'already edited by the user')

    def test_artifact_escape_and_hardlink(self):
        artifacts = self.root / 'artifacts'; artifacts.mkdir()
        (artifacts / 'report.md').write_text('ok')
        self.assertEqual(download_path(artifacts, 'report.md').name, 'report.md')
        with self.assertRaises(ValueError):
            download_path(artifacts, '../project/a.txt')
        private = self.root / 'private.txt'; private.write_text('private')
        os.link(private, artifacts / 'link.txt')
        with self.assertRaises(ValueError):
            download_path(artifacts, 'link.txt')

    def test_stale_questions_and_restart(self):
        job = self.create()
        self.manager.update(job, status='running')
        self.manager.store.question(job['id'], {'id': 'q', 'question_type': 'input', 'message': 'old'})
        restarted = Manager(self.root / 'data', opener=self.opened.append)
        try:
            self.assertEqual(restarted.jobs[job['id']]['status'], 'interrupted')
            self.assertEqual(restarted.store.questions(), [])
            with self.assertRaises(ValueError):
                restarted.store.answer(job['id'], 'q', {'text': 'stale'})
        finally:
            restarted.store.db.close()

    def test_question_wait_frees_slot_not_domain_and_answer_once(self):
        self.manager.limit = 1
        first = self.create()
        second_root = self.root / 'other'; second_root.mkdir()
        second = self.create(second_root)
        self.manager.acquire(first)
        fake = type('InputSink', (), {'stdin': io.StringIO()})()
        errors = []
        def ask():
            try:
                self.manager.human(first, {'id': 'question', 'question_type': 'input', 'message': 'choose'}, fake)
            except Exception as exc:
                errors.append(exc)
        thread = threading.Thread(target=ask); thread.start()
        deadline = time.monotonic() + 3
        while first['status'] != 'waiting' and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(first['status'], 'waiting')
        self.assertIn(first['id'], self.manager.domains)
        self.manager.acquire(second)
        self.manager.store.answer(first['id'], 'question', {'text': 'choice'})
        with self.assertRaises(ValueError):
            self.manager.store.answer(first['id'], 'question', {'text': 'duplicate'})
        time.sleep(.05)
        self.assertEqual(fake.stdin.getvalue(), '')
        with self.manager.cv:
            self.manager.compute.discard(second['id'])
            self.manager.cv.notify_all()
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(json.loads(fake.stdin.getvalue())['answer']['text'], 'choice')

    def test_pairing_and_reopen_do_not_interrupt_jobs(self):
        job = self.create(); self.manager.update(job, status='waiting')
        self.manager.reopen()
        nonce = self.opened[-1].split('#pair=')[1]
        token = self.manager.pair(nonce)
        with self.assertRaises(ValueError): self.manager.pair(nonce)
        self.manager.last_open = 0
        self.manager.reopen()
        second = self.manager.pair(self.opened[-1].split('#pair=')[1])
        self.assertEqual(token, second)
        self.assertEqual(job['status'], 'waiting')

    def test_review_revise_never_completes(self):
        job = self.create()
        self.manager.stage = lambda *_args, **_kwargs: 'OFFLINE TEST STUB'
        self.manager.inspect = lambda *_args: {'verdict': 'REVISE', 'summary': 'missing evidence', 'findings': []}
        self.manager.run(job)
        self.assertEqual(job['status'], 'blocked')
        self.assertEqual(job['error'], 'missing evidence')
        self.assertNotIn(job['id'], self.manager.domains)

    def test_unplanned_high_impact_change_blocks_delivery(self):
        job = self.create(kind='code', request='표시 문구 개선')
        def stage(*_args, **_kwargs):
            (self.project / 'config.json').write_text('{}')
            return 'OFFLINE TEST STUB'
        self.manager.stage = stage
        self.manager.run(job)
        self.assertEqual(job['status'], 'blocked')
        self.assertIn('사전 검토', job['error'])

    def test_http_token_origin_and_bootstrap(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.manager.port = server.server_address[1]
        server.manager = self.manager
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        def request(path, body=None, headers=None):
            hdr = {'Origin': self.manager.origin, **(headers or {})}
            data = None if body is None else json.dumps(body).encode()
            if data is not None: hdr['Content-Type'] = 'application/json'
            return urlopen(Request(self.manager.origin + path, data=data, headers=hdr), timeout=3)
        try:
            with request('/') as response:
                self.assertNotIn(self.manager.token.encode(), response.read())
            with self.assertRaises(HTTPError) as err: request('/api/jobs')
            self.assertEqual(err.exception.code, 403)
            auth = {'Authorization': 'Bearer ' + self.manager.token}
            with request('/api/jobs', headers=auth) as response:
                self.assertEqual(json.load(response)['jobs'], [])
            with self.assertRaises(HTTPError): request('/api/settings', {'limit': 3}, {**auth, 'Origin': 'http://127.0.0.1:3000'})
            with self.assertRaises(HTTPError): request('/api/jobs', headers={**auth, 'Sec-Fetch-Site': 'same-site'})
            with self.assertRaises(HTTPError): request('/api/settings', {'limit': True}, auth)
            with request('/api/reopen', {}) as response:
                raw = response.read()
                self.assertNotIn(self.manager.token.encode(), raw)
                self.assertNotIn(self.manager.nonce.encode(), raw)
            with request('/') as response:
                raw = response.read()
                self.assertNotIn(self.manager.token.encode(), raw)
                self.assertNotIn(self.manager.nonce.encode(), raw)
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=3)

    def test_rejected_post_body_does_not_poison_keep_alive(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.manager.port = server.server_address[1]
        server.manager = self.manager
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        conn = HTTPConnection('127.0.0.1', self.manager.port, timeout=3)
        hdr = {'Origin': self.manager.origin, 'Content-Type': 'application/json'}
        try:
            conn.request('POST', '/api/jobs', json.dumps({'request': 'sent before pairing'}), {**hdr, 'Authorization': 'Bearer stale'})
            with conn.getresponse() as response:
                self.assertEqual(response.status, 403)
                response.read()
            conn.request('POST', '/api/settings', json.dumps({'limit': 2}), {**hdr, 'Authorization': 'Bearer ' + self.manager.token})
            with conn.getresponse() as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(json.load(response), {'limit': 2})
        finally:
            conn.close(); server.shutdown(); server.server_close(); thread.join(timeout=3)

    def test_secret_shaped_fields_are_redacted(self):
        self.assertEqual(redact({'api_key': 'value', 'usage': {'input_tokens': 42}}), {'api_key': '[redacted]', 'usage': {'input_tokens': 42}})



if __name__ == '__main__':
    unittest.main()
