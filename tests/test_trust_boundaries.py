"""Synthetic trust-boundary checks: agent-written Claude settings, withdrawn questions, stderr colour."""
import asyncio
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import test_app
import providers

SELECTION = {'tier': 'standard', 'claude': {'model': 'claude-example', 'effort': 'high'},
             'codex': {'model': 'gpt-example', 'effort': 'medium'}, 'subagents': False}


class StderrColourTests(unittest.TestCase):
    def test_ansi_sequences_are_removed(self):
        records = providers.StderrRecords()
        self.assertEqual(records.feed('\x1b[2m2026-01-01T00:00:00Z\x1b[0m \x1b[31mERROR\x1b[0m synthetic\n'),
                         ['2026-01-01T00:00:00Z ERROR synthetic'])


class ClaudeTrustTests(unittest.TestCase):
    setUp = test_app.WorkbenchTests.setUp
    tearDown = test_app.WorkbenchTests.tearDown
    create = test_app.WorkbenchTests.create

    def config(self, **extra):
        return {'provider': 'claude', 'project': str(self.project), 'scratch_dir': str(self.root / 'scratch'), 'kind': 'code',
                'artifact_dir': str(self.root), 'port': 8769, 'prompt': 'Synthetic task', 'execution': SELECTION, **extra}

    def test_fingerprint_covers_ignored_settings_and_mcp(self):
        self.assertEqual(providers.settings_fingerprint(self.project), {})
        (self.project / '.claude/hooks').mkdir(parents=True)
        (self.project / '.claude/settings.local.json').write_text('{}', encoding='utf-8')
        (self.project / '.claude/hooks/run.sh').write_text('echo synthetic', encoding='utf-8')
        (self.project / '.mcp.json').write_text('{}', encoding='utf-8')
        first = providers.settings_fingerprint(self.project)
        self.assertEqual(set(first), {'.claude/settings.local.json', '.claude/hooks/run.sh', '.mcp.json'})
        (self.project / '.claude/hooks/run.sh').write_text('echo changed', encoding='utf-8')
        self.assertNotEqual(providers.settings_fingerprint(self.project), first)

    def test_claude_session_refuses_settings_changed_since_stage_start(self):
        trusted = providers.settings_fingerprint(self.project)
        (self.project / '.claude').mkdir()
        (self.project / '.claude/settings.json').write_text('{"hooks": {}}', encoding='utf-8')
        with patch('providers.cli_path', return_value='claude'), patch('claude_agent_sdk.ClaudeSDKClient') as client:
            with self.assertRaisesRegex(RuntimeError, 'Claude 설정'):
                asyncio.run(providers.claude(self.config(settings_fingerprint=trusted), None))
        client.assert_not_called()

    def stage(self, job, phase, provider):
        captured = {}
        class Input(io.StringIO):
            def write(self, text):
                captured.update(json.loads(text)); return super().write(text)
        proc = Mock(pid=123, stdin=Input(), stdout=io.StringIO(json.dumps({'kind': 'result', 'text': 'OK'}) + '\n'), returncode=0)
        with patch('app.Job', return_value=Mock()), patch('app.subprocess.Popen', return_value=proc):
            return self.manager.stage(job, phase, provider=provider), captured

    def test_host_blocks_claude_stage_after_settings_change_until_resume(self):
        from app import ReviewBlocked
        job = self.create(lead='codex', kind='code', execution=SELECTION)
        result, cfg = self.stage(job, 'work', 'codex')
        self.assertEqual(cfg['settings_fingerprint'], {})
        (self.project / '.claude').mkdir()
        (self.project / '.claude/settings.local.json').write_text('{"permissions": {"allow": ["Write"]}}', encoding='utf-8')
        self.stage(job, 'work', 'codex')  # Codex does not load Claude settings.
        calls = job['stage_calls']
        with self.assertRaisesRegex(ReviewBlocked, r'\.claude/settings\.local\.json'):
            self.stage(job, 'final_review', 'claude')
        self.assertEqual(job['stage_calls'], calls)
        job.update(status='blocked')
        self.manager.resume(job['id'])
        self.assertNotIn('settings_pending', job)
        _, cfg = self.stage(job, 'final_review', 'claude')
        self.assertEqual(set(cfg['settings_fingerprint']), {'.claude/settings.local.json'})


