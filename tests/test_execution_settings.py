"""Synthetic model routing, delegation isolation and protocol checks; no model calls."""
import asyncio
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import test_app
import providers
import workflows
import account_usage


SELECTION = {'claude': {'model': 'claude-example[1m]', 'effort': 'high'},
             'codex': {'model': 'gpt-example', 'effort': 'medium'}, 'subagents': True}


class ExecutionTests(unittest.TestCase):
    setUp = test_app.WorkbenchTests.setUp
    tearDown = test_app.WorkbenchTests.tearDown
    create = test_app.WorkbenchTests.create

    def test_account_quota_normalization_missing_is_not_zero(self):
        values=account_usage.normalize_claude({'rate_limits':{'five_hour':{'utilization':23},
            'seven_day':{'utilization':0},'model_scoped':[{'display_name':'Fable','utilization':42}]}})
        self.assertEqual([w['remaining'] for w in values['windows']],[77,100,58])
        fallback=account_usage.normalize_claude({'rate_limits':{'limits':[{'kind':'weekly_scoped','percent':10,'scope':{'model':{'display_name':'Fable'}}}]}})
        self.assertEqual(fallback['windows'][2]['remaining'],90)
        values=account_usage.normalize_codex({'rateLimitsByLimitId':{'codex':{'primary':{'usedPercent':93,'windowDurationMins':10080}}}})
        self.assertEqual({w['label']:w['remaining'] for w in values['windows']},{'주간':7,'5시간':None})
        for value in (None,{}, {'usedPercent':True}, {'usedPercent':float('nan')}):
            self.assertIsNone(account_usage.window('test',value,'usedPercent','resetsAt')['remaining'])
        cache=account_usage.UsageCache(self.root/'usage')
        with patch.object(cache,'collect',new=AsyncMock(return_value={'checked_at':__import__('time').time()})) as collect:
            cache.read();cache.read();self.assertEqual(collect.await_count,1)

    def test_model_update_applies_to_active_and_waiting_not_history(self):
        original=self.create(execution=SELECTION)
        parent=self.manager.jobs[original['id']];parent['status']='running'
        child=workflows.chat_message(self.manager,parent['id'],{'text':'Synthetic followup','message_id':'e'*32})
        change={'claude':{'model':'sonnet','effort':'low'},'codex':{'model':'astra','effort':'medium'}}
        workflows.set_models(self.manager,parent['id'],change)
        for jid in (parent['id'],child['id']):
            job=self.manager.jobs[jid]
            self.assertEqual(job['execution']['codex']['model'],'gpt-6-astra')
            self.assertEqual(job['execution']['claude']['effort'],'low')
            self.assertTrue(job['execution']['subagents'])
            self.assertEqual(job['allow_edit'],parent['allow_edit'])
        parent['status']='completed'
        workflows.set_models(self.manager,child['id'],{'claude':{'model':'fable','effort':'high'},'codex':change['codex']})
        self.assertEqual(parent['execution']['claude']['model'],'sonnet')
        with self.assertRaises(ValueError):
            workflows.set_models(self.manager,child['id'],dict(change,allow_edit=True))
        with self.assertRaises(ValueError):
            workflows.set_models(self.manager,child['id'],{'claude':{'model':'--unsafe'},'codex':{}})

    def test_usage_timeout_during_cleanup_closes_containment_first(self):
        async def scenario():
            process=Mock(pid=123,returncode=None)
            process.stdin.drain=AsyncMock()
            process.stdout.readline=AsyncMock(side_effect=[
                b'{"type":"control_response","response":{"request_id":"1","subtype":"success","response":{}}}\n',
                b'{"type":"control_response","response":{"request_id":"2","subtype":"success","response":{}}}\n'])
            async def wait_forever():
                await asyncio.Event().wait()
            process.wait=wait_forever
            containment=Mock()
            with patch('account_usage.Job',return_value=containment), patch('account_usage.asyncio.create_subprocess_exec',new=AsyncMock(return_value=process)):
                with self.assertRaises(asyncio.TimeoutError):
                    await asyncio.wait_for(account_usage.read_cli(self.root,['synthetic-cli'],claude=True),.02)
            containment.assign.assert_called_once_with(123)
            containment.close.assert_called_once()
            process.kill.assert_called_once()
        asyncio.run(scenario())

    def config(self, **extra):
        return {'provider': 'codex', 'project': str(self.project), 'kind': 'code',
                'artifact_dir': str(self.root), 'port': 8769, 'prompt': 'Synthetic task',
                'execution': SELECTION, 'subagents': True, **extra}

    def test_settings_persist_and_invalid_input_never_launches(self):
        job = self.create(execution=SELECTION)
        self.assertEqual(self.manager.store.jobs()[job['id']]['execution'], SELECTION)
        self.assertEqual(self.create()['execution'], providers.execution_settings())
        for invalid in ([], {'subagents': 1}, {'claude': []}, {'codex': {'effort': []}},
                        {'claude': {'model': '--unsafe'}}, {'codex': {'model': 'x\ny'}},
                        {'claude': {'effort': 'unlimited'}}, {'extra': True}):
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                self.create(execution=invalid)

    def test_stage_routes_selection_and_never_adopts_child_session(self):
        job = self.create(lead='codex', execution=SELECTION)
        for phase, actor in [('plan', 'codex'), ('work', 'codex'), ('final_review', 'claude')]:
            captured = {}
            class Input(io.StringIO):
                def write(self, text):
                    captured.update(json.loads(text)); return super().write(text)
            events = [{'kind': 'session', 'session_id': 'parent'},
                      {'kind': 'session', 'session_id': 'child', 'provider': 'claude', 'subagent_id': 'child-id'},
                      {'kind': 'result', 'text': 'OK'}]
            proc = Mock(pid=123, stdin=Input(), stdout=io.StringIO(''.join(json.dumps(e)+'\n' for e in events)), returncode=0)
            with patch('app.Job', return_value=Mock()), patch('app.subprocess.Popen', return_value=proc):
                self.assertEqual(self.manager.stage(job, phase, provider=actor), 'OK')
            self.assertEqual(captured['model'], SELECTION[actor]['model'])
            self.assertEqual(captured['effort'], SELECTION[actor]['effort'])
            self.assertEqual(captured['subagents'], phase == 'work')
            self.assertEqual(job['session_id'], 'parent')
        child_event = next(e for e in self.manager.store.events(job=job['id']) if e.get('subagent_id'))
        self.assertEqual(child_event['actor'], 'claude')

    def test_delegation_limit_context_and_child_safeguards(self):
        async def exercise():
            seen = []
            async def child(cfg, bridge):
                seen.append(cfg)
                providers.emit('session', session_id='child-session')
                await asyncio.sleep(0)
                return 'CHILD_RESULT'
            delegator = providers.Delegator(self.config(session_id='parent', user_request='Preserve confidential scope.'), object())
            with patch('providers.claude', side_effect=child), patch('providers.codex', side_effect=child), \
                    patch('sys.stdout', new_callable=io.StringIO) as output:
                results = await asyncio.gather(*(delegator.run({'provider': p, 'task': 'Read only'}) for p in ('claude', 'codex')))
                self.assertEqual(results, ['CHILD_RESULT'] * 2)
                with self.assertRaises(ValueError):
                    await delegator.run({'provider': 'codex', 'task': 'Third'})
                events = [json.loads(line) for line in output.getvalue().splitlines()]
            self.assertEqual(len({e['subagent_id'] for e in events}), 2)
            self.assertEqual(providers.EVENT_CONTEXT.get(), {})
            for cfg in seen:
                self.assertTrue(cfg['readonly'])
                self.assertFalse(cfg['subagents'])
                self.assertIsNone(cfg['session_id'])
                self.assertIn('Preserve confidential scope.', cfg['prompt'])
                self.assertEqual(cfg['model'], SELECTION[cfg['provider']]['model'])
                with self.assertRaises(ValueError):
                    await providers.Delegator(cfg, None).run({'provider': 'codex', 'task': 'Nested'})
            with self.assertRaises(ValueError):
                await providers.Delegator(self.config(subagents=False), None).run({'provider': 'codex', 'task': 'Disabled'})
        asyncio.run(exercise())

    def test_delegation_cancellation_closes_child(self):
        async def exercise():
            started, closed = asyncio.Event(), asyncio.Event()
            async def child(*_):
                try:
                    started.set()
                    await asyncio.Future()
                finally:
                    closed.set()
            with patch('providers.codex', side_effect=child), patch('providers.emit'):
                task = asyncio.create_task(providers.Delegator(self.config(), None).run({'provider': 'codex', 'task': 'Wait'}))
                await started.wait()
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                self.assertTrue(closed.is_set())
        asyncio.run(exercise())

    def test_delegation_timeout_reports_failure_and_closes_child(self):
        async def exercise():
            closed = asyncio.Event()
            real_wait = asyncio.wait_for
            async def child(*_):
                try:
                    await asyncio.Future()
                finally:
                    closed.set()
            async def short_wait(work, timeout):
                self.assertEqual(timeout, 600)
                return await real_wait(work, .01)
            with patch('providers.codex', side_effect=child), patch('providers.asyncio.wait_for', side_effect=short_wait), patch('providers.emit') as events:
                with self.assertRaises(TimeoutError):
                    await providers.Delegator(self.config(), None).run({'provider': 'codex', 'task': 'Wait'})
                self.assertTrue(closed.is_set())
                self.assertEqual(events.call_args.kwargs['state'], 'failed')
        asyncio.run(exercise())

    def test_claude_options_and_tool_gate(self):
        from claude_agent_sdk import ResultMessage
        observed = {}
        class Client:
            def __init__(self, options): observed['options'] = options
            async def __aenter__(self): return self
            async def __aexit__(self, *_): pass
            async def query(self, *_): pass
            async def receive_response(self):
                yield ResultMessage('success', 0, 0, False, 1, 'synthetic', result='OK')
        async def exercise():
            for enabled in (False, True):
                cfg = self.config(provider='claude', subagents=enabled, **SELECTION['claude'])
                with patch('claude_agent_sdk.ClaudeSDKClient', Client), patch('providers.cli_path', return_value='claude.exe'), patch('providers.emit'):
                    self.assertEqual(await providers.claude(cfg, None), 'OK')
                opts = observed['options']
                self.assertEqual((opts.model, opts.effort), ('claude-example[1m]', 'high'))
                self.assertEqual('mcp__workbench__delegate' in opts.allowed_tools, enabled)
                gate = opts.hooks['PreToolUse'][0].hooks[0]
                denied = await gate({'tool_name': 'Agent'}, None, None)
                self.assertEqual(denied['hookSpecificOutput']['permissionDecision'], 'deny')
        asyncio.run(exercise())

    def test_codex_start_resume_and_turn_overrides(self):
        async def exercise(resume, kind='research', readonly=False):
            messages, queue = [], asyncio.Queue()
            class Input:
                def write(self, raw):
                    msg = json.loads(raw); messages.append(msg)
                    if 'id' not in msg: return
                    method = msg['method']
                    response = {'thread': {'id': 'parent'}, 'model': 'gpt-example', 'reasoningEffort': 'medium'} if method.startswith('thread/') else {}
                    if method == 'config/read': response = {'config': {'apps': None, 'mcp_servers': {'fixture': {'tools': None}}}}
                    queue.put_nowait(json.dumps({'id': msg['id'], 'result': response}).encode()+b'\n')
                    if method == 'turn/start':
                        for notification in [
                            {'method': 'item/completed', 'params': {'item': {'type': 'agentMessage', 'phase': 'final_answer', 'text': 'OK'}}},
                            {'method': 'turn/completed', 'params': {'turn': {'status': 'completed'}}}]:
                            queue.put_nowait(json.dumps(notification).encode()+b'\n')
                async def drain(self): pass
            proc = Mock(stdin=Input(), stdout=SimpleNamespace(readline=queue.get),
                        stderr=SimpleNamespace(readline=AsyncMock(return_value=b'')), returncode=None, wait=AsyncMock())
            with patch('providers.installed_runner', return_value=(SimpleNamespace(cli_prefix=lambda *_: ['codex']), None)), \
                    patch('providers.cli_path', return_value='codex'), patch('providers.asyncio.create_subprocess_exec', return_value=proc), patch('providers.emit'):
                result = await providers.codex(self.config(kind=kind, readonly=readonly, session_id='parent' if resume else None, **SELECTION['codex']), None)
            self.assertEqual(result, 'OK')
            start = next(m['params'] for m in messages if m.get('method') == ('thread/resume' if resume else 'thread/start'))
            turn = next(m['params'] for m in messages if m.get('method') == 'turn/start')
            self.assertEqual(start['model'], 'gpt-example')
            self.assertEqual(start['config']['model_reasoning_effort'], 'medium')
            self.assertFalse(start['config']['features.multi_agent'])
            self.assertEqual(start['config']['mcp_servers.fixture.default_tools_approval_mode'], 'prompt')
            self.assertEqual(start['config']['apps._default.default_tools_approval_mode'], 'prompt')
            if readonly:
                self.assertEqual(start['sandbox'], 'read-only')
            self.assertEqual((turn['model'], turn['effort']), ('gpt-example', 'medium'))
            if not resume:
                self.assertIn('workbench_delegate', [t['name'] for t in start['dynamicTools']])
            proc.terminate.assert_called_once()
        asyncio.run(exercise(False))
        asyncio.run(exercise(True))
        asyncio.run(exercise(False, kind='code', readonly=True))

    def test_reviewer_receives_its_own_model_and_effort(self):
        folder = self.root / 'review' / 'claudex-fixture'
        folder.mkdir(parents=True)
        verdict = {'verdict': 'APPROVED'}
        (folder / 'result.json').write_text(json.dumps({'status': 'completed', 'response': verdict}), encoding='utf-8')
        runner = SimpleNamespace(validate_review=lambda value: value)
        proc = SimpleNamespace(returncode=0, communicate=AsyncMock(return_value=(b'', b'')))
        cfg = self.config(provider='claude', lead='codex', packet='fixture.md', review_dir=str(folder.parent), **SELECTION['claude'])
        with patch('providers.installed_runner', return_value=(runner, Path('runner.py'))), \
                patch('providers.cli_path', return_value='claude.exe'), patch('providers.review_preflight', return_value=None), \
                patch('providers.asyncio.create_subprocess_exec', return_value=proc) as spawn, patch('providers.emit'):
            asyncio.run(providers.review(cfg))
        argv = spawn.call_args.args
        self.assertEqual(argv[argv.index('--model') + 1], 'claude-example[1m]')
        self.assertEqual(argv[argv.index('--effort') + 1], 'high')


if __name__ == '__main__':
    unittest.main()
