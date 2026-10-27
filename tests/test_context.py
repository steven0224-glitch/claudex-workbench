"""Synthetic context reports, compaction turns and stderr records; no provider processes or model usage."""
import asyncio
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import test_app
import providers
import workflows

SELECTION = {'tier': 'standard', 'claude': {'model': 'claude-example', 'effort': 'high'},
             'codex': {'model': 'gpt-example', 'effort': 'medium'}, 'subagents': False}


def fake_app_server(compaction_status='completed', usage=None):
    """Answers requests like codex app-server; a compaction and a turn each end with turn/completed."""
    messages, queue = [], asyncio.Queue()

    def push(*notifications):
        for n in notifications:
            queue.put_nowait(json.dumps(n).encode() + b'\n')

    class Input:
        def write(self, raw):
            msg = json.loads(raw)
            messages.append(msg)
            if 'id' not in msg:
                return
            method = msg['method']
            response = {'thread': {'id': 'thread-1'}, 'model': 'gpt-example'} if method.startswith('thread/') and method != 'thread/compact/start' else {}
            if method == 'config/read':
                response = {'config': {}}
            push({'id': msg['id'], 'result': response})
            if method == 'thread/compact/start':
                push({'method': 'turn/started', 'params': {'threadId': 'thread-1', 'turn': {'id': 'compact-turn'}}},
                     {'method': 'turn/completed', 'params': {'turn': {'status': compaction_status}}})
            elif method == 'turn/start':
                if usage:
                    push({'method': 'thread/tokenUsage/updated', 'params': {'threadId': 'thread-1', 'turnId': 't', 'tokenUsage': usage}})
                push({'method': 'item/completed', 'params': {'item': {'type': 'agentMessage', 'phase': 'final_answer', 'text': 'OK'}}},
                     {'method': 'turn/completed', 'params': {'turn': {'status': 'completed'}}})

        async def drain(self):
            pass

    proc = Mock(stdin=Input(), stdout=SimpleNamespace(readline=queue.get),
                stderr=SimpleNamespace(readline=AsyncMock(return_value=b'')), returncode=None, wait=AsyncMock())
    return proc, messages


class NormalizeTests(unittest.TestCase):
    def test_codex_context_needs_last_and_window(self):
        usage = {'last': {'totalTokens': 160_000}, 'total': {'totalTokens': 900_000}, 'modelContextWindow': 200_000}
        self.assertEqual(providers.codex_context(usage),
                         {'provider': 'codex', 'used': 160_000, 'window': 200_000, 'pct': 80.0, 'estimated': False})
        self.assertIsNone(providers.codex_context({'last': {'totalTokens': 5}, 'modelContextWindow': None}))
        self.assertIsNone(providers.codex_context(None))

    def test_claude_context_is_marked_estimated(self):
        state = providers.claude_context({'totalTokens': 41_000, 'rawMaxTokens': 100_000, 'percentage': 43.21})
        self.assertEqual(state, {'provider': 'claude', 'used': 41_000, 'window': 100_000, 'pct': 43.2, 'estimated': True})
        self.assertEqual(providers.claude_context({'totalTokens': 50, 'rawMaxTokens': 200})['pct'], 25.0)
        self.assertIsNone(providers.claude_context({'totalTokens': 1}))


