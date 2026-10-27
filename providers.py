"""Startup-gated provider worker. The parent supplies config only after containment."""
import asyncio
from contextvars import ContextVar
import dataclasses
from datetime import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import uuid

from processes import exit_with_parent

SENSITIVE = {'authorization', 'api_key', 'access_token', 'refresh_token', 'password', 'secret', 'client_secret', 'bearer_token'}
EVENT_CONTEXT = ContextVar('event_context', default={})
EFFORTS = ('low', 'medium', 'high')
COMPACT_TIMEOUT = 300
DELEGATE_MODELS = {'claude': {'claude-sonnet-5-5', 'claude-opus-5-5'}, 'codex': {'gpt-6.1-sol'}}
DELEGATE_EFFORTS = {model: {'low', 'medium', 'high'} for models in DELEGATE_MODELS.values() for model in models}
DELEGATE_SCHEMA = {'type': 'object', 'properties': {
    'provider': {'type': 'string', 'enum': sorted(DELEGATE_MODELS)},
    'task': {'type': 'string', 'minLength': 1, 'maxLength': 8000},
    'model': {'type': 'string', 'enum': sorted(DELEGATE_EFFORTS)}, 'effort': {'type': 'string', 'enum': ['low', 'medium', 'high']},
    'reason': {'type': 'string', 'minLength': 1, 'maxLength': 240, 'description': 'BASIC/STANDARD/HARD; task complexity; why this model and effort suffice; escalation trigger'}},
    'required': ['provider', 'task'], 'additionalProperties': False}


def execution_settings(value=None):
    """Job-local tier defaults with optional explicit model overrides."""
    if value is None:
        value = {}
    if not isinstance(value, dict) or set(value) - {'tier', 'claude', 'codex', 'subagents'}:
        raise ValueError('잘못된 모델 실행 설정입니다.')
    tier = value.get('tier', 'orchestrated')
    if tier not in ('basic', 'standard', 'deep', 'orchestrated'):
        raise ValueError('지원하지 않는 작업 티어입니다.')
    if type(value.get('subagents', tier != 'basic')) is not bool:
        raise ValueError('서브에이전트 설정은 켜기 또는 끄기여야 합니다.')
    defaults = {'basic': (('claude-sonnet-5-5', 'medium'), ('gpt-6.1-sol', 'low')),
                'standard': (('claude-opus-5-5', 'medium'), ('gpt-6.1-sol', 'medium')),
                'deep': (('fable', 'high'), ('gpt-6-astra', 'high')),
                'orchestrated': (('fable', 'high'), ('gpt-6-astra', 'high'))}
    result = {'tier': tier, 'subagents': value.get('subagents', tier != 'basic')}
    for index, provider in enumerate(('claude', 'codex')):
        selected = value.get(provider, {})
        if not isinstance(selected, dict) or set(selected) - {'model', 'effort'}:
            raise ValueError('모델과 노력 수준만 지정할 수 있습니다.')
        model, effort = selected.get('model', defaults[tier][index][0]), selected.get('effort', defaults[tier][index][1])
        if not isinstance(model, str) or (model and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:/\[\]-]{0,127}', model)):
            raise ValueError('모델 ID는 공백 없이 최대 128자로 입력하세요.')
        if not isinstance(effort, str) or effort not in ('', *EFFORTS):
            raise ValueError('지원하지 않는 노력 수준입니다.')
        result[provider] = {'model': model, 'effort': effort}
    return result


def approval_mode(value='scoped'):
    if value not in ('manual', 'scoped'):
        raise ValueError('승인 방식은 범위 내 자동 또는 매번 확인이어야 합니다.')
    return value


def installed_read_roots(project):
    """Resolve only known installed skill/plugin trees and their direct skill links."""
    home = Path.home()
    roots = [home / '.claude/skills', home / '.codex/skills',
             home / '.claude/plugins/cache', home / '.codex/plugins/cache',
             home / '.agents/skills', Path(project) / '.agents/skills']
    allowed = []
    for root in roots:
        if not root.is_dir():
            continue
        resolved = root.resolve()
        if resolved != home and not home.is_relative_to(resolved):
            allowed.append(resolved)
        try:
            for entry in root.iterdir():
                if entry.is_symlink():
                    target = entry.resolve()
                    if (target != home and not home.is_relative_to(target) and
                            ((target.is_dir() and (target / 'SKILL.md').is_file()) or
                            (target.is_file() and target.suffix.lower() == '.md'))):
                        allowed.append(target)
        except OSError:
            pass
    return allowed


def scoped_access(cfg, name, inputs):
    """Resolve paths before allowing native file tools; no shell-text allowlist."""
    if cfg.get('approval_mode') != 'scoped':
        return False
    project = Path(cfg['project']).resolve()
    scratch = Path(cfg['scratch_dir']).resolve()
    key = 'file_path' if name in ('Read', 'Write', 'Edit', 'MultiEdit') else 'path'
    raw = inputs.get(key, str(project))
    if not isinstance(raw, str):
        return False
    path = Path(raw)
    path = (project / path).resolve() if not path.is_absolute() else path.resolve()
    protected = [Path.home() / '.ssh', Path.home() / '.aws',
                 Path.home() / '.codex/auth.json', Path.home() / '.claude/.credentials.json']
    if any(path == secret or path.is_relative_to(secret) for secret in protected):
        return False
    if name == 'Glob':
        pattern = inputs.get('pattern', '')
        if not isinstance(pattern, str) or Path(pattern).is_absolute() or '..' in Path(pattern).parts:
            return False
    if name in ('Read', 'Glob', 'Grep'):
        if path.is_relative_to(project) or path.is_relative_to(scratch):
            return True
        instructions = {Path.home() / '.claude/CLAUDE.md', Path.home() / '.codex/AGENTS.md',
                        Path.home() / '.claude/AGENTS.md'}
        if name == 'Read' and path in {p.resolve() for p in instructions if p.is_file()}:
            return True
        return any(path.is_relative_to(root) for root in installed_read_roots(project))
    if name in ('Write', 'Edit', 'MultiEdit'):
        return path.is_relative_to(scratch)
    return False


