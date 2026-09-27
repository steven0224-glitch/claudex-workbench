"""Startup-gated provider worker. The parent supplies config only after containment."""
import asyncio
from contextvars import ContextVar
import dataclasses
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import uuid

from processes import NO_WINDOW, exit_with_parent

SENSITIVE = {'authorization', 'api_key', 'access_token', 'refresh_token', 'password', 'secret', 'client_secret', 'bearer_token'}
EVENT_CONTEXT = ContextVar('event_context', default={})
EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
DELEGATE_SCHEMA = {'type': 'object', 'properties': {
    'provider': {'type': 'string', 'enum': ['claude', 'codex']},
    'task': {'type': 'string', 'minLength': 1, 'maxLength': 8000}},
    'required': ['provider', 'task'], 'additionalProperties': False}


def execution_settings(value=None):
    """Only explicit, job-local overrides; never mutate CLI configuration."""
    if value is None:
        value = {}
    if not isinstance(value, dict) or set(value) - {'claude', 'codex', 'subagents'}:
        raise ValueError('잘못된 모델 실행 설정입니다.')
    if type(value.get('subagents', False)) is not bool:
        raise ValueError('서브에이전트 설정은 켜기 또는 끄기여야 합니다.')
    result = {'subagents': value.get('subagents', False)}
    for provider in ('claude', 'codex'):
        selected = value.get(provider, {})
        if not isinstance(selected, dict) or set(selected) - {'model', 'effort'}:
            raise ValueError('모델과 노력 수준만 지정할 수 있습니다.')
        model, effort = selected.get('model', ''), selected.get('effort', '')
        if not isinstance(model, str) or (model and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:/\[\]-]{0,127}', model)):
            raise ValueError('모델 ID는 공백 없이 최대 128자로 입력하세요.')
        if not isinstance(effort, str) or effort not in ('', *EFFORTS):
            raise ValueError('지원하지 않는 노력 수준입니다.')
        result[provider] = {'model': model, 'effort': effort}
    return result


class Delegator:
    """Two fresh, read-only helper sessions per stage; no recursive delegation."""
    def __init__(self, cfg, bridge):
        self.cfg, self.bridge, self.calls = cfg, bridge, 0

    async def run(self, args):
        if not self.cfg.get('subagents') or self.cfg.get('subagent_id') or self.calls >= 2:
            raise ValueError('서브에이전트가 꺼져 있거나 단계당 2회 한도에 도달했습니다.')
        if (not isinstance(args, dict) or set(args) != {'provider', 'task'} or
                args['provider'] not in ('claude', 'codex') or not isinstance(args['task'], str) or
                not 1 <= len(args['task'].strip()) <= 8000):
            raise ValueError('서브에이전트 담당자와 1~8,000자의 작업을 지정하세요.')
        self.calls += 1
        provider, sid = args['provider'], uuid.uuid4().hex[:8]
        child = {**self.cfg, **self.cfg.get('execution', {}).get(provider, {}),
            'provider': provider, 'session_id': None, 'subagents': False, 'subagent_id': sid,
            'readonly': True, 'prompt': 'Original user request (scope and constraints only; do not execute the full task):\n'
                + self.cfg.get('user_request', self.cfg['prompt']) + '\n\nYour read-only subtask:\n' + args['task'], 'max_turns': 20}
        token = EVENT_CONTEXT.set({'subagent_id': sid, 'provider': provider})
        try:
            emit('subagent', state='started', text=args['task'])
            emit('execution', model=child.get('model', ''), effort=child.get('effort', ''), subagents=False)
            work = claude if provider == 'claude' else codex
            result = await asyncio.wait_for(work(child, self.bridge), 600)
            emit('subagent', state='completed', text=result)
            return result
        except BaseException as exc:
            emit('subagent', state='failed', text=str(exc) or type(exc).__name__)
            raise
        finally:
            EVENT_CONTEXT.reset(token)


