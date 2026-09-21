"""Offline evidence gates and persisted recovery regressions; synthetic files only."""
import asyncio
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import test_app
from app import snapshot, review_fingerprint
import providers
from preflight import check_files


class EvidenceRecoveryTests(unittest.TestCase):
    setUp = test_app.WorkbenchTests.setUp
    tearDown = test_app.WorkbenchTests.tearDown
    create = test_app.WorkbenchTests.create

    def pending(self, verdict='APPROVED'):
        job = self.create()
        folder = self.manager.data / 'runs' / job['id']
        artifacts = folder / 'artifacts'
        artifacts.mkdir(parents=True)
        (artifacts / 'result.md').write_bytes(b'REPORT\r\n')
        state = snapshot(job['domain'], folder / 'baseline-copies')
        (folder / 'baseline.json').write_text(json.dumps(state), encoding='utf-8')
        value = {'verdict': verdict, 'summary': 'Synthetic review', 'findings': [{'id': 'R1'}] if verdict == 'REVISE' else []}
        (artifacts / 'final-review.json').write_text(json.dumps(value), encoding='utf-8')
        job.update(status='failed', work_done=True, result='REPORT\r\n', final_review_count=2, final_review_limit=2,
            pending_final_review={'verdict': value, 'fingerprint': review_fingerprint(state, job.get('result') or 'REPORT\r\n')})
        return job, artifacts, value

    def test_stalled_recovery_clears_pending_extension(self):
        job, _, verdict = self.pending('REVISE')
        job['last_findings'] = json.dumps(verdict['findings'], ensure_ascii=False, sort_keys=True)
        self.manager.stage = lambda *_a, **_kw: self.fail('Must not call a model')
        self.manager.resume(job['id'], extend_review=True)
        self.manager.run(job)
        saved = self.manager.store.jobs()[job['id']]
        self.assertTrue(saved['review_stalled'])
        self.assertFalse(saved['extension_pending'])
        self.assertEqual(saved['final_review_limit'], 2)

    def test_missing_and_corrupt_report_invalidate_before_fresh_review(self):
        for corrupt in (False, True):
            with self.subTest(corrupt=corrupt):
                job, artifacts, _ = self.pending()
                report = artifacts / 'result.md'
                if corrupt:
                    report.write_bytes(b'\xff\xfe')
                else:
                    report.unlink()
                self.manager.stage = lambda *_a, **_kw: self.fail('DB report should be preserved')
                self.manager.inspect = lambda *_a: self.fail('Capped review must not run')
                self.manager.resume(job['id'])
                self.manager.run(job)
                saved = self.manager.store.jobs()[job['id']]
                self.assertEqual(saved['status'], 'blocked')
                self.assertIsNone(saved['pending_final_review'])
                self.assertTrue(saved['review_invalidated'])
                self.assertEqual(saved['final_review_count'], 2)
                self.assertEqual(report.read_bytes(), b'REPORT\r\n')
                if corrupt:
                    self.assertEqual(next(artifacts.glob('result-unreadable-*.bin')).read_bytes(), b'\xff\xfe')
                self.assertIsNotNone(self.manager.extension_review(job))
                self.manager.inspect = lambda *_a: {'verdict': 'APPROVED', 'summary': 'Fresh synthetic review', 'findings': []}
                self.manager.resume(job['id'], extend_review=True)
                self.manager.run(job)
                self.assertEqual(job['status'], 'completed')
                self.assertEqual(job['final_review_count'], 3)

    def test_invalidated_revise_does_not_enter_repeat_comparison(self):
        job = self.create(kind='code', review='final')
        source = self.project / 'fixture.txt'
        source.write_text('before', encoding='utf-8')
        verdict = {'verdict': 'REVISE', 'summary': 'Synthetic finding', 'findings': [{'id': 'R1'}]}
        self.manager.stage = lambda *_a, **_kw: 'REPORT'
        def inspect(*_a):
            source.write_text('external edit', encoding='utf-8')
            return verdict
        self.manager.inspect = inspect
        self.manager.run(job)
        self.assertTrue(job['review_invalidated'])
        self.assertIsNone(job.get('last_findings'))
        self.manager.inspect = lambda *_a: verdict
        self.manager.resume(job['id'])
        self.manager.run(job)
        self.assertFalse(job['review_stalled'])
        self.assertEqual(job['final_review_count'], 2)

    def test_preflight_failure_blocks_before_count_or_verdict(self):
        job = self.create(required_files=[str(self.project / 'missing.txt')])
        def stage(_job, phase, *_a, **kw):
            if phase == 'work':
                return 'REPORT'
            self.assertIn(str(self.project / 'missing.txt'), kw['preflight_files'])
            return json.dumps({'preflight_failed': 'missing.txt: FileNotFoundError'})
        self.manager.stage = stage
        self.manager.run(job)
        self.assertEqual(job['status'], 'blocked')
        self.assertIn('missing.txt', job['error'])
        self.assertEqual(job.get('final_review_count', 0), 0)
        self.assertFalse((self.manager.data / 'runs' / job['id'] / 'artifacts/final-review.json').exists())

    def test_real_os_preflight_missing_file_never_starts_runner(self):
        cfg = {'provider': 'claude', 'lead': 'codex', 'project': str(self.project),
            'packet': str(self.project / 'missing.md'), 'review_dir': str(self.root / 'review')}
        runner_calls = []
        real_spawn = asyncio.create_subprocess_exec
        async def spawn(*args, **kwargs):
            runner_calls.append(args)
            return await real_spawn(*args, **kwargs)
        with patch('providers.cli_path', return_value=__file__), patch('providers.emit'), patch('providers.asyncio.create_subprocess_exec', side_effect=spawn):
            result = json.loads(asyncio.run(providers.review(cfg)))
        self.assertIn('FileNotFoundError', result['preflight_failed'])
        self.assertEqual(len(runner_calls), 1)
        self.assertIn('preflight.py', ' '.join(runner_calls[0]))
        existing = self.project / 'ok.txt'
        existing.write_bytes(b'fixture')
        self.assertTrue(check_files([str(existing)])[0]['readable'])

    def test_uncapped_revise_recovery_keeps_findings_and_empty_report(self):
        job, artifacts, verdict = self.pending('REVISE')
        job.update(final_review_count=1, result='')
        (artifacts / 'result.md').unlink()
        calls = []
        def stage(_job, phase, prompt, **_kw):
            self.assertTrue(job['work_done'])
            self.assertEqual((artifacts / 'result.md').read_bytes(), b'')
            self.assertIn('R1', prompt)
            calls.append(phase)
            return 'FIXED'
        self.manager.stage = stage
        self.manager.inspect = lambda *_a: {'verdict': 'APPROVED', 'summary': 'Fresh synthetic review', 'findings': []}
        self.manager.resume(job['id'])
        self.manager.run(job)
        self.assertEqual(job['status'], 'completed')
        self.assertEqual(calls, ['work'])
        self.assertEqual(job['final_review_count'], 2)

    def test_required_file_input_validation(self):
        for invalid in ('not-a-list', ['relative.txt'], [1], ['C:\\bad\x00path'], ['C:\\fixture'] * 101):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    self.create(required_files=invalid)


if __name__ == '__main__':
    unittest.main()
