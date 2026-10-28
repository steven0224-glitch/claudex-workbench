"""Synthetic quota signals; no provider processes or model usage."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import Manager
import providers
import workflows

NOW = 1_800_000_000


def window(name, used, reset, status='allowed'):
    return {'window': name, 'used_pct': used, 'resets_at': reset, 'status': status, 'seen_at': NOW - 60}


class NormalizeTests(unittest.TestCase):
    def test_claude_event_maps_window_and_percent(self):
        info = SimpleNamespace(status='allowed_warning', resets_at=NOW + 3600, rate_limit_type='seven_day', utilization=0.914)
        self.assertEqual(providers.claude_rate_limit(info), {'source': 'claude', 'windows': [
            {'window': '7d', 'used_pct': 91.4, 'resets_at': NOW + 3600, 'status': 'allowed_warning'}]})

    def test_codex_snapshot_skips_missing_windows_and_derives_status(self):
        limit = providers.codex_rate_limit({'primary': {'usedPercent': 100, 'windowDurationMins': 300, 'resetsAt': (NOW + 60) * 1000},
                                            'secondary': None})
        self.assertEqual(limit['windows'], [{'window': '5h', 'used_pct': 100, 'resets_at': NOW + 60, 'status': 'rejected'}])
        self.assertEqual(providers.codex_rate_limit({'secondary': {'usedPercent': 91, 'windowDurationMins': 10080}})['windows'][0]['window'], '7d')
        self.assertEqual(providers.codex_rate_limit(None)['windows'], [])

    def test_recovery_hint_waits_for_latest_rejected_window(self):
        seen = {'5h': window('5h', 100, NOW + 60, 'rejected'), '7d': window('7d', 100, NOW + 7200, 'rejected'),
                'opus': window('opus', 10, NOW + 99999)}
        self.assertIn(workflows.when(NOW + 7200), providers.recovery_hint(seen))
        self.assertEqual(providers.recovery_hint({}), '한도 복구 후 이어서 실행하세요. ')


class SummaryTests(unittest.TestCase):
    def test_levels_ignore_windows_past_their_reset(self):
        state = workflows.quota_state({'5h': window('5h', 100, NOW - 1, 'rejected'), '7d': window('7d', 40, NOW + 3600)}, NOW)
        self.assertEqual((state['level'], state['remaining']), ('ok', 60))
        self.assertEqual(workflows.quota_state({'7d': window('7d', 92, NOW + 3600)}, NOW)['level'], 'warning')
        self.assertEqual(workflows.quota_state({}, NOW)['level'], 'unknown')

    def test_suggestion_needs_both_providers_and_skips_exhausted(self):
        claude = {'7d': window('7d', 20, NOW + 5 * 86400)}
        self.assertIsNone(workflows.quota_summary({'claude': claude}, NOW)['suggest'])
        codex = {'5h': window('5h', 100, NOW + 3600, 'rejected')}
        self.assertEqual(workflows.quota_summary({'claude': claude, 'codex': codex}, NOW)['suggest'], 'claude')

    def test_suggestion_prefers_quota_that_resets_soon(self):
        claude = {'7d': window('7d', 20, NOW + 5 * 86400)}
        codex = {'7d': window('7d', 50, NOW + 1800)}  # Less left, but it expires within the hour.
        self.assertEqual(workflows.quota_summary({'claude': claude, 'codex': codex}, NOW)['suggest'], 'codex')
        codex = {'7d': window('7d', 50, NOW + 4 * 86400)}
        self.assertEqual(workflows.quota_summary({'claude': claude, 'codex': codex}, NOW)['suggest'], 'claude')

    def test_warnings_name_window_and_reset(self):
        quota = {'codex': {'5h': window('5h', 100, NOW + 60, 'rejected'), '7d': window('7d', 30, NOW + 9000)}}
        self.assertEqual(workflows.quota_warnings(quota, ['claude', 'codex'], NOW), [f'Codex 5h 한도 소진 · 리셋 예정 {workflows.when(NOW + 60)}'])


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / 'project'; self.project.mkdir()
        self.manager = Manager(self.root / 'data', opener=lambda _: None)
        self.manager.launch = lambda _: None

    def tearDown(self):
        self.manager.store.db.close(); self.temp.cleanup()

    def test_rate_limit_events_persist_and_gate_new_jobs(self):
        future = 4_000_000_000
        self.manager.note_quota({'source': 'codex', 'windows': [{'window': '5h', 'used_pct': 100, 'resets_at': future, 'status': 'rejected', 'extra': 'dropped'}]})
        self.manager.note_quota({'source': 'other', 'windows': [{'window': 'x'}]})
        saved = json.loads((self.root / 'data' / 'quota.json').read_text(encoding='utf-8'))
        self.assertEqual(set(saved), {'codex'})
        self.assertNotIn('extra', saved['codex']['5h'])
        values = {'request': 'Fix a typo in synthetic text', 'project': str(self.project), 'kind': 'code', 'lead': 'codex', 'review': 'none'}
        with self.assertRaises(workflows.QuotaWarning):
            self.manager.create(values)
        job = self.manager.create({**values, 'acknowledge_quota': True})
        self.assertTrue(any('한도 경고' in (e.get('text') or '') for e in self.manager.store.events(job=job['id'])))
        # Default collaboration may call Codex even when the typo route skips final review.
        with self.assertRaises(workflows.QuotaWarning):
            self.manager.create({**values, 'lead': 'claude'})
        # Explicitly disabling delegation leaves the typo route with its Claude lead only.
        self.manager.create({**values, 'lead': 'claude', 'execution': {'subagents': False}})
        # An explicit lead-only choice does not consume the reviewer's exhausted quota.
        self.manager.create({**values, 'lead': 'claude', 'request': 'Fix a synthetic bug', 'execution': {'subagents': False}})
        for review in ('auto', 'final', 'full'):
            with self.subTest(review=review), self.assertRaises(workflows.QuotaWarning):
                self.manager.create({**values, 'lead': 'claude', 'review': review,
                    'request': 'Fix a synthetic bug', 'execution': {'subagents': False}})
        restarted = Manager(self.root / 'data', opener=lambda _: None)
        self.assertEqual(restarted.quota_snapshot()['codex']['5h']['status'], 'rejected')
        restarted.store.db.close()


if __name__ == '__main__':
    unittest.main()


class AccountUsageTests(unittest.TestCase):
    def test_claude_independent_windows_and_missing_data(self):
        from account_usage import normalize_claude
        data = {'rate_limits': {'five_hour': {'utilization': 35}, 'seven_day': {'utilization': 79},
                'limits': [{'kind': 'weekly_scoped', 'percent': 41, 'scope': {'model': {'display_name': 'Fable'}}}]}}
        self.assertEqual([w['remaining'] for w in normalize_claude(data)['windows']], [65, 21, 59])
        self.assertEqual([w['remaining'] for w in normalize_claude({})['windows']], [None, None, None])

class ManualQuotaRefreshTests(unittest.TestCase):
    def test_refresh_keeps_last_value_on_partial_failure_and_serializes(self):
        import tempfile
        from unittest.mock import AsyncMock, patch
        import app
        with tempfile.TemporaryDirectory() as root:
            manager = app.Manager(root)
            manager.note_quota({'source': 'codex', 'windows': [{'window': '7d', 'used_pct': 30, 'resets_at': None, 'status': 'allowed'}]})
            with patch('app.claude_usage', new=AsyncMock(return_value={'windows': [{'label': '5시간', 'remaining': 65, 'resets_at': None}]})), patch('app.codex', new=AsyncMock(side_effect=RuntimeError('unavailable'))):
                result = manager.refresh_quota_now()
            self.assertEqual(result['refreshed'], ['claude'])
            self.assertEqual(result['failed'], ['codex'])
            self.assertEqual(manager.quota_snapshot()['codex']['7d']['used_pct'], 30)
            self.assertEqual(manager.quota_snapshot()['claude']['5h']['used_pct'], 35)
            manager.quota_refresh_lock.acquire()
            try:
                self.assertTrue(manager.refresh_quota_now()['busy'])
            finally:
                manager.quota_refresh_lock.release()
                manager.store.db.close()