def redact(value):
    if isinstance(value, dict):
        return {k: '[redacted]' if k.lower() in SENSITIVE else redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return re.sub(r'#pair=[A-Za-z0-9_-]+|\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9_]{16,}|github_pat_[A-Za-z0-9_]{16,})', '[redacted]', value)
    return value


def emit(kind, **data):
    data = {**EVENT_CONTEXT.get(), **data}
    if kind in ('tool', 'tool_result', 'diagnostic', 'hook', 'environment'):
        data = bounded(data)
    print(json.dumps(redact({'kind': kind, **data}), ensure_ascii=False, default=str), flush=True)


def bounded(value):
    if isinstance(value, dict):
        if value.get('type') in ('image', 'audio'):
            return {'type': value['type'], 'omitted': 'Binary media not retained in the timeline.'}
        return {k: bounded(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [bounded(v) for v in value[:100]] + (['[remaining items omitted]'] if len(value) > 100 else [])
    if isinstance(value, str) and len(value) > 64000:
        return value[:64000] + '\n[Timeline excerpt truncated at 64,000 characters; inspect the source for full evidence.]'
    return value


CLAUDE_WINDOWS = {'five_hour': '5h', 'seven_day': '7d', 'seven_day_opus': '7d-opus', 'seven_day_sonnet': '7d-sonnet', 'overage': 'overage'}


def claude_rate_limit(info):
    used = None if info.utilization is None else round(info.utilization * 100, 1)
    return {'source': 'claude', 'windows': [{'window': CLAUDE_WINDOWS.get(info.rate_limit_type, info.rate_limit_type or 'unknown'),
        'used_pct': used, 'resets_at': info.resets_at, 'status': info.status}]}


def codex_rate_limit(snapshot):
    windows = []
    for key in ('primary', 'secondary'):
        w = (snapshot or {}).get(key)
        if not isinstance(w, dict) or not isinstance(w.get('usedPercent'), (int, float)):
            continue  # Sparse updates omit windows; the host keeps the previous value.
        mins, used, reset = w.get('windowDurationMins'), w['usedPercent'], w.get('resetsAt')
        name = (f'{mins // 1440}d' if mins and mins % 1440 == 0 else f'{mins // 60}h' if mins and mins % 60 == 0
                else f'{mins}m' if mins else key)
        if reset and reset > 10**12:
            reset //= 1000
        # ponytail: Codex reports percentages only; 90% as the warning line mirrors Claude's allowed_warning.
        windows.append({'window': name, 'used_pct': used, 'resets_at': reset,
            'status': 'rejected' if used >= 100 else 'allowed_warning' if used >= 90 else 'allowed'})
    return {'source': 'codex', 'windows': windows}


def recovery_hint(seen):
    times = [w['resets_at'] for w in seen.values() if w.get('status') == 'rejected' and w.get('resets_at')]
    if not times:
        return '한도 복구 후 이어서 실행하세요. '
    return ('제공자 보고 리셋 예정 ' + time.strftime('%m-%d %H:%M', time.localtime(max(times)))
            + ' 이후 이어서 실행하세요(복구 보장은 아님). ')


def final_answer(messages):
    answer = [text for phase, text in messages if phase == 'final_answer']
    if not answer:
        answer = [text for phase, text in messages if phase is None][-1:]
    if not answer:
        raise RuntimeError('Codex completed without a final answer message.')
    return '\n\n'.join(answer)


def installed_runner(path=None):
    path = Path(path or Path.home() / '.agents/skills/claudex-loop/scripts/runner.py')
    if not path.is_file():
        raise RuntimeError('claudex-loop runner not found. Install the skill or set CLAUDEX_RUNNER.')
    spec = importlib.util.spec_from_file_location('claudex_installed_runner', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, path


def _version_key(name):
    return tuple(int(part) if part.isdigit() else -1 for part in name.split('.'))


def cli_path(provider):
    configured = os.environ.get('CLAUDEX_' + provider.upper() + '_CLI')
    candidates = [configured] if configured else []
    if provider == 'claude':
        candidates += [str(Path.home() / '.local/bin/claude.exe'), str(Path.home() / '.local/bin/claude'), shutil.which('claude')]
        # macOS desktop app bundles its CLI per version; prefer the newest.
        bundles = Path.home() / 'Library/Application Support/Claude/claude-code'
        versions = sorted(bundles.glob('*/claude.app/Contents/MacOS/claude'), key=lambda p: _version_key(p.parents[3].name), reverse=True)
        candidates += [str(p) for p in versions]
    else:
        candidates += [str(Path.home() / 'AppData/Roaming/npm/codex.cmd'), shutil.which('codex'),
            '/Applications/ChatGPT.app/Contents/Resources/codex', '/Applications/Codex.app/Contents/Resources/codex']
    return next((str(Path(p).resolve()) for p in candidates if p and Path(p).is_file()), None)


class Bridge:
    def __init__(self):
        self.pending = {}

    async def listen(self):
        while line := await asyncio.to_thread(sys.stdin.readline):
            try:
                value = json.loads(line)
                future = self.pending.get(value.get('id'))
                if future and not future.done():
                    future.set_result(value.get('answer', {}))
            except (ValueError, TypeError):
                emit('diagnostic', text='Ignored malformed host response.')

    async def ask(self, kind, message, **fields):
        qid = uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self.pending[qid] = future
        emit('question', id=qid, question_type=kind, message=message, **fields)
        try:
            return await future
        finally:
            self.pending.pop(qid, None)


def rules(cfg):
    research = cfg['kind'] != 'code'
    return (
        'You are working inside Claudex Workbench for its user. Respond in Korean unless requested otherwise. '
        'Read applicable project rules and relevant local files. Give short observable progress updates; do not reveal hidden reasoning. '
        'Do not operate the workbench server, its credentials, its own files, global CLI configuration, or approvals yourself. '
        'Use the workbench ask_user tool for consequential choices or missing input; do independent work before blocking. '
        'Do not commit, push, publish, deploy, buy, or message anyone unless the original task explicitly authorizes that specific action. '
        'Preserve existing user edits. Do not reset, clean or stash. Never claim checks passed without observed command output. '
        'Artifact names beginning with _claudex- are reserved for the host; do not write them. '
        + ('You may use the workbench delegate tool for independent read-only subtasks with Claude or Codex. '
           'At most two calls per stage, ten minutes each. Provide the complete bounded task and necessary file paths; '
           'helpers do not inherit conversation history. They are helpers, not the independent final reviewer. '
           if cfg.get('subagents') else 'Do not delegate or launch other agent/model processes. ')
        + ('Use supplied local material only. Do not search for new literature or silently fetch external sources. '
           'If material is missing, ask which claim needs evidence, why current material is insufficient, and what source is required. '
           'Distinguish source facts, inferences and unvalidated hypotheses. Cite inspected file paths and pages; disclose extraction gaps. '
           'Preserve research history. Return a complete report; the application saves it as a Markdown artifact. '
           if research else '')
        + ('This phase is planning/read-only: do not modify project files. ' if cfg.get('readonly') else '')
        + f"Selected project: {cfg['project']}. Artifact directory, if writing artifacts is explicitly permitted: {cfg['artifact_dir']}. "
    )


async def claude(cfg, bridge):
    from claude_agent_sdk import (ClaudeSDKClient, ClaudeAgentOptions, create_sdk_mcp_server, tool,
        HookMatcher, PermissionResultAllow, PermissionResultDeny, AssistantMessage, UserMessage,
        SystemMessage, ResultMessage, TextBlock, ToolUseBlock, ToolResultBlock, RateLimitEvent)

    executable = cli_path('claude')
    if not executable or Path(executable).suffix.lower() in ('.cmd', '.bat'):
        raise RuntimeError('A native Claude CLI is required. Set CLAUDEX_CLAUDE_CLI to the claude executable.')
    research = cfg['kind'] != 'code'
    readonly = cfg.get('readonly', False)
    delegator = Delegator(cfg, bridge)

    @tool('delegate', 'Delegate a read-only analysis to a fresh Claude or Codex session; at most two per stage.', DELEGATE_SCHEMA)
    async def delegate(args):
        try:
            text = await delegator.run(args)
            return {'content': [{'type': 'text', 'text': text}]}
        except Exception as exc:
            return {'content': [{'type': 'text', 'text': str(exc) or type(exc).__name__}], 'is_error': True}

    @tool('ask_user', 'Ask the workbench user for a decision or missing material. Only block when necessary.',
          {'type': 'object', 'properties': {'question': {'type': 'string'}, 'options': {'type': 'array', 'items': {'type': 'string'}}}, 'required': ['question']})
    async def ask_user(args):
        answer = await bridge.ask('input', args['question'], options=args.get('options', []))
        return {'content': [{'type': 'text', 'text': answer.get('text', '')}]}

    def deny(reason):
        return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny', 'permissionDecisionReason': reason}}

    async def gate(data, tool_id, context):
        name, inputs = data.get('tool_name', ''), data.get('tool_input', {})
        emit('tool', name=name, input=inputs, tool_id=tool_id)
        if f"127.0.0.1:{cfg['port']}" in json.dumps(inputs):
            return deny('Agents must not operate the workbench control endpoint.')
        if research and name in ('WebSearch', 'WebFetch'):
            return deny('Supplied-material policy. Ask the user for the missing literature instead.')
        if readonly and name in ('Write', 'Edit', 'MultiEdit', 'NotebookEdit'):
            return deny('This phase is read-only. Return the report for the host to save.')
        if name in ('Agent', 'Task', 'Workflow'):
            return deny('Use the bounded workbench delegate tool when enabled.')
        if name == 'mcp__workbench__ask_user' or (name == 'mcp__workbench__delegate' and cfg.get('subagents')):
            return {}
        if (readonly or research) and (name in ('Bash', 'PowerShell', 'Agent', 'Task') or name.startswith('mcp__')):
            answer = await bridge.ask('approval', f'{name} 실행 허용', details=inputs,
                explanation='프로젝트 원본과 자료 범위를 유지하는 작업인지 확인해주세요. 새 문헌 수집은 별도 요청 대상입니다.')
            return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'allow'}} if answer.get('approved') is True else deny('User did not approve this tool call.')
        return {}

    async def permission(name, inputs, context):
        if name == 'AskUserQuestion':
            if any(q.get('isSecret') for q in inputs.get('questions', [])):
                return PermissionResultDeny(message='Use the existing CLI or service login; do not enter credentials into the workbench.')
            answer = await bridge.ask('questions', '작업에 필요한 선택', questions=inputs.get('questions', []))
            return PermissionResultAllow(updated_input={**inputs, 'answers': answer.get('values', {})})
        if not readonly and name in ('Write', 'Edit', 'MultiEdit'):
            candidate = Path(inputs.get('file_path', '')).resolve()
            if candidate.is_relative_to(Path(cfg['project']).resolve()):
                return PermissionResultAllow(updated_input=inputs)
        answer = await bridge.ask('approval', f'{name} 권한 요청', details=inputs)
        return PermissionResultAllow(updated_input=inputs) if answer.get('approved') is True else PermissionResultDeny(message='User declined.')

    options = ClaudeAgentOptions(
        model=cfg.get('model') or None, effort=cfg.get('effort') or None,
        cli_path=executable, cwd=cfg['project'], setting_sources=['user', 'project', 'local'],
        system_prompt={'type': 'preset', 'preset': 'claude_code', 'append': rules(cfg)},
        permission_mode='default', resume=cfg.get('session_id'),
        mcp_servers={'workbench': create_sdk_mcp_server('workbench', tools=[ask_user, delegate] if cfg.get('subagents') else [ask_user])},
        allowed_tools=['mcp__workbench__ask_user'] + (['mcp__workbench__delegate'] if cfg.get('subagents') else []), can_use_tool=permission,
        disallowed_tools=['Agent', 'Task', 'Workflow'],
        hooks={'PreToolUse': [HookMatcher(hooks=[gate], timeout=86400)]},
        include_hook_events=True, max_turns=cfg.get('max_turns', 80),
        stderr=lambda text: emit('diagnostic', text=text),
    )
    final, seen = None, {}
    async with ClaudeSDKClient(options=options) as client:
        await client.query(cfg['prompt'])
        async for message in client.receive_response():
            if isinstance(message, SystemMessage) and message.subtype == 'init':
                emit('session', session_id=message.data.get('session_id'), model=message.data.get('model'),
                    tools=message.data.get('tools', []), mcp_servers=message.data.get('mcp_servers', []))
            elif isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock):
                        emit('message', text=block.text, model=message.model)
                    # ToolUse is already observed by PreToolUse. Thinking blocks are never emitted.
            elif isinstance(message, UserMessage) and isinstance(message.content, list):
                for block in message.content:
                    if isinstance(block, ToolResultBlock):
                        emit('tool_result', tool_id=block.tool_use_id, content=block.content, is_error=block.is_error)
            elif isinstance(message, RateLimitEvent):
                limit = claude_rate_limit(message.rate_limit_info)
                seen.update({w['window']: w for w in limit['windows']})
                emit('rate_limit', **limit)
            elif isinstance(message, ResultMessage):
                emit('session', session_id=message.session_id)
                emit('usage', usage=message.usage)
                if message.is_error:
                    detail = '; '.join(part for part in [message.result, *(message.errors or [])] if part) or message.subtype
                    if message.api_error_status == 429:
                        detail = 'Claude 요청이 한도 제한(HTTP 429)으로 거절됐습니다. ' + recovery_hint(seen) + detail
                    elif message.api_error_status:
                        detail = f'Claude API 오류 (HTTP {message.api_error_status}): ' + detail
                    raise RuntimeError(detail)
                final = message.result or ''
            elif 'hook' in type(message).__name__.lower() and dataclasses.is_dataclass(message):
                emit('hook', event=dataclasses.asdict(message))
    if final is None:
        raise RuntimeError('Claude exited without a successful result message.')
    return final


async def codex(cfg, bridge):
    delegator = Delegator(cfg, bridge)
    runner, _ = installed_runner(cfg.get('runner'))
    argv = runner.cli_prefix('codex', cli_path('codex')) + ['app-server', '--stdio']
    proc = await asyncio.create_subprocess_exec(*argv, cwd=cfg['project'], stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, creationflags=NO_WINDOW,
        limit=8 * 1024 * 1024)  # Full config responses can exceed asyncio's default 64 KiB line limit.
    pending, serial = {}, 0
    completed = asyncio.get_running_loop().create_future()
    finals, seen = [], {}
    handlers = set()

    def note_limits(snapshot):
        limit = codex_rate_limit(snapshot)
        if limit['windows']:
            seen.update({w['window']: w for w in limit['windows']})
            emit('rate_limit', **limit)

    async def send(value):
        proc.stdin.write((json.dumps(value) + '\n').encode())
        await proc.stdin.drain()

    async def call(method, params):
        nonlocal serial
        serial += 1
        number = serial
        future = asyncio.get_running_loop().create_future()
        pending[number] = future
        await send({'id': number, 'method': method, 'params': params})
        try:
            return await asyncio.wait_for(future, 180)
        finally:
            pending.pop(number, None)

    async def handle_request(msg):
        try:
            await respond(msg)
        except Exception as exc:
            await send({'id': msg['id'], 'error': {'code': -32603, 'message': str(exc)}})
            if not completed.done():
                completed.set_exception(exc)

    async def respond(msg):
        method, p = msg['method'], msg.get('params', {})
        result = None
        if method == 'item/tool/call' and p.get('tool') == 'workbench_delegate':
            try:
                answer = await delegator.run(p.get('arguments', {}))
                result = {'success': True, 'contentItems': [{'type': 'inputText', 'text': answer}]}
            except Exception as exc:
                result = {'success': False, 'contentItems': [{'type': 'inputText', 'text': str(exc) or type(exc).__name__}]}
        elif method == 'item/tool/call' and p.get('tool') == 'workbench_ask_user':
            args = p.get('arguments', {})
            answer = await bridge.ask('input', args.get('question', '추가 정보가 필요합니다.'), options=args.get('options', []))
            result = {'success': True, 'contentItems': [{'type': 'inputText', 'text': answer.get('text', '')}]}
        elif method in ('item/tool/requestUserInput', 'tool/requestUserInput'):
            if any(q.get('isSecret') for q in p.get('questions', [])):
                raise RuntimeError('비밀 값은 작업실에 입력하지 마세요. 기존 CLI/서비스 로그인에서 처리하세요.')
            answer = await bridge.ask('questions', '작업에 필요한 선택', questions=p.get('questions', []))
            result = {'answers': {q['id']: {'answers': [answer.get('values', {}).get(q['id'], '')]} for q in p.get('questions', [])}}
        elif method == 'mcpServer/elicitation/request':
            if p.get('mode') == 'url':
                emit('diagnostic', text='MCP URL 인증 요청: 해당 서비스의 기존 로그인 도구에서 처리한 뒤 재개하세요.')
                result = {'action': 'decline', 'content': None}
            else:
                if any(s.get('format') == 'password' or s.get('isSecret') for s in p.get('requestedSchema', {}).get('properties', {}).values()):
                    raise RuntimeError('인증 정보 양식은 기존 CLI/서비스 로그인에서 처리하세요.')
                answer = await bridge.ask('form', p.get('message', 'MCP 요청'), schema=p.get('requestedSchema', {}), details=p.get('_meta', {}))
                content = answer.get('values', {})
                if answer.get('approved') is True:
                    import jsonschema
                    jsonschema.validate(content, p.get('requestedSchema', {}))
                result = {'action': 'accept' if answer.get('approved') is True else 'decline', 'content': content if answer.get('approved') is True else None}
        elif method.endswith('/requestApproval'):
            endpoint = re.search(r'(?:127\.0\.0\.1|localhost|\[::1\]):' + str(cfg['port']) + r'\b', json.dumps(p), re.I)
            if endpoint or (cfg.get('readonly') and ('fileChange' in method or 'permissions' in method)):
                result = {'permissions': {}, 'scope': 'turn'} if 'permissions' in method else {'decision': 'decline'}
            else:
                answer = await bridge.ask('approval', p.get('reason') or '실행 권한 요청', details=p)
                if 'permissions' in method:
                    result = {'permissions': p.get('permissions', {}) if answer.get('approved') is True else {}, 'scope': 'turn'}
                else:
                    result = {'decision': 'accept' if answer.get('approved') is True else 'decline'}
        if result is None:
            await send({'id': msg['id'], 'error': {'code': -32601, 'message': 'Unsupported host request; not auto-approved.'}})
            emit('diagnostic', text='지원하지 않는 요청을 승인하지 않았습니다: ' + method)
        else:
            await send({'id': msg['id'], 'result': result})

    async def read_stdout():
        try:
            while line := await proc.stdout.readline():
                msg = json.loads(line)
                method, params = msg.get('method'), msg.get('params', {})
                if not method and msg.get('id') in pending:
                    future = pending[msg['id']]
                    if not future.done():
                        future.set_exception(RuntimeError(str(msg['error']))) if 'error' in msg else future.set_result(msg.get('result'))
                elif method and 'id' in msg:
                    task = asyncio.create_task(handle_request(msg))
                    handlers.add(task)
                    task.add_done_callback(handlers.discard)
                elif method == 'item/started':
                    item = params.get('item', {})
                    if item.get('type') not in ('reasoning', 'agentMessage', 'userMessage'):
                        emit('tool', name=item.get('type'), item=item)
                elif method == 'item/completed':
                    item = params.get('item', {})
                    if item.get('type') == 'agentMessage':
                        finals.append((item.get('phase'), item.get('text', '')))
                        emit('message', text=item.get('text', ''))
                    elif item.get('type') not in ('reasoning', 'userMessage'):
                        emit('tool_result', item=item)
                elif method == 'thread/tokenUsage/updated':
                    emit('usage', usage=params.get('tokenUsage'))
                elif method == 'account/rateLimits/updated':
                    note_limits(params.get('rateLimits'))
                elif method and method.startswith('hook/'):
                    emit('hook', event=params)
                elif method == 'mcpServer/startupStatus/updated':
                    emit('environment', event=params)
                elif method == 'error':
                    emit('diagnostic', text=str(params))
                elif method == 'turn/completed' and not completed.done():
                    completed.set_result(params.get('turn', {}))
            if not completed.done():
                completed.set_exception(RuntimeError('Codex app-server closed before turn completion.'))
        except BaseException as exc:
            if not completed.done():
                completed.set_exception(exc)
            for future in pending.values():
                if not future.done():
                    future.set_exception(exc)

    async def read_stderr():
        while line := await proc.stderr.readline():
            emit('diagnostic', text=line.decode('utf-8', errors='replace'))

    reader, errors = asyncio.create_task(read_stdout()), asyncio.create_task(read_stderr())
    try:
        await call('initialize', {'clientInfo': {'name': 'claudex_workbench', 'version': '0.1.0'}, 'capabilities': {'experimentalApi': True}})
        await send({'method': 'initialized', 'params': {}})
        try:
            note_limits((await asyncio.wait_for(call('account/rateLimits/read', {}), 15) or {}).get('rateLimits'))
        except Exception as exc:  # Quota display is advisory; API-key logins or older CLIs may not report it.
            emit('diagnostic', text=f'Codex 한도 조회를 건너뜁니다: {exc}')
        overrides = {'features.multi_agent': False, 'features.multi_agent_v2': False}
        if cfg.get('effort'):
            overrides['model_reasoning_effort'] = cfg['effort']
        if cfg['kind'] != 'code' or cfg.get('readonly'):
            effective = (await call('config/read', {'includeLayers': False, 'cwd': cfg['project']})).get('config', {})
            overrides['web_search'] = 'disabled'
            for group in ('mcp_servers', 'apps'):
                for name, settings in (effective.get(group) or {}).items():
                    if isinstance(settings, dict):
                        overrides[f'{group}.{name}.default_tools_approval_mode'] = 'prompt'
                        for tool_name in (settings.get('tools') or {}):
                            overrides[f'{group}.{name}.tools.{tool_name}.approval_mode'] = 'prompt'
            overrides['apps._default.default_tools_approval_mode'] = 'prompt'
        params = {'cwd': cfg['project'], 'sandbox': 'read-only' if cfg.get('readonly') else 'workspace-write',
            'approvalPolicy': 'on-request', 'approvalsReviewer': 'user', 'config': overrides,
            'developerInstructions': rules(cfg)}
        if cfg.get('model'):
            params['model'] = cfg['model']
        if cfg.get('session_id'):
            params['threadId'] = cfg['session_id']
            started = await call('thread/resume', params)
        else:
            params['developerInstructions'] = rules(cfg)
            params['dynamicTools'] = [{'type': 'function', 'name': 'workbench_ask_user', 'description': 'Ask the application user for a consequential decision or missing material.',
                'inputSchema': {'type': 'object', 'properties': {'question': {'type': 'string'}, 'options': {'type': 'array', 'items': {'type': 'string'}}}, 'required': ['question'], 'additionalProperties': False}}]
            # Register at thread creation, including planning; the host gates calls per phase.
            if cfg.get('execution', {}).get('subagents') and not cfg.get('subagent_id'):
                params['dynamicTools'].append({'type': 'function', 'name': 'workbench_delegate',
                    'description': 'Delegate a read-only subtask to Claude or Codex, at most two per stage.', 'inputSchema': DELEGATE_SCHEMA})
            started = await call('thread/start', params)
        thread_id = started['thread']['id']
        emit('session', session_id=thread_id, model=started.get('model'), effort=started.get('reasoningEffort'), sandbox=started.get('sandbox'))
        turn_params = {'threadId': thread_id, 'input': [{'type': 'text', 'text': rules(cfg) + '\n\n' + cfg['prompt']}], 'approvalPolicy': 'on-request', 'approvalsReviewer': 'user'}
        for key in ('model', 'effort'):
            if cfg.get(key):
                turn_params[key] = cfg[key]
        await call('turn/start', turn_params)
        turn = await completed
        if turn.get('status') != 'completed':
            error = turn.get('error') or {}
            detail = str(error or turn.get('status'))
            if isinstance(error, dict) and error.get('codexErrorInfo') in ('usageLimitExceeded', 'rateLimitExceeded'):
                detail = 'Codex 요청이 사용 한도로 거절됐습니다. ' + recovery_hint(seen) + detail
            raise RuntimeError(detail)
        return final_answer(finals)
    finally:
        for task in handlers:
            task.cancel()
        reader.cancel()
        errors.cancel()
        if proc.returncode is None:
            proc.terminate()
            await proc.wait()


async def review_preflight(cfg, runner):
    folder = Path(cfg['review_dir'])
    folder.mkdir(parents=True, exist_ok=True)
    paths = cfg.get('preflight_files', [cfg['packet']])
    manifest = folder / 'required-files.json'
    manifest.write_text(json.dumps(paths, ensure_ascii=False), encoding='utf-8')
    argv = [sys.executable, '-X', 'utf8', str(Path(__file__).with_name('preflight.py')), str(manifest)]
    context = 'worker OS identity (Claude tool-level permissions remain untested)'
    if cfg['provider'] == 'codex':
        home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
        profile = ['-p', 'claudex-review'] if (home / 'claudex-review.config.toml').is_file() else []
        argv = runner.cli_prefix('codex', cli_path('codex')) + profile + ['sandbox', '-c', 'sandbox_mode="read-only"', '-c', 'approval_policy="never"', '--'] + argv
        context = 'Codex read-only sandbox, project cwd' + (', review profile' if profile else '')
    emit('diagnostic', text=f'검토 전 필수 파일 {len(paths)}개 접근 확인: {context}')
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(*argv, cwd=cfg['project'], stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, creationflags=NO_WINDOW)
        out, err = await asyncio.wait_for(proc.communicate(), 120)
        if proc.returncode:
            raise RuntimeError((err or out).decode('utf-8', errors='replace')[-4000:])
        results = json.loads(out.decode('utf-8'))
        if not isinstance(results, list) or [r['path'] for r in results] != list(dict.fromkeys(paths)):
            raise ValueError('접근 확인 결과가 요청 파일 목록과 다릅니다.')
    except asyncio.TimeoutError:
        results = [{'path': '(preflight process)', 'error': '파일 접근 확인이 120초를 초과했습니다. 연결된 드라이브와 파일 동기화 상태를 확인하거나 작업 폴더를 줄이세요.'}]
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        results = [{'path': '(preflight process)', 'error': str(exc) or type(exc).__name__}]
    finally:
        if proc is not None and proc.returncode is None:
            proc.kill()
            await proc.wait()
    receipt = json.dumps({'context': context, 'files': results}, ensure_ascii=False, indent=2)
    (folder / 'preflight.json').write_text(receipt, encoding='utf-8')
    location = str(folder / 'preflight.json')
    if cfg.get('artifact_dir'):
        copy_name = '_claudex-preflight-' + uuid.uuid4().hex + '.json'
        try:
            with (Path(cfg['artifact_dir']) / copy_name).open('x', encoding='utf-8') as stream:
                stream.write(receipt)
            location = f'결과 파일의 {copy_name} (원본 기록: {location})'
        except OSError as exc:
            emit('diagnostic', text=f'접근 점검 기록의 다운로드 사본을 저장하지 못했습니다: {exc}. 전체 기록: {location}')
    failures = [r for r in results if r.get('error')]
    if failures:
        # Bound both item count and characters; full paths/errors remain in the receipt.
        details = '\n'.join((r['path'] + ': ' + r['error'])[:600] for r in failures[:10])
        message = f'필수 파일 접근 확인 실패 {len(failures)}건. 모델 검토는 실행하지 않았습니다.\n{details}\n표시는 최대 10건·항목당 600자입니다. 전체 목록: {location}'
        emit('message', text=message)
        return message
    return None


async def review(cfg):
    runner, path = installed_runner(cfg.get('runner'))
    if not cli_path(cfg['provider']):
        raise RuntimeError('검사자 CLI를 찾지 못했습니다: ' + cfg['provider'])
    failure = await review_preflight(cfg, runner)
    if failure:
        return json.dumps({'preflight_failed': failure}, ensure_ascii=False)
    mode = cfg.get('review_mode', 'review')
    argv = [sys.executable, str(path), mode, '--host', cfg['lead'], '--repo', cfg['project'],
        '--plan', cfg['packet'], '--cli', cli_path(cfg['provider']), '--artifacts', cfg['review_dir']]
    for key in ('model', 'effort'):
        if cfg.get(key):
            argv += ['--' + key, cfg[key]]
    if mode == 'inspect':
        argv += ['--builder', cfg['lead'], '--base', cfg['base']]
    if not cli_path(cfg['provider']):
        raise RuntimeError('검사자 CLI를 찾지 못했습니다: ' + cfg['provider'])
    argv += ['--timeout', '1700']
    emit('diagnostic', text='독립 검사자를 시작합니다. 검사 중에는 결과가 도착할 때까지 별도 활동 출력이 없을 수 있습니다.')
    proc = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, creationflags=NO_WINDOW)
    out, err = await asyncio.wait_for(proc.communicate(), 1770)
    results = list(Path(cfg['review_dir']).glob('claudex-*/result.json'))
    if proc.returncode or len(results) != 1:
        raise RuntimeError(redact((err or out).decode('utf-8', errors='replace')) or 'Review worker failed.')
    result = json.loads(results[0].read_text(encoding='utf-8'))
    if result.get('status') != 'completed':
        raise RuntimeError(str(result.get('error') or 'Review did not complete.'))
    verdict = runner.validate_review(result['response'])
    emit('review', review=verdict, observed_models=result.get('observed_models', []), usage=result.get('usage'))
    return json.dumps(verdict, ensure_ascii=False)


async def main(cfg):
    # Credentials for billed API clients are not forwarded; existing CLI subscription login is used.
    for key in ('ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'CLAUDECODE'):
        os.environ.pop(key, None)
    bridge = Bridge()
    listener = asyncio.create_task(bridge.listen())
    try:
        if cfg['mode'] == 'review':
            result = await review(cfg)
        else:
            result = await (claude(cfg, bridge) if cfg['provider'] == 'claude' else codex(cfg, bridge))
        emit('result', text=result)
    except BaseException as exc:
        emit('failure', error=str(exc) or type(exc).__name__)
        raise
    finally:
        listener.cancel()
        # Exit the gated worker without waiting for a blocked stdin thread; parent empties its Job Object.


if __name__ == '__main__':
    exit_with_parent()
    config = json.loads(sys.stdin.readline())
    if config.get('expected_pid', os.getpid()) != os.getpid():
        emit('failure', error='Worker interpreter differs from the contained process; execution refused.')
        raise SystemExit(1)
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(main(config))
    except BaseException:
        sys.stdout.flush()
        os._exit(1)
    sys.stdout.flush()
    os._exit(0)