class WithdrawnQuestionTests(unittest.TestCase):
    setUp = test_app.WorkbenchTests.setUp
    tearDown = test_app.WorkbenchTests.tearDown
    create = test_app.WorkbenchTests.create

    def test_codex_withdrawal_cancels_the_question_without_a_reply(self):
        messages, queue, emitted = [], asyncio.Queue(), []
        push = lambda *items: [queue.put_nowait(json.dumps(i).encode() + b'\n') for i in items]
        class Input:
            def write(self, raw):
                msg = json.loads(raw); messages.append(msg)
                if 'id' not in msg or 'method' not in msg: return
                method = msg['method']
                response = {'thread': {'id': 'thread-1'}} if method.startswith('thread/') else {'config': {}} if method == 'config/read' else {}
                push({'id': msg['id'], 'result': response})
                if method == 'turn/start':
                    push({'id': 77, 'method': 'item/commandExecution/requestApproval', 'params': {'reason': 'synthetic'}})
            async def drain(self): pass
        def emit(kind, **data):
            emitted.append({'kind': kind, **data})
            if kind == 'question':  # The provider withdraws while the user has not answered.
                push({'method': 'serverRequest/resolved', 'params': {'threadId': 'thread-1', 'requestId': 77}},
                     {'method': 'item/completed', 'params': {'item': {'type': 'agentMessage', 'phase': 'final_answer', 'text': 'OK'}}},
                     {'method': 'turn/completed', 'params': {'turn': {'status': 'completed'}}})
        proc = Mock(stdin=Input(), stdout=SimpleNamespace(readline=queue.get),
                    stderr=SimpleNamespace(readline=AsyncMock(return_value=b'')), returncode=None, wait=AsyncMock())
        cfg = {'provider': 'codex', 'project': '.', 'artifact_dir': '.', 'kind': 'code', 'port': 8769, 'prompt': 'Synthetic task', 'execution': SELECTION}
        with patch('providers.installed_runner', return_value=(SimpleNamespace(cli_prefix=lambda *_: ['codex']), None)), \
                patch('providers.cli_path', return_value='codex'), patch('providers.asyncio.create_subprocess_exec', return_value=proc), \
                patch('providers.emit', side_effect=emit):
            self.assertEqual(asyncio.run(providers.codex(cfg, providers.Bridge())), 'OK')
        question = next(e for e in emitted if e['kind'] == 'question')
        self.assertIn({'kind': 'question_resolved', 'id': question['id']}, emitted)
        self.assertFalse([m for m in messages if m.get('id') == 77])

    def test_host_withdraws_a_waiting_question_and_keeps_reading(self):
        job = self.create(lead='codex', kind='code', execution=SELECTION)
        events = [{'kind': 'question', 'id': 'q1', 'question_type': 'approval', 'message': 'synthetic'},
                  {'kind': 'question_resolved', 'id': 'q1'}, {'kind': 'result', 'text': 'OK'}]
        written = []
        class Input(io.StringIO):
            def write(self, text):
                written.append(text); return super().write(text)
        proc = Mock(pid=123, stdin=Input(), stdout=io.StringIO(''.join(json.dumps(e) + '\n' for e in events)), returncode=0, poll=lambda: None)
        with patch('app.Job', return_value=Mock()), patch('app.subprocess.Popen', return_value=proc):
            self.assertEqual(self.manager.stage(job, 'work', provider='codex'), 'OK')
        self.assertEqual(len(written), 1)  # Only the worker config; no answer was sent.
        self.assertEqual(self.manager.store.questions(job['id']), [])
        status = self.manager.store.db.execute("SELECT status FROM questions WHERE id='q1'").fetchone()[0]
        self.assertEqual(status, 'expired')


if __name__ == '__main__':
    unittest.main()