CLAUDE_SETTINGS = ('.claude', '.mcp.json')


def settings_fingerprint(project):
    """Content hashes of the project files Claude loads as settings, hooks, skills, agents and MCP servers.

    Git-ignored files count too: settings.local.json is usually ignored.
    """
    root, found = Path(project), {}
    for name in CLAUDE_SETTINGS:
        top = root / name
        paths = [top] if top.is_file() or top.is_symlink() else sorted(p for p in top.rglob('*') if p.is_file() or p.is_symlink()) if top.is_dir() else []
        for path in paths[:2000]:
            key = path.relative_to(root).as_posix()
            try:
                found[key] = 'link:' + os.readlink(path) if path.is_symlink() else hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                found[key] = 'unreadable'
    return found


def scoped_settings(cfg):
    """Use the native OS sandbox, never a blanket Bash permission override."""
    project, scratch = str(Path(cfg['project']).resolve()), str(Path(cfg['scratch_dir']).resolve())
    app_root = str(Path(__file__).resolve().parent)
    protected = [app_root, str(Path.home() / '.ssh'), str(Path.home() / '.aws'),
                 str(Path.home() / '.codex/auth.json'), str(Path.home() / '.claude/.credentials.json')]
    return {
        'permissions': {'deny': ['WebFetch', 'WebSearch'], 'ask': ['Bash(git push *)', 'Bash(git commit *)']},
        'sandbox': {
            'enabled': True, 'failIfUnavailable': True, 'autoAllowBashIfSandboxed': True,
            'allowUnsandboxedCommands': False, 'excludedCommands': [],
            'filesystem': {'disabled': False, 'allowWrite': [scratch],
                           'denyWrite': [app_root] + ([project] if cfg.get('readonly') else []),
                           'denyRead': protected},
            'network': {'allowedDomains': [], 'deniedDomains': ['*'], 'allowUnixSockets': [],
                        'allowAllUnixSockets': False, 'allowLocalBinding': False},
        },
    }


class Delegator:
    """Fresh bounded provider sessions; no recursive delegation."""
    def __init__(self, cfg, bridge):
        self.cfg, self.bridge, self.calls = cfg, bridge, 0
        self.slots = asyncio.Semaphore(2)

    async def run(self, args):
        orchestrated = self.cfg.get('execution', {}).get('tier') == 'orchestrated'
        limit = 6 if orchestrated else 2
        if not self.cfg.get('subagents') or self.cfg.get('subagent_id') or self.calls >= limit:
            raise ValueError(f'서브에이전트가 꺼져 있거나 단계당 {limit}회 한도에 도달했습니다.')
        if (not isinstance(args, dict) or set(args) - {'provider', 'task', 'model', 'effort', 'reason'} or
                not {'provider', 'task'} <= set(args) or
                args['provider'] not in ('claude', 'codex') or not isinstance(args['task'], str) or
                not 1 <= len(args['task'].strip()) <= 8000):
            raise ValueError('서브에이전트 담당자와 1~8,000자의 작업을 지정하세요.')
        legacy_request = set(args) == {'provider', 'task'}
        if orchestrated and not legacy_request and not {'model', 'effort', 'reason'} <= set(args):
            raise ValueError('오케스트레이터는 모델·노력·배정 이유를 함께 명시해야 합니다.')
        provider = args['provider']
        if 'model' in args and (not isinstance(args['model'], str) or args['model'] not in DELEGATE_MODELS[provider]):
            raise ValueError('담당 제공자와 모델 ID가 맞지 않거나 지원하지 않습니다.')
        selected_model = args.get('model', 'claude-opus-5-5' if provider == 'claude' else 'gpt-6.1-sol')
        if 'effort' in args and (not isinstance(args['effort'], str) or args['effort'] not in DELEGATE_EFFORTS.get(selected_model, set())):
            raise ValueError('선택한 모델에서 지원하지 않는 위임 노력 수준입니다.')
        if 'reason' in args and (not isinstance(args['reason'], str) or not 1 <= len(args['reason'].strip()) <= 240):
            raise ValueError('배정 이유는 1~240자로 적으세요.')
        self.calls += 1
        sid = uuid.uuid4().hex[:8]
        child = {**self.cfg, **self.cfg.get('execution', {}).get(provider, {}),
            'provider': provider, 'session_id': None, 'subagents': False, 'subagent_id': sid,
            'orchestrator_skill': '',
            'readonly': not orchestrated or self.cfg.get('readonly', False) or self.cfg.get('kind') != 'code',
            'prompt': 'Original user request (scope and constraints only; do not execute the full task):\n'
                + self.cfg.get('user_request', self.cfg['prompt']) + '\n\nYour bounded subtask:\n' + args['task'], 'max_turns': 20}
        child.update(model=selected_model, effort=args.get('effort', 'medium'))
        token = EVENT_CONTEXT.set({'subagent_id': sid, 'provider': provider})
        try:
            emit('subagent', state='started', text=args['task'], model=child.get('model', ''),
                 effort=child.get('effort', ''), reason=args.get('reason', 'Legacy request: routine default'), assigned_by=self.cfg['provider'])
            emit('execution', model=child.get('model', ''), effort=child.get('effort', ''), subagents=False)
            async with self.slots:
                work = claude if provider == 'claude' else codex
                result = await asyncio.wait_for(work(child, self.bridge), 600)
            emit('subagent', state='completed', text=result)
            return result
        except BaseException as exc:
            emit('subagent', state='failed', text=str(exc) or type(exc).__name__)
            raise
        finally:
            EVENT_CONTEXT.reset(token)


