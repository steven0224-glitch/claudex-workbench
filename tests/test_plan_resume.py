"""Synthetic coverage for retry costs and bounded accessibility diagnostics."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import test_app
from app import ReviewBlocked
import providers


class PlanResumeTests(unittest.TestCase):
    setUp = test_app.WorkbenchTests.setUp
    tearDown = test_app.WorkbenchTests.tearDown
    create = test_app.WorkbenchTests.create

    def test_failed_review_reuses_only_unchanged_persisted_plan(self):
        for changed in ('none', 'source', 'external'):
            with self.subTest(changed=changed):
                source = self.project / 'fixture.txt'
                source.write_text('source', encoding='utf-8')
                external = self.root / 'reference.txt'
                external.write_text('reference', encoding='utf-8')
                job = self.create(kind='code', review='full', required_files=[str(external)])
                calls = []
                self.manager.stage = lambda _job, phase, *_a, **_kw: calls.append(phase) or ('PLAN' if phase == 'plan' else 'RESULT')
                self.manager.inspect = Mock(side_effect=ReviewBlocked('Synthetic accessibility failure'))
                self.manager.run(job)
                self.assertEqual(job['status'], 'blocked')
                self.assertEqual(job.get('plan_review_count', 0), 0)
                # Simulate reloading the durable record, not reusing the mutable object.
                job = self.manager.store.jobs()[job['id']]
                self.manager.jobs[job['id']] = job
                if changed == 'source':
                    source.write_text('changed source', encoding='utf-8')
                if changed == 'external':
                    external.write_text('changed external reference', encoding='utf-8')
                self.manager.inspect = lambda *_a: {'verdict': 'APPROVED', 'summary': 'Synthetic review', 'findings': []}
                self.manager.resume(job['id'])
                self.manager.run(job)
                self.assertEqual(job['status'], 'completed')
                self.assertEqual(calls.count('plan'), 1 if changed == 'none' else 2)
                self.assertEqual(job['plan_review_count'], 1)
                self.assertIsNone(job['pending_plan_review'])

    def test_revise_regenerates_plan_with_feedback(self):
        job = self.create(kind='code', review='full')
        prompts = []
        def stage(_job, phase, prompt, **_kw):
            if phase == 'plan':
                prompts.append(prompt)
            return 'SYNTHETIC'
        self.manager.stage = stage
        self.manager.inspect = Mock(side_effect=[
            {'verdict': 'REVISE', 'summary': 'add failure case', 'findings': []},
            {'verdict': 'APPROVED', 'summary': 'synthetic', 'findings': []},
            {'verdict': 'APPROVED', 'summary': 'synthetic', 'findings': []}])
        self.manager.run(job)
        self.assertEqual(job['status'], 'completed')
        self.assertEqual(len(prompts), 2)
        self.assertIn('add failure case', prompts[1])
        self.assertEqual(job['plan_review_count'], 2)

    def test_many_missing_files_have_bounded_message_and_complete_receipt(self):
        artifacts = self.root / 'artifacts'
        artifacts.mkdir()
        paths = [str(self.project / (f'{i}-' + 'x' * 180 + '.md')) for i in range(100)]
        cfg = {'provider': 'claude', 'project': str(self.project), 'packet': paths[0],
            'review_dir': str(self.root / 'review'), 'artifact_dir': str(artifacts), 'preflight_files': paths}
        with patch('providers.emit'):
            error = asyncio.run(providers.review_preflight(cfg, None))
        self.assertLess(len(error), 6500)
        self.assertIn('100건', error)
        self.assertIn('preflight.json', error)
        report = json.loads(next(artifacts.glob('_claudex-preflight-*.json')).read_text(encoding='utf-8'))
        self.assertEqual([r['path'] for r in report['files']], paths)
        self.assertTrue(all(r.get('error') for r in report['files']))

    def test_empty_codex_home_keeps_native_settings_and_timeout_kills_worker(self):
        home = self.root / 'home'
        (home / '.codex').mkdir(parents=True)
        (home / '.codex/claudex-review.config.toml').write_text('', encoding='utf-8')
        cfg = {'provider': 'codex', 'project': str(self.project), 'packet': str(self.project / 'fixture.md'), 'review_dir': str(self.root / 'review')}
        proc = SimpleNamespace(returncode=None, communicate=AsyncMock(side_effect=asyncio.TimeoutError()), kill=Mock(), wait=AsyncMock())
        spawn = AsyncMock(return_value=proc)
        runner = SimpleNamespace(cli_prefix=lambda *_a: ['synthetic-codex'])
        with patch.dict('os.environ', {'CODEX_HOME': ''}), patch.object(Path, 'home', return_value=home), patch('providers.emit'), patch('providers.cli_path', return_value='fixture'), patch('providers.asyncio.create_subprocess_exec', spawn):
            error = asyncio.run(providers.review_preflight(cfg, runner))
        self.assertEqual(spawn.call_args.args[:2], ('synthetic-codex', 'sandbox'))
        self.assertNotIn('claudex-review', spawn.call_args.args)
        self.assertIn('120초', error)
        proc.kill.assert_called_once()
        proc.wait.assert_awaited_once()
        self.assertTrue((self.root / 'review/preflight.json').is_file())

    def test_download_copy_failure_preserves_gate_and_primary_receipt(self):
        artifacts = self.root / 'artifacts'
        artifacts.mkdir()
        packet = self.project / 'packet.md'
        packet.write_text('synthetic', encoding='utf-8')
        cfg = {'provider': 'claude', 'project': str(self.project), 'packet': str(packet),
            'review_dir': str(self.root / 'review'), 'artifact_dir': str(artifacts)}
        open_file = Path.open
        def locked_copy(path, *args, **kwargs):
            if path.parent == artifacts and path.name.startswith('_claudex-preflight-'):
                raise PermissionError('synthetic locked download copy')
            return open_file(path, *args, **kwargs)
        for missing in (False, True):
            cfg['preflight_files'] = [str(self.project / 'missing.md' if missing else packet)]
            with patch.object(Path, 'open', autospec=True, side_effect=locked_copy), patch('providers.emit') as emit:
                error = asyncio.run(providers.review_preflight(cfg, None))
            self.assertTrue((self.root / 'review/preflight.json').is_file())
            self.assertTrue(any('다운로드 사본' in c.kwargs.get('text', '') for c in emit.call_args_list))
            if missing:
                self.assertIn(str(self.root / 'review/preflight.json'), error)
                self.assertIn('missing.md', error)
            else:
                self.assertIsNone(error)

    def test_access_receipt_is_not_a_deliverable_or_required_evidence(self):
        job = self.create()
        artifacts = self.manager.data / 'runs' / job['id'] / 'artifacts'
        artifacts.mkdir(parents=True)
        (artifacts / 'result.md').write_text('synthetic', encoding='utf-8')
        (artifacts / 'preflight.json').write_text('user deliverable', encoding='utf-8')
        diagnostic = artifacts / '_claudex-preflight-fixture.json'
        diagnostic.write_text('{}', encoding='utf-8')
        def stage(_job, _phase, **cfg):
            self.assertNotIn(str(diagnostic), cfg['preflight_files'])
            self.assertNotIn(diagnostic.name, Path(cfg['packet']).read_text(encoding='utf-8'))
            self.assertIn(str(artifacts / 'preflight.json'), cfg['preflight_files'])
            return json.dumps({'verdict': 'APPROVED', 'summary': 'synthetic', 'findings': []})
        self.manager.stage = stage
        state = {'files': {}, 'limitations': []}
        self.manager.inspect(job, 'PLAN', state, state, 'final')
        self.assertTrue((artifacts / 'preflight.json').exists())

    def test_each_receipt_keeps_its_history_and_preserves_user_filename(self):
        artifacts = self.root / 'artifacts'
        artifacts.mkdir()
        user_file = artifacts / 'preflight.json'
        user_file.write_text('user output', encoding='utf-8')
        packet = self.project / 'packet.md'
        packet.write_text('synthetic', encoding='utf-8')
        cfg = {'provider': 'claude', 'project': str(self.project), 'packet': str(packet),
            'review_dir': str(self.root / 'review'), 'artifact_dir': str(artifacts)}
        first_bytes = None
        for index in range(2):
            cfg['preflight_files'] = [str(self.project / f'missing-{index}.md')]
            with patch('providers.emit'):
                message = asyncio.run(providers.review_preflight(cfg, None))
            files = set(artifacts.glob('_claudex-preflight-*.json'))
            self.assertEqual(len(files), index + 1)
            if index == 0:
                first = next(iter(files))
                first_bytes = first.read_bytes()
                self.assertIn(first.name, message)
            else:
                self.assertIn(next(iter(files - {first})).name, message)
                self.assertEqual(first.read_bytes(), first_bytes)
            self.assertIn(str(self.root / 'review/preflight.json'), message)
            self.assertEqual(user_file.read_text(encoding='utf-8'), 'user output')


if __name__ == '__main__':
    unittest.main()