class StderrRecordTests(unittest.TestCase):
    def feed_all(self, lines):
        records = providers.StderrRecords()
        out = [text for line in lines for text in records.feed(line + '\n')]
        return out + records.flush()

    def test_pretty_json_record_is_redacted_by_key(self):
        out = self.feed_all(['{', '  "error": "refresh failed",', '  "auth": {', '    "accessToken": "synthetic-value-123"', '  }', '}'])
        self.assertEqual(len(out), 1)
        self.assertNotIn('synthetic-value-123', out[0])
        self.assertEqual(json.loads(out[0])['auth']['accessToken'], '[redacted]')

    def test_node_inspect_dump_is_one_record(self):
        out = self.feed_all(['Error handling request {', "  status: 401,", "  access_token: 'synthetic-value-123',",
                             "  headers: { Authorization: 'Bearer synthetic-bearer-456' }", '}', 'next line'])
        self.assertEqual(len(out), 2)
        self.assertNotIn('synthetic-value-123', out[0])
        self.assertNotIn('synthetic-bearer-456', out[0])
        self.assertIn('status: 401', out[0])
        self.assertEqual(out[1], 'next line')

    def test_plain_lines_pass_and_unclosed_dump_ends_at_next_flush_left_line(self):
        out = self.feed_all(['plain warning', 'Request [', '  1,', 'password=synthetic-value-123 retry'])
        self.assertEqual(out[0], 'plain warning')
        self.assertEqual(out[1], 'Request [\n  1,')
        self.assertEqual(out[2], 'password=[redacted] retry')

    def test_record_is_released_at_size_limit(self):
        records = providers.StderrRecords()
        records.feed('{\n')
        released = []
        for _ in range(2000):
            released += records.feed('  "x": "' + 'a' * 64 + '",\n')
        self.assertTrue(released)
        self.assertTrue(all(len(text) < 2 * providers.StderrRecords.LIMIT for text in released))

    def test_event_redaction_matches_key_spellings(self):
        value = providers.redact({'accessToken': 'a', 'Client-Secret': 'b', 'id_token': 'c', 'tokenUsage': {'totalTokens': 3}})
        self.assertEqual(value, {'accessToken': '[redacted]', 'Client-Secret': '[redacted]', 'id_token': '[redacted]',
                                 'tokenUsage': {'totalTokens': 3}})


class DecisionTests(unittest.TestCase):
    def test_compaction_due_reads_latest_lead_report_of_the_thread(self):
        events = [{'kind': 'context', 'provider': 'codex', 'thread_id': 't1', 'pct': 85},
                  {'kind': 'context', 'provider': 'codex', 'thread_id': 't1', 'pct': 99, 'subagent_id': 's'},
                  {'kind': 'context', 'provider': 'codex', 'thread_id': 'other', 'pct': 10}]
        self.assertTrue(workflows.compaction_due(events, 't1'))
        self.assertFalse(workflows.compaction_due(events, 'missing'))
        self.assertFalse(workflows.compaction_due(events + [{'kind': 'compaction', 'provider': 'codex', 'thread_id': 't1', 'status': 'completed'}], 't1'))
        self.assertTrue(workflows.compaction_due(events + [{'kind': 'compaction', 'provider': 'codex', 'thread_id': 't1', 'status': 'failed'}], 't1'))
        self.assertFalse(workflows.compaction_due([{'kind': 'context', 'provider': 'codex', 'thread_id': 't1', 'pct': 79.9}], 't1'))

    def test_context_state_keeps_latest_per_provider(self):
        state = workflows.context_state([
            {'kind': 'context', 'provider': 'codex', 'pct': 40, 'used': 4, 'window': 10, 'at': 1},
            {'kind': 'context', 'provider': 'codex', 'pct': 60, 'used': 6, 'window': 10, 'at': 2},
            {'kind': 'context', 'provider': 'claude', 'pct': 90, 'subagent_id': 's', 'at': 3},
            {'kind': 'compaction', 'provider': 'codex', 'status': 'completed', 'reason': 'manual', 'at': 4}])
        self.assertEqual(state['codex']['context']['pct'], 60)
        self.assertEqual(state['codex']['compaction']['reason'], 'manual')
        self.assertNotIn('claude', state)