SENSITIVE_KEYS = {key.replace('_', '') for key in SENSITIVE} | {'idtoken', 'cookie'}
STDERR_SECRET = re.compile(r'''(["']?\b(?:(?:api|access|refresh|id|bearer)[-_]?(?:key|token)|client[-_]?secret|authorization|password|secret|cookie)\b["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s,;}\]]+)''', re.I)
STDERR_SCHEME = re.compile(r'\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+', re.I)
ANSI = re.compile(r'\x1b\[[0-9;?]*[ -/]*[@-~]')  # Terminal colour a CLI keeps on a pipe.


def redact(value):
    if isinstance(value, dict):
        return {k: '[redacted]' if re.sub(r'[-_]', '', k.lower()) in SENSITIVE_KEYS else redact(v) for k, v in value.items()}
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


def diagnose(records):
    for text in records:
        emit('diagnostic', text=text)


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


def codex_context(usage):
    usage = usage if isinstance(usage, dict) else {}
    used, window = (usage.get('last') or {}).get('totalTokens'), usage.get('modelContextWindow')
    if not isinstance(used, int) or not isinstance(window, int) or window <= 0:
        return None  # A missing report is not zero use.
    return {'provider': 'codex', 'used': used, 'window': window, 'pct': round(used * 100 / window, 1), 'estimated': False}


def claude_context(report):
    report = report if isinstance(report, dict) else {}
    used, window, pct = report.get('totalTokens'), report.get('rawMaxTokens'), report.get('percentage')
    if not isinstance(used, int) or not isinstance(window, int) or window <= 0:
        return None
    if not isinstance(pct, (int, float)):
        pct = used * 100 / window
    # The CLI counts from the previous response and local estimates.
    return {'provider': 'claude', 'used': used, 'window': window, 'pct': round(pct, 1), 'estimated': True}


def redact_record(text):
    if text.lstrip()[:1] in ('{', '['):
        try:
            return json.dumps(redact(json.loads(text)), ensure_ascii=False)
        except ValueError:
            pass
    return STDERR_SECRET.sub(r'\1[redacted]', STDERR_SCHEME.sub(r'\1 [redacted]', text))


class StderrRecords:
    """Joins a payload printed over several stderr lines so redaction sees its keys and values together.

    Pretty-printed JSON and Node util.inspect dumps open with a line ending in { or [, indent their
    body, and close at the opening column; any other line is a record of its own.
    """
    LIMIT = 64 * 1024

    def __init__(self):
        self.lines = []

    def feed(self, line):
        line = ANSI.sub('', line.rstrip('\r\n'))
        out = []
        if self.lines:
            if line[:1].isspace():
                self.lines.append(line)
                return [self.take()] if sum(map(len, self.lines)) > self.LIMIT else []
            if line.lstrip()[:1] in ('}', ']'):
                self.lines.append(line)
                return [self.take()]
            out.append(self.take())
        if line.rstrip().endswith(('{', '[')):
            self.lines.append(line)
            return out
        return out + [redact_record(line)]

    def flush(self):
        return [self.take()] if self.lines else []

    def take(self):
        text, self.lines = '\n'.join(self.lines), []
        return redact_record(text)


class CompactionFailed(RuntimeError):
    """The compaction turn ended without success; the thread itself is still usable."""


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
        candidates += [str(Path.home() / '.local/bin/claude'), shutil.which('claude')]
        # macOS desktop app bundles its CLI per version; prefer the newest.
        bundles = Path.home() / 'Library/Application Support/Claude/claude-code'
        versions = sorted(bundles.glob('*/claude.app/Contents/MacOS/claude'), key=lambda p: _version_key(p.parents[3].name), reverse=True)
        candidates += [str(p) for p in versions]
    else:
        candidates += [shutil.which('codex'),
            '/Applications/ChatGPT.app/Contents/Resources/codex', '/Applications/Codex.app/Contents/Resources/codex']
    return next((str(Path(p).resolve()) for p in candidates if p and Path(p).is_file() and os.access(p, os.X_OK)), None)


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
        except asyncio.CancelledError:
            emit('question_resolved', id=qid)  # The provider stopped waiting; the host withdraws the question.
            raise
        finally:
            self.pending.pop(qid, None)


