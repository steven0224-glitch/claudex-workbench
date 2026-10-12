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


SELECTION = {'tier': 'standard', 'claude': {'model': 'claude-example[1m]', 'effort': 'high'},
             'codex': {'model': 'gpt-example', 'effort': 'medium'}, 'subagents': True}


class ExecutionTests(unittest.TestCase):
    setUp = test_app.WorkbenchTests.setUp
    tearDown = test_app.WorkbenchTests.tearDown
    create = test_app.WorkbenchTests.create

    def config(self, **extra):
        return {'provider': 'codex', 'project': str(self.project), 'kind': 'code',
                'artifact_dir': str(self.root), 'port': 8769, 'prompt': 'Synthetic task',
                'execution': SELECTION, 'subagents': True, **extra}

    def test_settings_persist_and_invalid_input_never_launches(self):
        job = self.create(execution=SELECTION)
        self.assertEqual(self.manager.store.jobs()[job['id']]['execution'], SELECTION)
        self.assertEqual(self.create()['execution'], providers.execution_settings())
        self.assertEqual(providers.execution_settings()['tier'], 'orchestrated')
        self.assertEqual(providers.execution_settings()['claude'], {'model': 'fable', 'effort': 'high'})
        self.assertEqual(providers.execution_settings()['codex'], {'model': 'gpt-6-astra', 'effort': 'high'})
        self.assertTrue(providers.execution_settings()['subagents'])
        self.assertEqual(providers.execution_settings({'tier': 'basic'})['codex']['effort'], 'low')
        self.assertFalse(providers.execution_settings({'tier': 'basic'})['subagents'])
        self.assertEqual(providers.execution_settings({'tier': 'standard'})['claude']['model'], 'claude-opus-5-5')
        self.assertEqual(providers.execution_settings({'tier': 'deep'})['codex']['model'], 'gpt-6-astra')
        self.assertEqual(providers.execution_settings({'tier': 'basic', 'codex': {'model': 'gpt-custom'}})['codex']['model'], 'gpt-custom')
        for invalid in ([], {'tier': 'unknown'}, {'subagents': 1}, {'claude': []}, {'codex': {'effort': []}},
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

    def test_orchestrated_stage_loads_skill_and_reports_read_failure(self):
        job = self.create(execution={'tier': 'orchestrated'})
        with patch('app.orchestrator_skill', side_effect=RuntimeError('스킬 읽기 실패')):
            with self.assertRaisesRegex(RuntimeError, '스킬 읽기 실패'):
                self.manager.stage(job, 'plan_review', provider='codex')
        self.assertEqual((job['status'], job.get('stage_calls', 0)), ('queued', 0))
        captured = {}
        class Input(io.StringIO):
            def write(self, raw):
                captured.update(json.loads(raw)); return super().write(raw)
        proc = Mock(pid=123, stdin=Input(), stdout=io.StringIO(json.dumps({'kind': 'result', 'text': 'OK'})+'\n'), returncode=0)
        with patch('app.orchestrator_skill', return_value='Synthetic skill'), \
                patch('app.Job', return_value=Mock()), patch('app.subprocess.Popen', return_value=proc):
            self.assertEqual(self.manager.stage(job, 'plan_review', provider='codex'), 'OK')
        self.assertEqual(captured['orchestrator_skill'], 'Synthetic skill')
        self.assertEqual((captured['model'], captured['effort']), ('gpt-6-astra', 'high'))
        self.assertTrue(captured['subagents'])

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
                self.assertEqual(cfg['model'], {'claude': 'claude-opus-5-5', 'codex': 'gpt-6.1-sol'}[cfg['provider']])
                with self.assertRaises(ValueError):
                    await providers.Delegator(cfg, None).run({'provider': 'codex', 'task': 'Nested'})
            with self.assertRaises(ValueError):
                await providers.Delegator(self.config(subagents=False), None).run({'provider': 'codex', 'task': 'Disabled'})
        asyncio.run(exercise())

    def test_orchestrator_explicit_worker_selection_and_validation(self):
        async def exercise():
            cfg = self.config(provider='claude', execution=providers.execution_settings(), readonly=False,
                              orchestrator_skill='Synthetic skill', user_request='Synthetic coding task')
            seen = []
            async def child(child_cfg, _bridge):
                seen.append(child_cfg)
                return 'OK'
            with patch('providers.codex', side_effect=child), patch('providers.emit') as events:
                delegator = providers.Delegator(cfg, None)
                task = {'provider': 'codex', 'model': 'gpt-6.1-sol', 'effort': 'low', 'reason': 'Routine file check', 'task': 'Inspect one file'}
                self.assertEqual(await delegator.run(task), 'OK')
                self.assertEqual((seen[0]['model'], seen[0]['effort']), ('gpt-6.1-sol', 'low'))
                self.assertFalse(seen[0]['readonly'])
                self.assertFalse(seen[0]['subagents'])
                self.assertEqual(seen[0]['orchestrator_skill'], '')
                started = next(call.kwargs for call in events.call_args_list if call.args == ('subagent',) and call.kwargs['state'] == 'started')
                self.assertEqual((started['model'], started['effort'], started['reason']), ('gpt-6.1-sol', 'low', 'Routine file check'))
                await delegator.run({'provider': 'codex', 'task': 'Legacy bounded task'})
                self.assertEqual((seen[-1]['model'], seen[-1]['effort']), ('gpt-6.1-sol', 'medium'))
                for bad in ({**task, 'model': 'claude-opus-5-5'}, {**task, 'model': []},
                            {**task, 'effort': 'ultra'}, {**task, 'reason': ''}):
                    with self.subTest(bad=bad), self.assertRaises(ValueError):
                        await delegator.run(bad)
                for _ in range(4):
                    await delegator.run(task)
                with self.assertRaises(ValueError):
                    await delegator.run(task)
            research = self.config(provider='claude', kind='research', execution=providers.execution_settings(),
                                   orchestrator_skill='Synthetic skill')
            with patch('providers.codex', side_effect=child), patch('providers.emit'):
                await providers.Delegator(research, None).run(task)
            self.assertTrue(seen[-1]['readonly'])
        asyncio.run(exercise())

    def test_sol61_worker_registration(self):
        async def exercise():
            cfg = self.config(execution=providers.execution_settings(), orchestrator_skill='Synthetic skill')
            task = {'provider': 'codex', 'model': 'gpt-6.1-sol', 'effort': 'medium',
                    'reason': 'STANDARD; bounded implementation; escalate conflicting requirements', 'task': 'Inspect one file'}
            child = AsyncMock(return_value='OK')
            with patch('providers.codex', child), patch('providers.emit'):
                self.assertEqual(await providers.Delegator(cfg, None).run(task), 'OK')
                actual = child.call_args.args[0]
                self.assertEqual((actual['model'], actual['effort']), ('gpt-6.1-sol', 'medium'))
                self.assertFalse(actual['subagents'])
                self.assertIsNone(actual['session_id'])
                await providers.Delegator(cfg, None).run({'provider': 'codex', 'task': 'Read one file'})
                self.assertEqual(child.call_args.args[0]['model'], 'gpt-6.1-sol')
                for invalid in ({**task, 'provider': 'claude'}, {**task, 'model': 'gpt-6-sol'},
                                {**task, 'model': 'gpt-6-astra'}, {**task, 'effort': 'ultra'}):
                    with self.assertRaises(ValueError):
                        await providers.Delegator(cfg, None).run(invalid)
            self.assertIn('codex', providers.DELEGATE_SCHEMA['properties']['provider']['enum'])
            self.assertIn('gpt-6.1-sol', providers.DELEGATE_SCHEMA['properties']['model']['enum'])
            self.assertIn('equal-tier workers', providers.rules(cfg))
        asyncio.run(exercise())

    def test_skill_text_only_reaches_coordinator(self):
        cfg = self.config(provider='codex', execution=providers.execution_settings(),
                          orchestrator_skill='Synthetic skill line', **providers.execution_settings()['codex'])
        self.assertIn('Synthetic skill line', providers.rules(cfg))
        self.assertIn('workbench_delegate', providers.rules(cfg))
        self.assertNotIn('Synthetic skill line', providers.rules({**cfg, 'subagent_id': 'child', 'orchestrator_skill': ''}))
        with self.assertRaisesRegex(RuntimeError, '스킬'):
            providers.rules({**cfg, 'orchestrator_skill': ''})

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
                await asyncio.wait_for(started.wait(), 2)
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
                with patch('claude_agent_sdk.ClaudeSDKClient', Client), patch('providers.cli_path', return_value='claude'), patch('providers.emit'):
                    self.assertEqual(await providers.claude(cfg, None), 'OK')
                opts = observed['options']
                self.assertEqual((opts.model, opts.effort), ('claude-example[1m]', 'high'))
                self.assertEqual(opts.setting_sources, ['user', 'project', 'local'])
                self.assertIn('Skill', opts.allowed_tools)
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
                patch('providers.cli_path', return_value='claude'), patch('providers.review_preflight', return_value=None), \
                patch('providers.asyncio.create_subprocess_exec', return_value=proc) as spawn, patch('providers.emit'):
            asyncio.run(providers.review(cfg))
        argv = spawn.call_args.args
        self.assertEqual(argv[argv.index('--model') + 1], 'claude-example[1m]')
        self.assertEqual(argv[argv.index('--effort') + 1], 'high')

    def test_orchestrated_review_runs_analysis_then_independent_verdict(self):
        folder = self.root / 'review' / 'claudex-fixture'
        folder.mkdir(parents=True)
        (folder / 'result.json').write_text(json.dumps({'status': 'completed', 'response': {'verdict': 'APPROVED'}}), encoding='utf-8')
        packet = self.root / 'packet.md'
        packet.write_text('Synthetic packet', encoding='utf-8')
        runner = SimpleNamespace(validate_review=lambda value: value)
        proc = SimpleNamespace(returncode=0, communicate=AsyncMock(return_value=(b'', b'')))
        cfg = self.config(provider='claude', lead='codex', packet=str(packet), review_dir=str(folder.parent),
                          execution=providers.execution_settings(), orchestrator_skill='Synthetic skill',
                          scratch_dir=str(self.root), **providers.execution_settings()['claude'])
        with patch('providers.installed_runner', return_value=(runner, Path('runner.py'))), \
                patch('providers.cli_path', return_value='claude'), patch('providers.review_preflight', return_value=None), \
                patch('providers.claude', new_callable=AsyncMock, return_value='Check one source claim.'), \
                patch('providers.asyncio.create_subprocess_exec', return_value=proc) as spawn, patch('providers.emit'):
            verdict = asyncio.run(providers.review(cfg))
        self.assertEqual(json.loads(verdict)['verdict'], 'APPROVED')
        argv = spawn.call_args.args
        coordinated_packet = Path(argv[argv.index('--plan') + 1])
        self.assertNotEqual(coordinated_packet, packet)
        self.assertIn('Check one source claim.', coordinated_packet.read_text())


if __name__ == '__main__':
    unittest.main()


class ScopedApprovalTests(unittest.TestCase):
    def test_boundaries_and_symlinks(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            project, scratch, outside = (root / p for p in ('project', 'scratch', 'outside'))
            for p in (project, scratch, outside): p.mkdir()
            (project / 'escape').symlink_to(outside, target_is_directory=True)
            cfg = {'approval_mode': 'scoped', 'project': str(project), 'scratch_dir': str(scratch), 'readonly': True}
            self.assertTrue(providers.scoped_access(cfg, 'Read', {'file_path': 'paper.pdf'}))
            self.assertTrue(providers.scoped_access(cfg, 'Write', {'file_path': str(scratch / 'result.txt')}))
            self.assertFalse(providers.scoped_access(cfg, 'Write', {'file_path': 'paper.pdf'}))
            self.assertFalse(providers.scoped_access(cfg, 'Read', {'file_path': 'escape/private.txt'}))
            self.assertFalse(providers.scoped_access(cfg, 'Glob', {'pattern': '../outside/*'}))
            self.assertFalse(providers.scoped_access(cfg, 'Bash', {'command': 'cat paper.pdf'}))
            settings = providers.scoped_settings(cfg)
            self.assertTrue(settings['sandbox']['failIfUnavailable'])
            self.assertFalse(settings['sandbox']['allowUnsandboxedCommands'])
            self.assertEqual(settings['sandbox']['excludedCommands'], [])
            self.assertIn(str(project.resolve()), settings['sandbox']['filesystem']['denyWrite'])
            self.assertEqual(settings['sandbox']['network']['allowedDomains'], [])
            self.assertEqual(providers.approval_mode(), 'scoped')
            with self.assertRaises(ValueError): providers.approval_mode('bypass')

    def test_installed_skill_reads_do_not_extend_writes_or_secret_access(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            project, scratch, skills = (root / part for part in ('project', 'scratch', 'skills'))
            for path in (project, scratch, skills): path.mkdir()
            skill = skills / 'fable' / 'SKILL.md'
            skill.parent.mkdir()
            skill.write_text('Synthetic skill', encoding='utf-8')
            cfg = {'approval_mode': 'scoped', 'project': str(project), 'scratch_dir': str(scratch)}
            with patch('providers.installed_read_roots', return_value=[skills.resolve()]):
                self.assertTrue(providers.scoped_access(cfg, 'Read', {'file_path': str(skill)}))
                self.assertFalse(providers.scoped_access(cfg, 'Write', {'file_path': str(skill)}))
                self.assertFalse(providers.scoped_access(cfg, 'Read', {'file_path': str(root / 'private.txt')}))

    def test_runtime_metadata_reports_only_names_and_known_status(self):
        raw = {'skills': [{'name': 'fable-orchestrator', 'secret': 'token-value'}],
               'plugins': [{'name': 'fixture-plugin'}], 'slash_commands': ['help'],
               'mcp_servers': [{'name': 'memory-bank', 'status': 'connected'}],
               'hooks': {'PreToolUse': [{'command': 'secret-hook-command'}]}}
        summary = providers.claude_runtime_environment(raw)
        self.assertEqual(summary['skills']['names'], ['fable-orchestrator'])
        self.assertEqual(summary['mcp']['connected'], 1)
        self.assertEqual(summary['hooks']['configured_count'], 1)
        self.assertIsNone(summary['hooks']['enabled_count'])
        self.assertNotIn('token-value', json.dumps(summary))
        self.assertNotIn('secret-hook-command', json.dumps(summary))
        self.assertIsNone(providers.runtime_mcp([{'name': 'unreported'}])['connected'])
        self.assertEqual(providers.runtime_mcp({'data': [{'name': 'one', 'status': 'connected'}]})['total'], 1)

    def test_codex_runtime_shapes_count_real_hooks_and_connection_states(self):
        hooks = {'data': [{'cwd': '/synthetic/project', 'hooks': {
            'PreToolUse': [{'name': 'gate', 'enabled': True, 'trusted': True},
                           {'name': 'audit', 'enabled': False, 'trusted': False}],
            'Stop': [{'name': 'finish'}]}, 'warnings': [], 'errors': []}]}
        summary = providers.runtime_hooks(hooks)
        self.assertEqual(summary['configured_count'], 3)
        self.assertEqual(summary['enabled_count'], 1)
        self.assertEqual(summary['trusted_count'], 1)
        self.assertNotIn('/synthetic/project', json.dumps(summary))
        mcp = {'data': [{'name': 'memory-bank', 'runtimeStatus': 'connected'},
                        {'name': 'other', 'runtimeStatus': 'failed'}], 'nextCursor': None}
        self.assertEqual(providers.runtime_mcp(mcp),
                         {'status': 'observed', 'connected': 1, 'total': 2,
                          'names': ['memory-bank', 'other']})

    def test_review_wrapper_preserves_readonly_restrictions(self):
        from review_environment import review_command
        claude_args = ['--safe-mode', '--strict-mcp-config', '--mcp-config', '{}',
                       '--tools', 'Read,Glob,Grep', '--allowedTools', 'Read,Glob,Grep',
                       '--permission-mode', 'dontAsk', '--no-chrome', '--json-schema', '{}']
        restored = review_command(lambda *_: claude_args, 'claude', 'review')
        for flag in ('--safe-mode', '--strict-mcp-config', '--mcp-config'):
            self.assertNotIn(flag, restored)
        for flag in ('--permission-mode', '--no-chrome', '--json-schema'):
            self.assertIn(flag, restored)
        self.assertEqual(restored[restored.index('--tools') + 1], 'Read,Glob,Grep,Skill')
        self.assertEqual(restored[restored.index('--allowedTools') + 1], 'Read,Glob,Grep,Skill')
        self.assertEqual(review_command(lambda *_: ['-p', 'claudex-review', '--sandbox', 'read-only'], 'codex', 'review'),
                         ['--sandbox', 'read-only'])
        with self.assertRaises(RuntimeError):
            review_command(lambda *_: ['--safe-mode'], 'claude', 'review')

    def test_mode_saved_and_resume_validation(self):
        fixture = ExecutionTests()
        fixture.setUp()
        try:
            job = fixture.create(approval_mode='manual')
            self.assertEqual(fixture.manager.store.jobs()[job['id']]['approval_mode'], 'manual')
            job['status'] = 'interrupted'
            with patch.object(fixture.manager, 'launch'):
                with self.assertRaises(ValueError): fixture.manager.resume(job['id'], approval='bypass')
                self.assertEqual(job['status'], 'interrupted')
                fixture.manager.resume(job['id'], approval='scoped')
            self.assertEqual(fixture.manager.store.jobs()[job['id']]['approval_mode'], 'scoped')
        finally:
            fixture.tearDown()

    def test_extend_review_applies_tier_and_approval_atomically(self):
        fixture = ExecutionTests()
        fixture.setUp()
        try:
            job = fixture.create(approval_mode='manual', execution={'tier': 'basic'})
            job.update(status='blocked', final_review_count=2)
            verdict = {'verdict': 'REVISE', 'summary': 'Synthetic finding'}
            with patch.object(fixture.manager, 'launch'), patch.object(fixture.manager, 'extension_review', return_value=verdict):
                for approval, execution in [('bypass', {'tier': 'standard'}), ('scoped', {'tier': 'unknown'})]:
                    with self.assertRaises(ValueError):
                        fixture.manager.resume(job['id'], extend_review=True, approval=approval, execution=execution)
                    self.assertEqual(job['status'], 'blocked')
                    self.assertEqual(job['approval_mode'], 'manual')
                    self.assertEqual(job['execution']['tier'], 'basic')
                    self.assertFalse(job.get('extension_pending'))
                fixture.manager.resume(job['id'], extend_review=True, approval='scoped', execution={'tier': 'standard'})
            saved = fixture.manager.store.jobs()[job['id']]
            self.assertEqual((saved['status'], saved['approval_mode'], saved['execution']['tier']), ('queued', 'scoped', 'standard'))
            self.assertEqual(saved['execution']['codex']['model'], 'gpt-6.1-sol')
            self.assertTrue(saved['extension_pending'])
        finally:
            fixture.tearDown()


class ReviewModelObservationTests(unittest.TestCase):
    def test_reads_actual_turn_model_without_default_guess(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); review=root/'review'/'claudex-example';review.mkdir(parents=True)
            home=root/'home'; sessions=home/'sessions'/'2026'/'01'/'02';sessions.mkdir(parents=True)
            tid='00000000-0000-0000-0000-000000000001'
            (review/'stdout.txt').write_text(json.dumps({'type':'thread.started','thread_id':tid})+'\n')
            self.assertEqual(providers.codex_review_observations(root/'review',home),[])
            (sessions/('rollout-'+tid+'.jsonl')).write_text(json.dumps({'type':'turn_context','payload':{'model':'gpt-actual','effort':'medium'}})+'\n')
            observed=providers.codex_review_observations(root/'review',home)
            self.assertEqual(observed[0]['model'],'gpt-actual')
            self.assertEqual(observed[0]['session_id'],tid)
