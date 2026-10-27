"""Synthetic trust-boundary checks: agent-written Claude settings and stderr colour."""
import asyncio
import io
import json
import unittest
from unittest.mock import Mock, patch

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


if __name__ == '__main__':
    unittest.main()