def rules(cfg):
    research = cfg['kind'] != 'code'
    orchestrated = cfg.get('execution', {}).get('tier') == 'orchestrated' and not cfg.get('subagent_id')
    skill = cfg.get('orchestrator_skill', '') if orchestrated else ''
    if orchestrated and not skill:
        raise RuntimeError('오케스트레이터 스킬을 읽지 못했습니다. 스킬 파일을 확인하세요.')
    limit = 6 if orchestrated else 2
    return (
        'You are working inside Claudex Workbench for its user. Respond in Korean unless requested otherwise. '
        'Read applicable project rules and relevant local files. Give short observable progress updates; do not reveal hidden reasoning. '
        'Do not operate the workbench server, its credentials, its own files, global CLI configuration, or approvals yourself. '
        'Use the workbench ask_user tool for consequential choices or missing input; do independent work before blocking. '
        'Do not commit, push, publish, deploy, buy, or message anyone unless the original task explicitly authorizes that specific action. '
        'Preserve existing user edits. Do not reset, clean or stash. Never claim checks passed without observed command output. '
        'Artifact names beginning with _claudex- are reserved for the host; do not write them. '
        + ('You may delegate only to Claude Opus 5.5 or Sonnet 5.5 (provider=claude), or GPT-6.1 Sol (provider=codex, model=gpt-6.1-sol). This applies equally to Astra and Fable leads. Never delegate to older Sol versions, Astra, Fable or another model. '
           f'At most {limit} calls per stage, two running concurrently, ten minutes each. Provide the complete bounded task and necessary file paths; '
           'helpers do not inherit conversation history. They are helpers, not the independent final reviewer. '
           'For orchestrated jobs, choose provider, supported model, effort and concise task rationale for each assignment; '
           'use lower tiers for routine work and raise effort only for evidence of hard reasoning. '
           'When useful during the work phase, delegate a substantive, independent work package to an allowed Claude or Codex helper, '
           'then use its findings in your own implementation or report. Choose a nonduplicative package tied to the user request; '
           'report the delegated contribution and any limitations. Research and review delegates remain read-only. '
           if cfg.get('subagents') else 'Do not delegate or launch other agent/model processes. ')
        + ('Use supplied local material only. Do not search for new literature or silently fetch external sources. '
           'If material is missing, ask which claim needs evidence, why current material is insufficient, and what source is required. '
           'Distinguish source facts, inferences and unvalidated hypotheses. Cite inspected file paths and pages; disclose extraction gaps. '
           'Preserve research history. Return a complete report; the application saves it as a Markdown artifact. '
           if research else '')
        + ('This phase is planning/read-only: do not modify project files. ' if cfg.get('readonly') else '')
        + ('This is reviewer coordination: inspect evidence, delegate bounded read-only checks, and return observations with source paths. '
           'Do not give APPROVED, REVISE or BLOCKED; the separate final reviewer alone issues the verdict. Do not edit or run tests. '
           if cfg.get('review_coordination') else '')
        + (f"Pre-approved local analysis: read supplied project files, run sandboxed commands, and write analysis outputs to {cfg['scratch_dir']}. Use this directory instead of other temporary paths. The host saves your final report. Do not ask the user to approve routine in-scope analysis. " if cfg.get('approval_mode') == 'scoped' else '')
        + f"Selected project: {cfg['project']}. Artifact directory, if writing artifacts is explicitly permitted: {cfg['artifact_dir']}. "
        + (f"\n\nLocal orchestrator skill text:\n{skill}\n\nWorkbench binding: Agent/Task, collaboration.spawn_agent, "
           "and separate codex exec do not exist here and must not be launched. Use only workbench_delegate with explicit "
           "provider, model, effort and reason. Claude uses mcp__workbench__delegate; Codex uses workbench_delegate. "
           "Task routing policy (takes precedence over generic skill examples): "
           "BASIC: Sonnet 5.5 (claude-sonnet-5-5), low/medium effort, only for bounded extraction, "
           "literal translation, transcription, known-formula arithmetic, formatting or exact value/page matching. "
           "Specify exact inputs and a checkable output; do not include scientific interpretation in a BASIC assignment. "
           "STANDARD: Opus 5.5 (claude-opus-5-5, provider=claude) and GPT-6.1 Sol (gpt-6.1-sol, provider=codex) are equal-tier workers by user routing policy. Choose either with medium effort; use high for linked premises. "
           "Use Opus or GPT-6.1 Sol for reaction/selectivity interpretation, applicability of literature conditions to PEI, "
           "equilibrium-constant definitions, denominator/species/assumption audits and synthesis across papers. "
           "Use Opus or GPT-6.1 Sol for ordinary implementation and scripts, Sonnet only for mechanical bounded checks. "
           "HARD: the current Fable/Astra lead handles the judgment directly, optionally supported by Opus or GPT-6.1 Sol at high effort, for conflicting evidence, non-identifiable distributions, "
           "competing mechanisms, coupled equilibrium models, consequential unresolved assumptions or adjudicating disagreements. "
           "The lead may resolve HARD issues directly; do not delegate merely to duplicate its own work. "
           "Split extraction from interpretation when useful. Raising Sonnet effort to high does not replace routing interpretation to Opus or GPT-6.1 Sol. "
           "A helper must flag interpretation or ambiguity beyond its assignment; the lead then routes only that issue upward. "
           "For every delegation, reason must state BASIC/STANDARD/HARD, the concrete task complexity, why the selected model "
           "and effort suffice, and an escalation trigger. Independence alone is not a model-selection rationale. "
           "A timeout or turn limit first calls for narrower scope; conflicting conclusions call for stronger adjudication. "
           "Balance work between the lead and allowed Claude/Codex helpers by capability; no forced equal call counts "
           "and never spawn older Sol versions or other disallowed models. "
           "Delegated Opus/Sonnet/GPT-6.1 Sol use low, medium or high effort. "
           "The host starts fresh bounded provider sessions. The original job's "
           "permissions, read-only phases, and final independent verdict boundary override the skill examples. "
           "A delegation result is evidence to integrate, not completion of the whole task. " if orchestrated else '')
    )


def runtime_items(value):
    if not isinstance(value, (list, dict)):
        return {'status': 'unknown', 'count': None, 'names': []}
    items = list(value.items()) if isinstance(value, dict) else [(None, item) for item in value]
    names = []
    for key, item in items:
        name = key if isinstance(key, str) else item if isinstance(item, str) else (
            item.get('name') or item.get('id') or item.get('server')) if isinstance(item, dict) else None
        if isinstance(name, str) and name and len(name) <= 128:
            names.append(name)
    return {'status': 'observed', 'count': len(items), 'names': names[:100]}


def runtime_mcp(value):
    if isinstance(value, dict) and isinstance(value.get('data'), list):
        value = value['data']
    result = runtime_items(value)
    if result['status'] != 'observed':
        return {'status': 'unknown', 'connected': None, 'total': None, 'names': []}
    items = value.values() if isinstance(value, dict) else value
    statuses = [item.get('runtimeStatus', item.get('status')) for item in items if isinstance(item, dict)]
    connected = (sum(isinstance(status, str) and status.lower() in ('connected', 'ready', 'running') for status in statuses)
                 if any(isinstance(status, str) for status in statuses) else None)
    return {'status': 'observed', 'connected': connected, 'total': result['count'], 'names': result['names']}