class CodexCompactionTests(unittest.TestCase):
    def run_codex(self, proc, **cfg):
        emitted = []
        config = {'provider': 'codex', 'project': '.', 'artifact_dir': '.', 'kind': 'code', 'port': 8769, 'prompt': 'Synthetic task',
                  'execution': SELECTION, 'session_id': 'thread-1', **cfg}
        with patch('providers.installed_runner', return_value=(SimpleNamespace(cli_prefix=lambda *_: ['codex']), None)), \
                patch('providers.cli_path', return_value='codex'), patch('providers.asyncio.create_subprocess_exec', return_value=proc), \
                patch('providers.emit', side_effect=lambda kind, **data: emitted.append({'kind': kind, **data})):
            result = asyncio.run(providers.codex(config, None))
        return result, emitted

    def test_threshold_compacts_before_the_turn(self):
        usage = {'last': {'totalTokens': 50}, 'modelContextWindow': 100}
        proc, messages = fake_app_server(usage=usage)
        result, emitted = self.run_codex(proc, compact_first=True)
        self.assertEqual(result, 'OK')
        methods = [m.get('method') for m in messages]
        self.assertLess(methods.index('thread/compact/start'), methods.index('turn/start'))
        self.assertEqual([e['status'] for e in emitted if e['kind'] == 'compaction'], ['started', 'completed'])
        self.assertIn({'kind': 'context', 'thread_id': 'thread-1', 'provider': 'codex', 'used': 50, 'window': 100, 'pct': 50.0, 'estimated': False}, emitted)

    def test_failed_threshold_compaction_still_runs_the_turn(self):
        proc, messages = fake_app_server(compaction_status='failed')
        result, emitted = self.run_codex(proc, compact_first=True)
        self.assertEqual(result, 'OK')
        self.assertIn('turn/start', [m.get('method') for m in messages])
        self.assertEqual([e['status'] for e in emitted if e['kind'] == 'compaction'], ['started', 'failed'])
        self.assertTrue(any('자동 압축 없이' in e.get('text', '') for e in emitted if e['kind'] == 'diagnostic'))

    def test_manual_compaction_starts_no_turn(self):
        proc, messages = fake_app_server()
        result, _ = self.run_codex(proc, compact_only=True)
        self.assertEqual(result, 'Codex 컨텍스트를 압축했습니다.')
        methods = [m.get('method') for m in messages]
        self.assertIn('thread/resume', methods)
        self.assertNotIn('turn/start', methods)

    def test_manual_compaction_failure_and_missing_session_raise(self):
        proc, _ = fake_app_server(compaction_status='failed')
        with self.assertRaises(providers.CompactionFailed):
            self.run_codex(proc, compact_only=True)
        with self.assertRaises(RuntimeError):
            self.run_codex(fake_app_server()[0], compact_only=True, session_id=None)

    def test_no_compaction_without_request(self):
        proc, messages = fake_app_server()
        self.run_codex(proc)
        self.assertNotIn('thread/compact/start', [m.get('method') for m in messages])


class ManagerCompactionTests(unittest.TestCase):
    setUp = test_app.WorkbenchTests.setUp
    tearDown = test_app.WorkbenchTests.tearDown
    create = test_app.WorkbenchTests.create

    def test_compact_requires_a_stopped_codex_job_with_a_session(self):
        job = self.create(lead='codex', execution=SELECTION)
        with self.assertRaises(ValueError):
            self.manager.compact(job['id'])  # queued, not stopped
        job.update(status='interrupted')
        with self.assertRaises(ValueError):
            self.manager.compact(job['id'])  # no session yet
        claude = self.create(lead='claude', execution=SELECTION)
        claude.update(status='failed', session_id='s')
        with self.assertRaises(ValueError):
            self.manager.compact(claude['id'])

    def test_run_compaction_restores_the_stopped_state(self):
        job = self.create(lead='codex', execution=SELECTION)
        job.update(status='blocked', phase='final_review', error='검토 한도', session_id='thread-1')
        captured = {}
        def stage(_job, phase, **extra):
            captured.update(phase=phase, **extra)
            return 'Codex 컨텍스트를 압축했습니다.'
        with patch.object(self.manager, 'stage', side_effect=stage):
            self.manager.run_compaction(job, {'status': 'blocked', 'phase': 'final_review', 'error': '검토 한도'})
        self.assertEqual(captured, {'phase': 'compact', 'provider': 'codex', 'compact_only': True})
        self.assertEqual((job['status'], job['phase'], job['error']), ('blocked', 'final_review', '검토 한도'))
        self.assertNotIn(job['id'], self.manager.domains)
        texts = [e.get('text') for e in self.manager.store.events(job=job['id'], kinds=['message'])]
        self.assertTrue(any('압축했습니다' in (t or '') for t in texts))

    def test_stage_requests_compaction_when_the_thread_is_full(self):
        job = self.create(lead='codex', execution=SELECTION)
        job['session_id'] = 'thread-1'
        self.manager.store.event(job['id'], {'kind': 'context', 'provider': 'codex', 'thread_id': 'thread-1', 'pct': 91})
        for phase, expected in (('work', True), ('plan', True)):
            captured = {}
            class Input(io.StringIO):
                def write(self, text):
                    captured.update(json.loads(text)); return super().write(text)
            proc = Mock(pid=123, stdin=Input(), stdout=io.StringIO(json.dumps({'kind': 'result', 'text': 'OK'}) + '\n'), returncode=0)
            with patch('app.Job', return_value=Mock()), patch('app.subprocess.Popen', return_value=proc):
                self.manager.stage(job, phase)
            self.assertIs(captured['compact_first'], expected)


if __name__ == '__main__':
    unittest.main()