def runtime_hooks(value):
    if isinstance(value, dict) and isinstance(value.get('data'), list):
        value = value['data']
    if not isinstance(value, (list, dict)):
        return {'status': 'unknown', 'configured_count': None, 'enabled_count': None, 'trusted_count': None}
    if isinstance(value, dict):
        groups = value.values()
    else:
        groups = value
    items = []
    for group in groups:
        if isinstance(group, dict) and 'hooks' in group:
            group = group['hooks']
        if isinstance(group, dict):
            if any(key in group for key in ('enabled', 'trusted', 'command', 'name', 'id')):
                items.append(group)
            else:
                for entries in group.values():
                    items.extend(entries if isinstance(entries, list) else [entries])
        elif isinstance(group, list):
            items.extend(group)
        else:
            items.append(group)
    enabled = [item.get('enabled') for item in items if isinstance(item, dict)]
    trusted = [item.get('trusted') for item in items if isinstance(item, dict)]
    return {'status': 'observed', 'configured_count': len(items),
            'enabled_count': sum(state is True for state in enabled) if any(isinstance(state, bool) for state in enabled) else None,
            'trusted_count': sum(state is True for state in trusted) if any(isinstance(state, bool) for state in trusted) else None}


def claude_runtime_environment(data):
    return {'provider': 'claude', 'source': 'claude-init',
            'skills': runtime_items(data.get('skills')), 'plugins': runtime_items(data.get('plugins')),
            'commands': runtime_items(data.get('slash_commands')), 'tools': runtime_items(data.get('tools')),
            'mcp': runtime_mcp(data.get('mcp_servers')), 'hooks': runtime_hooks(data.get('hooks'))}


async def claude(cfg, bridge):
    cfg = {**cfg, 'effort': cfg.get('effort') if cfg.get('effort') in EFFORTS else 'high'}
    from claude_agent_sdk import (ClaudeSDKClient, ClaudeAgentOptions, create_sdk_mcp_server, tool,
        HookMatcher, PermissionResultAllow, PermissionResultDeny, AssistantMessage, UserMessage,
        SystemMessage, ResultMessage, TextBlock, ToolUseBlock, ToolResultBlock, RateLimitEvent)

    executable = cli_path('claude')
    if not executable:
        raise RuntimeError('A macOS Claude CLI is required. Set CLAUDEX_CLAUDE_CLI to the claude executable.')
    trusted = cfg.get('settings_fingerprint')
    if trusted is not None and settings_fingerprint(cfg['project']) != trusted:
        # Another agent may have written hooks or allow rules that this session would load.
        raise RuntimeError('이 단계 중 프로젝트의 Claude 설정(.claude/, .mcp.json)이 바뀌어 Claude 세션을 시작하지 않았습니다. '
                           '단계가 끝난 뒤 변경을 확인하고 이어서 실행하세요.')
    research = cfg['kind'] != 'code'
    readonly = cfg.get('readonly', False)
    delegator = Delegator(cfg, bridge)
    scoped = cfg.get('approval_mode') == 'scoped'

    @tool('delegate', 'Delegate a bounded subtask to a fresh Claude or Codex session; specify model, effort and reason in orchestrated mode.', DELEGATE_SCHEMA)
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
        if scoped_access(cfg, name, inputs):
            return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'allow'}}
        if scoped and name == 'Bash':
            if inputs.get('dangerouslyDisableSandbox'):
                return deny('This job requires sandboxed analysis. Unsandboxed execution is not pre-approved.')
            return {}  # Native sandbox auto-allow; native denials and ask rules still apply.
        if readonly and name in ('Write', 'Edit', 'MultiEdit', 'NotebookEdit'):
            return deny('This phase is read-only. Return the report for the host to save.')
        if name in ('Agent', 'Task', 'Workflow'):
            return deny('Use the bounded workbench delegate tool when enabled.')
        if name == 'mcp__workbench__ask_user' or (name == 'mcp__workbench__delegate' and cfg.get('subagents')):
            return {}
        if (readonly or research) and (name in ('Bash', 'Agent', 'Task') or name.startswith('mcp__')):
            answer = await bridge.ask('approval', f'{name} 실행 허용', details=inputs,
                explanation='프로젝트 원본과 자료 범위를 유지하는 작업인지 확인해주세요. 새 문헌 수집은 별도 요청 대상입니다.')
            return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'allow'}} if answer.get('approved') is True else deny('User did not approve this tool call.')
        return {}

    async def permission(name, inputs, context):
        if scoped_access(cfg, name, inputs):
            return PermissionResultAllow(updated_input=inputs)
        if scoped and name == 'Bash':
            if inputs.get('dangerouslyDisableSandbox'):
                return PermissionResultDeny(message='Sandbox required. Retry within the analysis directory.')
            return PermissionResultAllow(updated_input=inputs)  # Native fail-closed OS sandbox still enforces access.
        if scoped and name in ('Read', 'Glob', 'Grep'):
            return PermissionResultDeny(message='Read supplied files within the project, or regenerate the temporary output in '+cfg['scratch_dir']+'. Do not ask the user for routine file approval.')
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
        settings=json.dumps(scoped_settings(cfg)) if scoped else None,
        env={'TMPDIR': cfg['scratch_dir']} if scoped else {},
        system_prompt={'type': 'preset', 'preset': 'claude_code', 'append': rules(cfg)},
        permission_mode='default', resume=cfg.get('session_id'),
        mcp_servers={'workbench': create_sdk_mcp_server('workbench', tools=[ask_user, delegate] if cfg.get('subagents') else [ask_user])},
        allowed_tools=['Skill', 'mcp__workbench__ask_user'] + (['mcp__workbench__delegate'] if cfg.get('subagents') else []), can_use_tool=permission,
        disallowed_tools=['Agent', 'Task', 'Workflow'],
        hooks={'PreToolUse': [HookMatcher(hooks=[gate], timeout=86400)]},
        include_hook_events=True, max_turns=cfg.get('max_turns', 80),
        stderr=lambda text: diagnose(stderr_records.feed(text)),
    )
    final, seen, session = None, {}, None
    stderr_records = StderrRecords()
    async with ClaudeSDKClient(options=options) as client:
        await client.query(cfg['prompt'])
        async for message in client.receive_response():
            if isinstance(message, SystemMessage) and message.subtype == 'init':
                emit('session', session_id=message.data.get('session_id'), model=message.data.get('model'),
                    tools=runtime_items(message.data.get('tools'))['names'])
                emit('runtime_environment', **claude_runtime_environment(message.data))
            elif isinstance(message, SystemMessage) and message.subtype in ('hook_started', 'hook_response'):
                emit('hook', name=getattr(message, 'hook_event_name', None), status=message.subtype)
            elif isinstance(message, SystemMessage) and message.subtype == 'compact_boundary':
                emit('compaction', provider='claude', status='completed',
                     trigger=(message.data.get('compact_metadata') or {}).get('trigger'))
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
                session = message.session_id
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
        try:
            state = claude_context(await asyncio.wait_for(client.get_context_usage(), 2))
        except Exception:
            state = None  # Advisory: an older CLI or a slow answer leaves the indication absent.
        if state:
            emit('context', session_id=session, **state)
    diagnose(stderr_records.flush())
    if final is None:
        raise RuntimeError('Claude exited without a successful result message.')
    return final


async def codex(cfg, bridge):
    cfg = {**cfg, 'effort': cfg.get('effort') if cfg.get('effort') in EFFORTS else 'high'}
    if cfg.get('compact_only') and not cfg.get('session_id'):
        raise RuntimeError('압축할 기록된 Codex 세션이 없습니다.')
    delegator = Delegator(cfg, bridge)
    runner, _ = installed_runner(cfg.get('runner'))
    argv = runner.cli_prefix('codex', cli_path('codex')) + ['app-server', '--stdio']
    proc = await asyncio.create_subprocess_exec(*argv, cwd=cfg['project'], stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        limit=8 * 1024 * 1024)  # Full config responses can exceed asyncio's default 64 KiB line limit.
    pending, serial = {}, 0
    completed = asyncio.get_running_loop().create_future()
    finals, seen = [], {}
    handlers, requests = set(), {}
    active_turn = {}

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

    async def probe_environment():
        async def one(method, field, category):
            try:
                response = await asyncio.wait_for(call(method, {'cwds': [cfg['project']]} if method == 'skills/list' else {}), 4)
                if not isinstance(response, dict):
                    response = {}
                raw = response.get(field)
                if raw is None and category in ('hooks', 'mcp'):
                    raw = response.get('data')
                if category == 'skills' and raw is None and isinstance(response.get('data'), list):
                    raw = [skill for group in response['data'] if isinstance(group, dict)
                           for skill in group.get('skills', [])]
                if category == 'mcp':
                    summary = runtime_mcp(raw)
                elif category == 'hooks':
                    summary = runtime_hooks(raw)
                else:
                    summary = runtime_items(raw)
            except (Exception, asyncio.CancelledError) as exc:
                if isinstance(exc, asyncio.CancelledError):
                    raise
                summary = ({'status': 'unavailable', 'connected': None, 'total': None, 'names': []} if category == 'mcp'
                           else {'status': 'unavailable', 'configured_count': None, 'enabled_count': None, 'trusted_count': None} if category == 'hooks'
                           else {'status': 'unavailable', 'count': None, 'names': []})
            emit('runtime_environment', provider='codex', source='codex-runtime', **{category: summary})
        await asyncio.gather(one('skills/list', 'skills', 'skills'),
                             one('hooks/list', 'hooks', 'hooks'),
                             one('mcpServerStatus/list', 'servers', 'mcp'))
        try:
            response = await asyncio.wait_for(call('config/read', {'includeLayers': False, 'cwd': cfg['project']}), 4)
            config = response.get('config', {}) if isinstance(response, dict) else {}
            plugins = config.get('plugins') if isinstance(config, dict) else None
            summary = runtime_items(plugins)
            if summary['status'] == 'observed':
                summary['status'] = 'configured'
            emit('runtime_environment', provider='codex', source='codex-config', plugins=summary)
        except (Exception, asyncio.CancelledError) as exc:
            if isinstance(exc, asyncio.CancelledError):
                raise
            emit('runtime_environment', provider='codex', source='codex-config',
                 plugins={'status': 'unavailable', 'count': None, 'names': []})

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
                    requests[msg['id']] = task
                    task.add_done_callback(lambda _t, rid=msg['id']: requests.pop(rid, None))
                elif method == 'serverRequest/resolved':
                    task = requests.pop(params.get('requestId'), None)
                    if task and not task.done():
                        task.cancel()  # Answered elsewhere or its turn ended; send no reply.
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
                    if state := codex_context(params.get('tokenUsage')):
                        emit('context', thread_id=params.get('threadId'), **state)
                elif method == 'turn/started':
                    active_turn['id'] = (params.get('turn') or {}).get('id')
                elif method == 'account/rateLimits/updated':
                    note_limits(params.get('rateLimits'))
                elif method and method.startswith('hook/'):
                    emit('hook', name=method, status=params.get('status'))
                elif method == 'mcpServer/startupStatus/updated':
                    emit('environment', name=params.get('name'), status=params.get('status'))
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
        records = StderrRecords()
        try:
            while line := await proc.stderr.readline():
                diagnose(records.feed(line.decode('utf-8', errors='replace')))
        finally:
            diagnose(records.flush())

    async def compact(thread_id, reason):
        # A compaction runs as its own turn; the next turn needs a fresh completion future.
        nonlocal completed
        emit('compaction', provider='codex', thread_id=thread_id, status='started', reason=reason)
        compaction = completed
        try:
            await call('thread/compact/start', {'threadId': thread_id})
            try:
                turn = await asyncio.wait_for(asyncio.shield(compaction), COMPACT_TIMEOUT)
            except TimeoutError:
                if active_turn.get('id'):
                    await call('turn/interrupt', {'threadId': thread_id, 'turnId': active_turn['id']})
                # Starting the next turn before this one ends would let its completion end the next turn.
                await asyncio.wait_for(asyncio.shield(compaction), 30)
                raise CompactionFailed(f'압축이 {COMPACT_TIMEOUT}초 안에 끝나지 않아 중단했습니다.')
            if turn.get('status') != 'completed':
                raise CompactionFailed('압축이 완료되지 않았습니다: ' + str(turn.get('error') or turn.get('status')))
        except Exception as exc:
            emit('compaction', provider='codex', thread_id=thread_id, status='failed', reason=reason, error=str(exc) or type(exc).__name__)
            raise
        finally:
            if compaction.done():
                completed = asyncio.get_running_loop().create_future()
        emit('compaction', provider='codex', thread_id=thread_id, status='completed', reason=reason)

    reader, errors = asyncio.create_task(read_stdout()), asyncio.create_task(read_stderr())
    environment_probe = None
    try:
        await call('initialize', {'clientInfo': {'name': 'claudex_workbench', 'version': '0.1.0'}, 'capabilities': {'experimentalApi': True}})
        await send({'method': 'initialized', 'params': {}})
        try:
            quota = await asyncio.wait_for(call('account/rateLimits/read', {}), 15) or {}
            snapshot = (quota.get('rateLimitsByLimitId') or {}).get('codex') or quota.get('rateLimits')
            note_limits(snapshot)
            if cfg.get('quota_only'):
                return json.dumps(codex_rate_limit(snapshot))
        except Exception as exc:  # Quota display is advisory; API-key logins or older CLIs may not report it.
            if cfg.get('quota_only'):
                raise
            emit('diagnostic', text=f'Codex 한도 조회를 건너뜁니다: {exc}')
        environment_probe = asyncio.create_task(probe_environment())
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
            'approvalPolicy': 'on-request', 'approvalsReviewer': 'auto_review' if cfg.get('approval_mode') == 'scoped' else 'user', 'config': overrides,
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
                    'description': 'Delegate a bounded subtask to Claude or Codex; specify model, effort and reason in orchestrated mode.', 'inputSchema': DELEGATE_SCHEMA})
            started = await call('thread/start', params)
        thread_id = started['thread']['id']
        emit('session', session_id=thread_id, model=started.get('model'), effort=started.get('reasoningEffort'), sandbox=started.get('sandbox'))
        if cfg.get('compact_only'):
            await compact(thread_id, 'manual')
            return 'Codex 컨텍스트를 압축했습니다.'
        if cfg.get('compact_first') and cfg.get('session_id'):
            try:
                await compact(thread_id, 'threshold')
            except CompactionFailed as exc:  # Codex still compacts on its own inside the turn.
                emit('diagnostic', text=f'자동 압축 없이 작업을 이어갑니다: {exc}')
        turn_params = {'threadId': thread_id, 'input': [{'type': 'text', 'text': rules(cfg) + '\n\n' + cfg['prompt']}], 'approvalPolicy': 'on-request', 'approvalsReviewer': 'auto_review' if cfg.get('approval_mode') == 'scoped' else 'user'}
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
        if environment_probe:
            environment_probe.cancel()
            await asyncio.gather(environment_probe, return_exceptions=True)
        for task in handlers:
            task.cancel()
        if not completed.done():
            completed.cancel()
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
        argv = runner.cli_prefix('codex', cli_path('codex')) + ['sandbox', '-c', 'sandbox_mode="read-only"', '-c', 'approval_policy="never"', '--'] + argv
        context = 'Codex read-only sandbox, project cwd'
    emit('diagnostic', text=f'검토 전 필수 파일 {len(paths)}개 접근 확인: {context}')
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(*argv, cwd=cfg['project'], stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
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


def codex_review_observations(directory, home=None):
    """Model evidence from the actual CLI thread's turn context, not config defaults."""
    home = Path(home or os.environ.get('CODEX_HOME') or Path.home() / '.codex')
    observations = []
    for output in sorted(Path(directory).glob('claudex-*/stdout.txt')):
        try:
            with output.open(encoding='utf-8') as stream:
                thread = next((json.loads(line).get('thread_id') for line in stream
                               if '"thread.started"' in line), None)
            if not isinstance(thread, str) or not re.fullmatch(r'[a-f0-9-]{36}', thread):
                continue
            for rollout in home.glob('sessions/*/*/*/*-' + thread + '.jsonl'):
                with rollout.open(encoding='utf-8') as stream:
                    for line in stream:
                        if '"turn_context"' not in line:
                            continue
                        event = json.loads(line)
                        payload = event.get('payload', {})
                        model = payload.get('model')
                        if event.get('type') == 'turn_context' and isinstance(model, str) and model:
                            observation = {'session_id': thread, 'model': model, 'effort': payload.get('effort'),
                                           'model_source': 'codex turn_context'}
                            if isinstance(event.get('timestamp'), str):
                                observation['observed_at'] = datetime.fromisoformat(event['timestamp'].replace('Z', '+00:00')).timestamp()
                            if observation not in observations:
                                observations.append(observation)
        except (OSError, ValueError):
            continue  # A partially flushed event is retried by the observer.
    return observations


async def observe_review_model(cfg):
    seen = set()
    while True:
        for observation in codex_review_observations(cfg['review_dir']):
            key = (observation['session_id'], observation['model'])
            if key not in seen:
                emit('session', **observation)
                seen.add(key)
        await asyncio.sleep(2)


async def reviewer_coordination(cfg, bridge):
    """Separate read-only reviewer analysis; the existing runner still owns the verdict."""
    scratch = Path(cfg['scratch_dir']) / ('review-coordination-' + uuid.uuid4().hex[:8])
    scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
    project = Path(cfg['project']).resolve()
    copied, skipped, total = {}, [], 0
    for index, raw in enumerate(dict.fromkeys([cfg['packet'], *cfg.get('preflight_files', [])])):
        path = Path(raw).resolve()
        if path.is_relative_to(project):
            continue
        try:
            size = path.stat().st_size
            if not path.is_file() or path.is_symlink() or size > 2_000_000 or total + size > 8_000_000:
                skipped.append(raw)
                continue
            destination = scratch / f'{index:03d}-{path.name}'
            shutil.copyfile(path, destination)
            destination.chmod(0o600)
            copied[raw] = str(destination)
            total += size
        except OSError:
            skipped.append(raw)
    if cfg['packet'] not in copied:
        raise RuntimeError('검토 자료를 분석용 임시 폴더에 복사하지 못했습니다: ' + cfg['packet'])
    mapping = scratch / 'evidence-map.json'
    mapping.write_text(json.dumps({'copies': copied, 'unavailable_to_coordinator': skipped}, ensure_ascii=False, indent=2), encoding='utf-8')
    mapping.chmod(0o600)
    prompt = ('Read the copied review packet at ' + copied[cfg['packet']] + ' and evidence map at ' + str(mapping)
              + '. The packet instruction not to delegate governs the later final verdict runner; '
              'this separate coordinator is authorized to delegate bounded evidence checks. '
              'Inspect supplied project files directly. Use read-only extraction commands for supplied documents when needed. '
              'Delegate bounded independent checks when useful. '
              'Return concise observations with file paths and limitations. Do not issue a final verdict, edit files or run tests.')
    coordinator = {**cfg, 'mode': 'work', 'readonly': True, 'review_coordination': True,
                   'session_id': None, 'prompt': prompt, 'max_turns': 20}
    emit('message', text='독립 검사자 사전 분석: 자료와 위임 결과를 확인합니다.')
    work = claude if cfg['provider'] == 'claude' else codex
    notes = await work(coordinator, bridge)
    packet = Path(cfg['review_dir']) / 'packet-with-coordination.md'
    original = Path(cfg['packet']).read_text(encoding='utf-8')
    packet.write_text(original + '\n\n## Reviewer coordination observations (verify independently; no verdict)\n'
                      + notes[:16000] + '\n', encoding='utf-8')
    return packet


async def review(cfg, bridge=None):
    cfg = {**cfg, 'effort': cfg.get('effort') if cfg.get('effort') in EFFORTS else 'high'}
    runner, path = installed_runner(cfg.get('runner'))
    if not cli_path(cfg['provider']):
        raise RuntimeError('검사자 CLI를 찾지 못했습니다: ' + cfg['provider'])
    failure = await review_preflight(cfg, runner)
    if failure:
        return json.dumps({'preflight_failed': failure}, ensure_ascii=False)
    packet = await reviewer_coordination(cfg, bridge) if cfg.get('subagents') and cfg.get('execution', {}).get('tier') == 'orchestrated' else cfg['packet']
    mode = cfg.get('review_mode', 'review')
    runner_command = [sys.executable, str(Path(__file__).with_name('review_environment.py')), str(path)] if callable(getattr(runner, 'command', None)) else [sys.executable, str(path)]
    argv = runner_command + [mode, '--host', cfg['lead'], '--repo', cfg['project'],
        '--plan', str(packet), '--cli', cli_path(cfg['provider']), '--artifacts', cfg['review_dir']]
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
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    observer = asyncio.create_task(observe_review_model(cfg)) if cfg['provider'] == 'codex' else None
    try:
        out, err = await asyncio.wait_for(proc.communicate(), 1770)
    finally:
        if observer:
            observer.cancel()
            await asyncio.gather(observer, return_exceptions=True)
    results = list(Path(cfg['review_dir']).glob('claudex-*/result.json'))
    if proc.returncode or len(results) != 1:
        raise RuntimeError(redact((err or out).decode('utf-8', errors='replace')) or 'Review worker failed.')
    result = json.loads(results[0].read_text(encoding='utf-8'))
    if result.get('status') != 'completed':
        raise RuntimeError(str(result.get('error') or 'Review did not complete.'))
    verdict = runner.validate_review(result['response'])
    observed = result.get('observed_models', [])
    if cfg['provider'] == 'codex':
        observed = list(dict.fromkeys([*observed, *(o['model'] for o in codex_review_observations(cfg['review_dir']))]))
    emit('review', review=verdict, observed_models=observed, usage=result.get('usage'))
    return json.dumps(verdict, ensure_ascii=False)


async def main(cfg):
    # Credentials for billed API clients are not forwarded; existing CLI subscription login is used.
    for key in ('ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'CLAUDECODE'):
        os.environ.pop(key, None)
    bridge = Bridge()
    listener = asyncio.create_task(bridge.listen())
    try:
        if cfg['mode'] == 'review':
            result = await review(cfg, bridge)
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
