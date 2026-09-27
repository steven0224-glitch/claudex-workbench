"""Personal Windows workbench. Run start.ps1; all job data stays under .local/."""
import argparse
import base64
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, unquote, urlparse
import uuid
import webbrowser

from processes import Job, NO_WINDOW, WORKER_SPAWN
import workflows
import science_mcp
from workflows import canonical, overlaps
from providers import cli_path, installed_runner, redact, execution_settings

ROOT = Path(__file__).resolve().parent
DATA = ROOT / '.local'
TERMINAL = {'completed', 'blocked', 'failed', 'interrupted'}
RISKY = re.compile(r'(^|/)(?:\.github/workflows|migrations?|deploy|schema)(/|\.)|(?:^|/)(?:Dockerfile|.*config\.(?:json|toml|ya?ml))$', re.I)


class Stopped(Exception):
    pass


class ReviewBlocked(Exception):
    pass


def git(root, *args, required=True):
    result = subprocess.run(['git', '-C', str(root), *args], capture_output=True, timeout=30, creationflags=NO_WINDOW)
    if result.returncode and required:
        raise RuntimeError(result.stderr.decode('utf-8', errors='replace').strip())
    return result.stdout if result.returncode == 0 else None


def project_domain(path, app_root=ROOT):
    target = Path(path)
    if not target.is_absolute() or not target.is_dir():
        raise ValueError('존재하는 프로젝트 폴더의 절대 경로를 입력하세요.')
    if overlaps(target, app_root):
        raise ValueError('실행 중인 앱 또는 앱을 포함하는 폴더는 작업 대상으로 선택할 수 없습니다.')
    top = git(target, 'rev-parse', '--show-toplevel', required=False)
    domain = canonical(top.decode('utf-8').strip()) if top else canonical(target)
    if overlaps(domain, app_root):
        raise ValueError('이 프로젝트의 Git 저장소에 실행 중인 앱이 포함되어 있습니다.')
    return canonical(target), domain


def route(kind, request, provider='auto', requested='auto'):
    if kind == 'auto':
        kind = 'research' if re.search(r'논문|연구|화학|문헌|보고서|research|paper|mechanism', request, re.I) else 'code'
    lead = provider if provider != 'auto' else ('codex' if kind == 'code' else 'claude')
    if kind != 'code':
        level = 'final'
    elif re.search(r'설계|아키텍처|배포|인증|마이그레이션|새.*앱|architecture|deploy|migration|database|schema', request, re.I):
        level = 'full'
    elif re.search(r'오타|문구|typo|색상', request, re.I):
        level = 'none'
    else:
        level = 'final'
    order = {'auto': -1, 'none': 0, 'final': 1, 'full': 2}
    if order[requested] > order[level]:
        level = requested
    return kind, lead, level


def observed_level(paths, current):
    if any(RISKY.search(path.replace('\\', '/')) for path in paths):
        return 'full'
    return 'final' if len(paths) > 1 and current == 'none' else current


def snapshot(root, destination):
    """Bounded local content baseline; never call an interval delta proof of authorship."""
    root, destination = Path(root), Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    names = git(root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard', required=False)
    if names is None:
        paths = []
        for directory, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = [d for d in dirs if d not in ('.git', '.venv', 'node_modules', '__pycache__') and not Path(directory, d).is_symlink()]
            paths.extend(str(Path(directory, f).relative_to(root)) for f in files)
            if len(paths) > 5000:
                raise ValueError('기준 파일이 5,000개를 넘습니다. 더 작은 프로젝트 폴더를 선택하세요.')
    else:
        paths = sorted(set(p.decode('utf-8', errors='strict') for p in names.split(b'\0') if p))
    if len(paths) > 5000:
        raise ValueError('기준 파일이 5,000개를 넘습니다. 더 작은 작업 범위가 필요합니다.')
    files, copied, limitations = {}, 0, ['Git-ignored files and excluded dependency directories are outside snapshot coverage.']
    for name in paths:
        path = root / name
        if path.is_symlink() or not path.exists() or not path.is_file():
            limitations.append(name + ': symlink, missing or non-regular path excluded')
            continue
        if not path.resolve().is_relative_to(root.resolve()):
            limitations.append(name + ': outside-root link excluded')
            continue
        size = path.stat().st_size
        if size > 128 * 1024 * 1024:
            limitations.append(name + ': exceeds 128 MiB hash limit')
            continue
        with path.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        item = {'sha256': digest, 'size': size}
        if size <= 1024 * 1024 and copied + size <= 20 * 1024 * 1024:
            body = path.read_bytes()
            try:
                body.decode('utf-8')
                (destination / digest).write_bytes(body)
                item['copy'] = str(destination / digest)
                copied += size
            except UnicodeDecodeError:
                pass
        files[name] = item
    return {'files': files, 'limitations': limitations}


def delta(before, after):
    a, b = before['files'], after['files']
    return [name for name in sorted(a.keys() | b.keys()) if a.get(name, {}).get('sha256') != b.get(name, {}).get('sha256')]


def review_fingerprint(source, report):
    value = {'files': {name: item['sha256'] for name, item in source['files'].items()},
        'limitations': sorted(source['limitations']), 'report': report}
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def record_findings(job, verdict):
    # Only verdicts against unchanged evidence participate in repeat detection.
    signature = json.dumps(verdict.get('findings', []), ensure_ascii=False, sort_keys=True)
    job['review_stalled'] = verdict['verdict'] == 'REVISE' and bool(verdict.get('findings')) and signature == job.get('last_findings')
    job['last_findings'] = signature if verdict['verdict'] == 'REVISE' else None


def pending_plan_key(job, source):
    required = {}
    for name in job.get('required_files', []):
        try:
            info = Path(name).stat()
            required[name] = [info.st_size, info.st_mtime_ns]
        except OSError as exc:
            required[name] = {'error': exc.errno}
    # External references use metadata; snapshot-covered files use content hashes.
    return {'fingerprint': review_fingerprint(source, job['plan']), 'required': required}


def excerpt(text, max_bytes):
    encoded = text.encode('utf-8')
    if len(encoded) <= max_bytes:
        return text
    return encoded[:max_bytes].decode('utf-8', errors='ignore') + '\n[Excerpt truncated; read the referenced full evidence file.]'


def download_path(directory, name):
    declared = Path(directory).absolute()
    for ancestor in (declared, *declared.parents):
        info = ancestor.lstat()
        # macOS aliases such as /var -> /private/var are root-owned links directly under /; other users cannot plant them.
        system_alias = os.name != 'nt' and ancestor.parent == Path('/') and info.st_uid == 0
        if (stat.S_ISLNK(info.st_mode) and not system_alias) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('연결된 결과 폴더는 사용할 수 없습니다.')
    root = declared.resolve()
    path = root / name
    if not name or Path(name).is_absolute() or '..' in Path(name).parts:
        raise ValueError('잘못된 결과 파일 경로입니다.')
    for part in [path, *list(path.parents)[:len(Path(name).parts) - 1]]:
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('연결된 파일은 내려받을 수 없습니다.')
    if not path.resolve().is_relative_to(root) or not path.is_file() or path.stat().st_nlink > 1:
        raise ValueError('허용되지 않은 결과 파일입니다.')
    return path


class Store:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.secrets = set()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,data TEXT NOT NULL);'
            'CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,job TEXT,at REAL,data TEXT NOT NULL);'
            'CREATE TABLE IF NOT EXISTS questions(id TEXT PRIMARY KEY,job TEXT,data TEXT NOT NULL,status TEXT NOT NULL,answer TEXT);')
        self.db.execute("UPDATE questions SET status='expired' WHERE status='pending'")
        self.db.commit()

    def jobs(self):
        with self.lock:
            return {row[0]: json.loads(row[1]) for row in self.db.execute('SELECT id,data FROM jobs')}

    def save(self, job):
        with self.lock:
            self.db.execute('INSERT OR REPLACE INTO jobs VALUES(?,?)', (job['id'], json.dumps(job, ensure_ascii=False)))
            self.db.commit()

    def event(self, job, value):
        with self.lock:
            self.db.execute('INSERT INTO events(job,at,data) VALUES(?,?,?)', (job, time.time(), self.safe_json(value)))
            self.db.commit()

    def events(self, after=0, job=None, limit=500, kinds=None):
        with self.lock:
            if job:
                kind_sql = ' AND json_extract(data,\'$.kind\') IN (' + ','.join('?' for _ in kinds) + ')' if kinds else ''
                rows = list(self.db.execute('SELECT id,job,at,data FROM events WHERE job=? AND id>?' + kind_sql + ' ORDER BY id DESC LIMIT ?', (job, after, *(kinds or ()), limit)))[::-1]
            else:
                rows = self.db.execute('SELECT id,job,at,data FROM events WHERE id>? ORDER BY id LIMIT ?', (after, limit))
            return [{**json.loads(r[3]), 'id': r[0], 'job': r[1], 'at': r[2]} for r in rows]

    def question(self, job, value):
        with self.lock:
            self.db.execute('INSERT INTO questions VALUES(?,?,?,\'pending\',NULL)', (value['id'], job, self.safe_json(value)))
            self.db.commit()

    def safe_json(self, value):
        body = json.dumps(redact(value), ensure_ascii=False)
        for secret in tuple(self.secrets):
            body = body.replace(secret, '[redacted]')
        return body

    def questions(self, job=None):
        with self.lock:
            rows = self.db.execute("SELECT id,job,data,status FROM questions WHERE status='pending'" + (' AND job=?' if job else ''), (job,) if job else ())
            return [{'id': r[0], 'job': r[1], **json.loads(r[2]), 'status': r[3]} for r in rows]

    def answer(self, job, qid, answer):
        with self.lock:
            cursor = self.db.execute("UPDATE questions SET status='answered',answer=? WHERE id=? AND job=? AND status='pending'", (json.dumps(answer, ensure_ascii=False), qid, job))
            self.db.commit()
            if cursor.rowcount != 1:
                raise ValueError('이미 처리했거나 만료된 질문입니다.')

    def get_answer(self, qid):
        with self.lock:
            row = self.db.execute('SELECT status,answer FROM questions WHERE id=?', (qid,)).fetchone()
            return json.loads(row[1]) if row and row[0] == 'answered' else None

    def expire(self, job):
        with self.lock:
            self.db.execute("UPDATE questions SET status='expired' WHERE job=? AND status='pending'", (job,))
            self.db.commit()


class Manager:
    def __init__(self, data, port=8769, limit=2, opener=webbrowser.open):
        self.data, self.port, self.limit = Path(data), port, limit
        self.data.mkdir(parents=True, exist_ok=True)
        self.store = Store(self.data / 'jobs.sqlite3')
        self.jobs = self.store.jobs()
        self.cv = threading.Condition(threading.RLock())
        self.domains, self.compute, self.workers = {}, set(), {}
        self.cancelled = set()
        self.closing = False
        self.token = secrets.token_urlsafe(32)
        self.store.secrets.add(self.token)
        self.nonce = None
        self.opener, self.last_open = opener, 0.0
        self.quota_file = self.data / 'quota.json'
        try:
            self.quota = json.loads(self.quota_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.quota = {}
        if not isinstance(self.quota, dict):
            self.quota = {}
        for job in self.jobs.values():
            if job['status'] not in TERMINAL:
                job.update(status='interrupted', error='앱이 종료되어 작업이 중단되었습니다. 상태 확인 후 이어서 실행하세요.')
                self.store.save(job)

    @property
    def origin(self):
        return f'http://127.0.0.1:{self.port}'

    def reopen(self):
        with self.cv:
            if time.monotonic() - self.last_open < 2:
                raise ValueError('잠시 후 다시 열어주세요.')
            self.last_open = time.monotonic()
            self.nonce = secrets.token_urlsafe(32)
            self.store.secrets.add(self.nonce)
            url = self.origin + '/#pair=' + self.nonce
        self.opener(url)

    def pair(self, nonce):
        with self.cv:
            if not isinstance(nonce, str) or not self.nonce or not hmac.compare_digest(nonce, self.nonce):
                raise ValueError('연결 코드가 만료되었거나 이미 사용됐습니다. 앱 다시 열기를 눌러주세요.')
            self.nonce = None
            self.store.event(None, {'kind': 'paired', 'text': '새 브라우저 화면이 연결되었습니다.'})
            return self.token

    def update(self, job, **fields):
        with self.cv:
            if fields.get('status') == 'completed':
                self.interrupted(job['id'])
            job.update(**fields, updated=time.time())
            self.store.save(job)
            self.store.event(job['id'], {'kind': 'status', 'status': job['status'], 'phase': job.get('phase'), 'error': job.get('error')})
            self.cv.notify_all()

    def note_quota(self, event):
        source, windows = event.get('source'), event.get('windows')
        if source not in workflows.PROVIDER_NAMES or not isinstance(windows, list):
            return
        with self.cv:
            known = self.quota.setdefault(source, {})
            for w in windows:
                if isinstance(w, dict) and isinstance(w.get('window'), str):
                    known[w['window']] = {k: w.get(k) for k in ('window', 'used_pct', 'resets_at', 'status')} | {'seen_at': time.time()}
            temp = self.quota_file.with_suffix('.tmp')
            temp.write_text(json.dumps(self.quota), encoding='utf-8')
            os.replace(temp, self.quota_file)

    def quota_snapshot(self):
        with self.cv:
            return {provider: dict(windows) for provider, windows in self.quota.items() if isinstance(windows, dict)}

    def public_jobs(self):
        with self.cv:
            return [dict(job) for job in sorted(self.jobs.values(), key=lambda j: j['created'], reverse=True)]

    def create(self, values, lineage=None):
        request = values.get('request')
        if not isinstance(request, str) or not request.strip() or len(request) > 16000:
            raise ValueError('요청을 1~16,000자로 입력하세요.')
        kind, lead, review = values.get('kind', 'auto'), values.get('lead', 'auto'), values.get('review', 'auto')
        if kind not in ('auto', 'code', 'research', 'document') or lead not in ('auto', 'claude', 'codex') or review not in ('auto', 'none', 'final', 'full'):
            raise ValueError('잘못된 작업 설정입니다.')
        if not isinstance(values.get('project'), str) or type(values.get('allow_edit', False)) is not bool:
            raise ValueError('프로젝트 경로와 원본 편집 설정을 확인하세요.')
        project, domain = project_domain(values['project'])
        required = values.get('required_files', [])
        required_limit = 102 if lineage and lineage.get('followup_kind') == 'science' else 100
        if (not isinstance(required, list) or len(required) > required_limit or
                any(not isinstance(p, str) or not p or len(p) > 4096 or '\x00' in p or not Path(p).is_absolute() for p in required)):
            raise ValueError('검토 필수 파일은 절대 경로로 최대 100개까지 입력하세요.')
        kind, lead, review = route(kind, request, lead, review)
        needed = [lead] + ([{'claude': 'codex', 'codex': 'claude'}[lead]] if review != 'none' else [])
        warnings = workflows.quota_warnings(self.quota_snapshot(), needed)
        if warnings and not lineage and values.get('acknowledge_quota') is not True:
            raise workflows.QuotaWarning('한도 경고: ' + ' / '.join(warnings) + '.')
        execution = execution_settings(values.get('execution'))
        now = time.time()
        job = {'id': uuid.uuid4().hex, 'request': request.strip(), 'title': request.strip().splitlines()[0][:70],
            'project': project, 'domain': domain, 'kind': kind, 'lead': lead, 'review': review, 'required_files': list(dict.fromkeys(required)),
            'allow_edit': kind == 'code' or values.get('allow_edit', False), 'status': 'queued', 'phase': 'queued',
            'created': now, 'updated': now, 'session_id': None, 'plan': '', 'result': '', 'error': None,
            'plan_approved': False, 'work_done': False, 'resuming': False}
        job['execution'] = execution
        job['limits'] = workflows.limits(values.get('limits'))
        if lineage:
            job.update(lineage)
        with self.cv:
            self.jobs[job['id']] = job
            self.store.save(job)
        self.store.event(job['id'], {'kind': 'route', 'actor': 'host', 'text': f"{kind} → {lead}; 검토: {review}. 직접 지정한 담당자는 우선 적용됩니다."})
        if warnings:
            self.store.event(job['id'], {'kind': 'diagnostic', 'actor': 'host', 'text': '시작 시점 한도 경고를 확인하고 진행했습니다: ' + ' / '.join(warnings)})
        self.launch(job)
        return dict(job)

    def launch(self, job):
        threading.Thread(target=self.run, args=(job,), daemon=True, name='job-' + job['id'][:8]).start()

    def stop(self, jid, reason='사용자 요청으로 중단했습니다. 기존 변경은 되돌리지 않았습니다.'):
        with self.cv:
            job = self.jobs[jid]
            if job['status'] in TERMINAL:
                return
            self.cancelled.add(jid)
            self.update(job, status='stopping', stop_reason=reason)
            worker = self.workers.get(jid)
            self.cv.notify_all()
        if worker:
            try:
                worker['job'].terminate()
            except TimeoutError:
                self.store.event(jid, {'kind': 'diagnostic', 'text': '중단 요청을 기록했습니다. 프로세스 정리가 끝날 때까지 프로젝트 잠금을 유지합니다.'})

    def extension_review(self, job):
        limit = job.get('final_review_limit', 2)
        if job['status'] not in ('interrupted', 'failed', 'blocked') or job['id'] in self.domains or job.get('review_stalled') or job.get('baseline_changed') or job.get('extension_pending') or job.get('final_review_count', 0) < limit or limit >= 6:
            return None
        try:
            verdict = json.loads((self.data / 'runs' / job['id'] / 'artifacts/final-review.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        return verdict if verdict.get('verdict') == 'REVISE' or job.get('review_invalidated') else None

    def resume(self, jid, extend_review=False):
        with self.cv:
            job = self.jobs[jid]
            if job['status'] not in ('interrupted', 'failed', 'blocked') or jid in self.domains:
                raise ValueError('아직 중단 처리가 끝나지 않았거나 이어서 실행할 수 없는 상태입니다.')
            if job.get('review_stalled'):
                raise ValueError('동일 지적이 반복됐습니다. 원인과 작업 범위를 다시 정해야 합니다.')
            limit = job.get('final_review_limit', 2)
            if extend_review:
                verdict = self.extension_review(job)
                if verdict is None:
                    raise ValueError('추가 검토 전에 막힌 원인과 작업 범위를 다시 정해야 합니다.')
                job['final_feedback'] = json.dumps(verdict, ensure_ascii=False) if verdict.get('verdict') == 'REVISE' else None
                job['extension_pending'] = True
            elif job.get('final_review_count', 0) >= limit and not job.get('extension_pending') and (job.get('pending_final_review') or {}).get('verdict', {}).get('verdict') != 'APPROVED':
                raise ValueError('검토 한도에 도달했습니다. 추가 검토를 선택하세요.' if self.extension_review(job) is not None else '검토 한도에 도달했습니다. 막힌 원인과 범위를 확인하고 새 작업을 시작하세요.')
            self.cancelled.discard(jid)
            self.update(job, status='queued', error=None, resuming=True)
        self.launch(job)

    def interrupted(self, jid):
        if self.closing or jid in self.cancelled:
            raise Stopped()

    def acquire(self, job):
        with self.cv:
            while len(self.compute) >= self.limit or any(overlaps(job['domain'], domain) for domain in self.domains.values()):
                self.interrupted(job['id'])
                self.cv.wait(.2)
            self.interrupted(job['id'])
            self.domains[job['id']] = job['domain']
            self.compute.add(job['id'])

    def human(self, job, event, proc):
        jid = job['id']
        paused_at = time.monotonic()
        self.store.question(jid, event)
        with self.cv:
            if jid in self.workers:
                self.workers[jid]['paused_at'] = paused_at
            self.compute.discard(jid)
            self.update(job, status='waiting')
            while True:
                self.interrupted(jid)
                if hasattr(proc, 'poll') and proc.poll() is not None:
                    self.store.expire(jid)
                    raise RuntimeError('답변 대기 중 작업자가 종료되었습니다. 질문을 만료 처리했습니다.')
                answer = self.store.get_answer(event['id'])
                if answer is not None and len(self.compute) < self.limit:
                    self.compute.add(jid)
                    if jid in self.workers:
                        self.workers[jid]['started'] += time.monotonic() - paused_at
                        self.workers[jid].pop('paused_at', None)
                        self.workers[jid]['last_output'] = time.monotonic()
                    self.update(job, status='running')
                    break
                self.cv.wait(.2)
        proc.stdin.write(json.dumps({'id': event['id'], 'answer': answer}, ensure_ascii=False) + '\n')
        proc.stdin.flush()

    def stage(self, job, phase, prompt='', **extra):
        jid = job['id']
        self.interrupted(jid)
        cap = job.get('limits', {})
        if cap.get('calls') and job.get('stage_calls', 0) >= cap['calls']:
            raise ReviewBlocked('설정한 단계 호출 한도에 도달했습니다. 한도를 조정하거나 후속 작업으로 이어가세요.')
        if cap.get('minutes') and job.get('active_seconds', 0) >= cap['minutes'] * 60:
            raise ReviewBlocked('설정한 실행 시간 한도에 도달했습니다.')
        job['stage_calls'] = job.get('stage_calls', 0) + 1
        self.store.save(job)
        self.update(job, status='running', phase=phase)
        actor = extra.pop('provider', job['lead'])
        folder = self.data / 'runs' / jid
        artifacts = folder / 'artifacts'
        artifacts.mkdir(parents=True, exist_ok=True)
        cfg = {'provider': actor, 'project': job['project'], 'kind': job['kind'],
            'mode': 'review' if phase.endswith('review') else 'work', 'prompt': prompt,
            'user_request': job['request'],
            'readonly': phase == 'plan' or (job['kind'] != 'code' and not job['allow_edit']),
            'session_id': job.get('session_id'), 'artifact_dir': str(artifacts), 'port': self.port,
            'runner': os.environ.get('CLAUDEX_RUNNER'), **extra}
        execution = execution_settings(job.get('execution'))
        cfg.update(execution=execution, **execution[actor], subagents=execution['subagents'] and phase == 'work')
        self.store.event(jid, {'kind': 'execution', 'actor': actor, 'phase': phase,
            'model': cfg['model'], 'effort': cfg['effort'], 'subagents': cfg['subagents']})
        env = os.environ.copy()
        for key in ('ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'CLAUDECODE'):
            env.pop(key, None)
        env['PYTHONIOENCODING'] = 'utf-8'
        # Windows venv python.exe is a redirector. Launch the actual interpreter inside the job.
        interpreter = sys.executable
        if os.name == 'nt':
            interpreter = getattr(sys, '_base_executable', sys.executable)
            if sys.prefix != sys.base_prefix:
                env['PYTHONPATH'] = str(Path(sys.prefix) / 'Lib/site-packages') + os.pathsep + env.get('PYTHONPATH', '')
        containment = Job()
        stderr, proc = None, None
        result, failure, cleaned, assigned = None, None, False, False
        try:
            stderr = (folder / f'{phase}-{uuid.uuid4().hex[:8]}.stderr.log').open('w', encoding='utf-8')
            proc = subprocess.Popen([interpreter, '-X', 'utf8', '-u', str(ROOT / 'providers.py')],
                cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr,
                text=True, encoding='utf-8', env=env, **WORKER_SPAWN)
            with self.cv:
                self.workers[jid] = {'job': containment, 'process': proc, 'started': time.monotonic(), 'last_output': time.monotonic(), 'seen_output': False}
            containment.assign(proc.pid)
            assigned = True
            self.interrupted(jid)
            cfg['expected_pid'] = proc.pid
            proc.stdin.write(json.dumps(cfg, ensure_ascii=False) + '\n')
            proc.stdin.flush()
            for line in proc.stdout:
                with self.cv:
                    self.workers[jid].update(last_output=time.monotonic(), seen_output=True)
                self.interrupted(jid)
                try:
                    event = json.loads(line)
                except ValueError:
                    self.store.event(jid, {'kind': 'diagnostic', 'actor': actor, 'text': '비정형 작업자 출력은 진단 로그에 남겼습니다.'})
                    stderr.write(line)
                    continue
                event['actor'] = event.get('provider', actor) if event.get('subagent_id') else actor
                event['phase'] = phase
                self.store.event(jid, event)
                if event['kind'] == 'question':
                    self.human(job, event, proc)
                elif event['kind'] == 'session' and event.get('session_id') and cfg['mode'] != 'review' and not event.get('subagent_id'):
                    job['session_id'] = event['session_id']
                    self.store.save(job)
                elif event['kind'] == 'result':
                    result = event.get('text', '')
                elif event['kind'] == 'failure':
                    failure = event.get('error')
                elif event['kind'] == 'rate_limit':
                    self.note_quota(event)
                with self.cv:
                    self.cv.notify_all()
            proc.wait(timeout=10)
            self.interrupted(jid)
            if proc.returncode or failure or result is None:
                raise RuntimeError(failure or f'작업자 종료 코드 {proc.returncode}. 로그와 로그인 상태를 확인하세요.')
            return result
        finally:
            try:
                if proc is not None:
                    if assigned:
                        containment.terminate()
                    elif proc.poll() is None:
                        proc.kill()
                    proc.wait(timeout=10)
                cleaned = True
            finally:
                for stream in (stderr, proc.stdin if proc else None, proc.stdout if proc else None):
                    if stream is not None:
                        try:
                            stream.close()
                        except OSError:
                            pass  # A dead pipe must not mask the failure or retain a cleaned worker.
                if cleaned:
                    containment.close()
                    with self.cv:
                        finished = self.workers.pop(jid, None)
                        if finished:
                            elapsed = (finished.get('paused_at') or time.monotonic()) - finished['started']
                            job['active_seconds'] = job.get('active_seconds', 0) + max(0, elapsed)
                            self.store.save(job)

    def inspect(self, job, plan, before, after, name):
        folder = self.data / 'runs' / job['id']
        artifact_dir = folder / 'artifacts'
        changed = delta(before, after)
        packet = folder / (name + '-packet.md')
        manifest = {'baseline': before, 'current': after, 'observed_interval_changes': changed, 'required_files': job.get('required_files', []),
            'attribution': 'Interval changes are not proof of app authorship. Existing dirty edits and external changes may coexist.'}
        proof_events = self.store.events(job=job['id'], limit=100, kinds=('tool_result', 'diagnostic'))
        full_manifest = folder / (name + '-manifest.json')
        full_proof = folder / (name + '-proof.json')
        full_plan = folder / (name + '-work-order.md')
        full_manifest.write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
        full_proof.write_text(json.dumps(proof_events, ensure_ascii=False), encoding='utf-8')
        full_plan.write_text(plan, encoding='utf-8')
        outputs = [p for p in artifact_dir.iterdir() if p.is_file() and not p.name.startswith('_claudex-preflight-')]
        brief = {'changed_count': len(changed), 'baseline_files': len(before['files']), 'current_files': len(after['files']),
            'changed_files_first_50': {path: {'before': before['files'].get(path), 'after': after['files'].get(path)} for path in changed[:50]},
            'limitation_count': len(before['limitations']) + len(after['limitations'])}
        body = '# Independent review packet\n\n## Full evidence (read as needed)\n' + '\n'.join(map(str, (full_manifest, full_proof, full_plan)))
        body += '\nThe inline evidence is bounded to 180 KB; manifests, work order and proof files retain full content. Missing inspected coverage must be reported as a limitation.\n'
        body += '\n## Original request\n' + job['request'] + '\n\n## Constraints\n' \
            + 'Read applicable project rules directly. Use local supplied evidence only; do not search for new literature. ' \
            + 'Do not run tests, edit, or delegate. Check actual artifacts and source files, not implementer self-assessment. ' \
            + 'Report unsupported claims. Approval means no material issue found in the stated coverage.\n\n' \
            + '## Work order excerpt\n' + excerpt(plan, 48000) + '\n\n## Actual artifact paths\n' \
            + '\n'.join(str(p) for p in outputs) \
            + '\n\n## Interval manifest excerpt\n' + excerpt(json.dumps(brief, ensure_ascii=False), 28000) \
            + '\n\n## Latest observed output excerpt\n' + excerpt(json.dumps(proof_events[-10:], ensure_ascii=False), 28000)
        packet.write_text(excerpt(body, 180000), encoding='utf-8')
        required = [str(p) for p in (packet, full_manifest, full_proof, full_plan)]
        required += [str(p) for p in outputs]
        required += [str(Path(job['domain']) / p) for p in after['files']]
        required += job.get('required_files', [])
        reviewer = 'claude' if job['lead'] == 'codex' else 'codex'
        review_mode = 'inspect' if name == 'final' and job['kind'] == 'code' and job.get('base') else 'review'
        result = self.stage(job, name + '_review', provider=reviewer, lead=job['lead'], packet=str(packet),
            review_mode=review_mode, base=job.get('base'), review_dir=str(folder / ('review-' + uuid.uuid4().hex)), preflight_files=required)
        value = json.loads(result)
        if value.get('preflight_failed'):
            raise ReviewBlocked(value['preflight_failed'])
        (artifact_dir / (name + '-review.json')).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
        return value

    def observe(self, job, before, after, artifacts):
        paths = delta(before, after)
        (artifacts.parent / 'observed-manifest.json').write_text(json.dumps({'baseline': before, 'current': after}, ensure_ascii=False), encoding='utf-8')
        (artifacts / 'changes.json').write_text(json.dumps({'observed_interval_changes': paths,
            'limitations': before['limitations'] + after['limitations'],
            'attribution': 'Observed changes during the interval; not proof of exclusive app authorship.'}, ensure_ascii=False, indent=2), encoding='utf-8')
        if paths and job['kind'] != 'code' and not job['allow_edit']:
            job.update(baseline_changed=True, extension_pending=False)
            self.store.save(job)
            raise ReviewBlocked('원본 편집이 꺼진 작업에서 자료 변경이 발견됐습니다. 앱 밖의 변경일 수도 있습니다. changes.json을 확인하세요. 자동 복구하지 않으며, 변경을 유지하려면 현재 자료로 새 작업을 시작하세요.')
        job['review'] = observed_level(paths, job['review'])
        if job['review'] == 'full' and not job['plan_approved']:
            job['remediation_required'] = True
            self.store.save(job)
            raise ReviewBlocked('사전 검토 없이 큰 변경이 발견됐습니다. 이어서 실행하면 현재 변경에 대한 시정 계획을 먼저 검토합니다. 사전 승인으로 표시하지 않습니다.')
        self.store.save(job)

    def run(self, job):
        jid = job['id']
        folder = self.data / 'runs' / jid
        artifacts = folder / 'artifacts'
        artifacts.mkdir(parents=True, exist_ok=True)
        try:
            self.acquire(job)
            self.update(job, status='running', phase='baseline')
            if job.get('resuming'):
                self.store.event(jid, {'kind': 'message', 'actor': 'host', 'text': '기록된 담당자 세션을 재사용합니다.' if job.get('session_id') else '기록된 담당자 세션이 없어 새 세션으로 이어갑니다.'})
            current = snapshot(job['domain'], folder / 'baseline-copies')
            baseline_path = folder / 'baseline.json'
            if job.get('resuming') and baseline_path.exists():
                prior = json.loads(baseline_path.read_text(encoding='utf-8'))
                self.store.event(jid, {'kind': 'message', 'actor': 'host', 'text': f'재개 전 상태를 다시 확인했습니다. 이전 기준 이후 변경 파일 {len(delta(prior, current))}개. 기존 결과를 확인하며 이어갑니다.'})
            else:
                baseline_path.write_text(json.dumps(current, ensure_ascii=False), encoding='utf-8')
            before = json.loads(baseline_path.read_text(encoding='utf-8'))
            if job.get('resuming') and job['kind'] != 'code' and not job['allow_edit']:
                self.observe(job, before, current, artifacts)
            pending = job.get('pending_final_review')
            if job.get('resuming') and job.get('work_done'):
                try:
                    report = (artifacts / 'result.md').read_bytes().decode('utf-8')
                except (OSError, UnicodeDecodeError) as exc:
                    # Persist invalidation before attempting a repair that may also fail.
                    if pending and pending['verdict']['verdict'] == 'REVISE':
                        job['final_feedback'] = json.dumps(pending['verdict'], ensure_ascii=False)
                    job.update(pending_final_review=None, review_invalidated=True)
                    pending = None
                    self.store.save(job)
                    self.store.event(jid, {'kind': 'message', 'actor': 'host', 'text': f'결과 파일을 읽지 못해 이전 판정을 무효화했습니다. 저장된 결과를 복원하고 새 검토가 필요합니다: {exc}'})
                    if isinstance(exc, UnicodeDecodeError):
                        (artifacts / 'result.md').replace(artifacts / ('result-unreadable-' + uuid.uuid4().hex + '.bin'))
                    if isinstance(job.get('result'), str):
                        (artifacts / 'result.md').write_bytes(job['result'].encode('utf-8'))
                    else:
                        job['work_done'] = False
                    self.store.save(job)
            if pending:
                report = (artifacts / 'result.md').read_bytes().decode('utf-8')
                matches = review_fingerprint(current, report) == pending['fingerprint']
                verdict = pending['verdict']
                if matches and verdict['verdict'] == 'APPROVED':
                    self.update(job, status='completed', phase='done', error=None, pending_final_review=None)
                    return
                job['result'] = report
                job['review_invalidated'] = not matches
                job['final_feedback'] = json.dumps(verdict, ensure_ascii=False) if verdict['verdict'] == 'REVISE' else None
                job['pending_final_review'] = None
                if matches:
                    record_findings(job, verdict)
                    if job['review_stalled']:
                        self.update(job, status='blocked', extension_pending=False, error='동일한 지적이 반복되어 자동 수정을 멈췄습니다. ' + verdict['summary'])
                        return
                self.store.save(job)
            if job.get('extension_pending'):
                job.update(final_review_limit=min(job.get('final_review_limit', 2) + 2, 6), extension_pending=False)
                self.store.save(job)
                self.store.event(jid, {'kind': 'message', 'actor': 'host', 'text': f"재개 상태를 확인하고 추가 검토를 적용했습니다. 누적 {job.get('final_review_count', 0)}회, 새 한도 {job['final_review_limit']}회."})
            head = git(job['domain'], 'rev-parse', 'HEAD', required=False)
            if not job.get('base'):
                job['base'] = head.decode().strip() if head else None
            if job['review'] == 'full' and not job['plan_approved']:
                while job.get('plan_review_count', 0) < 5:
                    if job.get('pending_plan_review') != pending_plan_key(job, current):
                        prompt = '계획만 작성하세요. 원본을 수정하거나 테스트를 실행하지 마세요. 요구사항, 실패 조건, 확인할 파일, 검증 명령을 포함하세요.\n\n' + job['request']
                        if job.get('remediation_required'):
                            prompt += '\n사전 승인 없는 변경을 이미 발견했습니다. 현재 상태와 관찰된 변경에 대한 시정 계획을 작성하세요. 사전 승인이 있었다고 말하지 마세요.\n' + json.dumps(delta(before, current), ensure_ascii=False)
                        if job.get('plan_feedback'):
                            prompt += '\n\n각 검토 지적에 수용/기각과 근거를 기록하고 계획에 반영하세요:\n' + job['plan_feedback']
                        required_before = pending_plan_key(job, current)['required']
                        job['plan'] = self.stage(job, 'plan', prompt)
                        job['pending_plan_review'] = {**pending_plan_key(job, current), 'required': required_before}
                        self.store.save(job)
                    else:
                        self.store.event(jid, {'kind': 'message', 'actor': 'host', 'text': '자료 상태가 같은 미검토 계획을 재사용합니다. 계획 작성 모델을 다시 호출하지 않습니다.'})
                    (artifacts / 'plan.md').write_text(job['plan'], encoding='utf-8')
                    verdict = self.inspect(job, job['plan'], before, current, 'plan')
                    job['plan_review_count'] = job.get('plan_review_count', 0) + 1
                    job['pending_plan_review'] = None
                    self.store.save(job)
                    if verdict['verdict'] == 'APPROVED':
                        job['plan_approved'] = True
                        if job.get('remediation_required'):
                            job['work_done'] = False
                            job['final_feedback'] = None
                        break
                    if verdict['verdict'] == 'BLOCKED':
                        raise RuntimeError('계획 검토 BLOCKED: ' + verdict['summary'])
                    job['plan_feedback'] = json.dumps(verdict, ensure_ascii=False)
                if not job['plan_approved']:
                    self.update(job, status='blocked', error='계획 검토 5회 안에 합의하지 못했습니다. 검토 결과를 확인하세요.')
                    return
            if not job['work_done']:
                prompt = job['request'] + '\n\n' + (('승인된 계획:\n' + job['plan']) if job['plan'] else '')
                if job.get('remediation_required'):
                    prompt += '\n이번 계획은 이미 수행된 변경에 대한 사후 시정 계획입니다. 현재 변경을 확인하고 승인된 시정만 수행하세요.'
                if job.get('resuming'):
                    prompt += '\n이 작업을 이어서 진행합니다. 이미 실행된 변경과 결과를 먼저 확인하고 완료된 변경을 무작정 반복하지 마세요.'
                job['result'] = self.stage(job, 'work', prompt)
                (artifacts / 'result.md').write_bytes(job['result'].encode('utf-8'))
                job['work_done'] = True
                self.store.save(job)
            after = snapshot(job['domain'], folder / 'final-copies')
            self.observe(job, before, after, artifacts)
            if job['review'] != 'none':
                limit = job.get('final_review_limit', 2)
                if job.get('final_review_count', 0) >= limit:
                    raise ReviewBlocked('최종 검토 한도에 도달했습니다. 결과와 남은 지적을 확인하세요.')
                while job.get('final_review_count', 0) < limit:
                    if job.get('final_feedback'):
                        job['result'] = self.stage(job, 'work', '최종 검토의 지적별 수용/기각과 근거를 판단하고 짧은 진행 메시지에 기록하세요. 타당한 지적을 고치고 관련 검증을 수행하세요. 자료가 부족하면 질문하세요. 최종 응답은 원래 요청한 형식의 산출물만 포함하세요. 지적 처분이나 작업 보고를 최종 산출물에 덧붙이지 마세요.\n' + job['final_feedback'])
                        (artifacts / 'result.md').write_bytes(job['result'].encode('utf-8'))
                        after = snapshot(job['domain'], folder / 'final-copies')
                        self.observe(job, before, after, artifacts)
                        job['final_feedback'] = None
                        self.store.save(job)
                    verdict = self.inspect(job, job['plan'] or job['request'], before, after, 'final')
                    job['final_review_count'] = job.get('final_review_count', 0) + 1
                    job['review_invalidated'] = False
                    job['pending_final_review'] = {'verdict': verdict, 'fingerprint': review_fingerprint(after, job['result'])}
                    self.store.save(job)
                    fresh = snapshot(job['domain'], folder / 'review-copies')
                    if delta(after, fresh):
                        self.update(job, status='blocked', pending_final_review=None, review_invalidated=True,
                            final_feedback=json.dumps(verdict, ensure_ascii=False) if verdict['verdict'] == 'REVISE' else None,
                            error='검토 중 프로젝트 파일이 변경됐습니다. 현재 검토를 승인으로 적용할 수 없습니다. 재개하면 현재 상태를 다시 검토합니다.')
                        return
                    if verdict['verdict'] == 'APPROVED':
                        break
                    job['final_feedback'] = json.dumps(verdict, ensure_ascii=False) if verdict['verdict'] == 'REVISE' else None
                    record_findings(job, verdict)
                    job['pending_final_review'] = None
                    self.store.save(job)
                    if verdict['verdict'] == 'BLOCKED' or job['final_review_count'] >= limit or job['review_stalled']:
                        reason = '동일한 지적이 반복되어 자동 수정을 멈췄습니다. ' if job['review_stalled'] else ''
                        self.update(job, status='blocked', error=reason + verdict['summary'])
                        return
            self.update(job, status='completed', phase='done', error=None, pending_final_review=None, review_invalidated=False)
        except Stopped:
            self.update(job, status='interrupted', error=job.get('stop_reason') or '앱 종료로 중단했습니다. 기존 변경은 되돌리지 않았습니다.')
        except ReviewBlocked as exc:
            self.update(job, status='blocked', error=str(exc))
        except Exception as exc:
            self.update(job, status='failed', error=str(exc))
        finally:
            self.store.expire(jid)
            with self.cv:
                self.compute.discard(jid)
                if jid not in self.workers:
                    self.domains.pop(jid, None)
                else:
                    self.update(job, status='blocked', error='작업자 정리가 확인되지 않아 프로젝트 잠금을 유지합니다. 앱을 종료해 프로세스를 정리하세요.')
                self.cv.notify_all()

    def check_timeouts(self, now):
        with self.cv:
            budget_hits = [jid for jid, worker in self.workers.items()
                if self.jobs[jid]['status'] not in TERMINAL | {'waiting', 'stopping'}
                and self.jobs[jid].get('limits', {}).get('minutes')
                and self.jobs[jid].get('active_seconds', 0) + now - worker['started'] >= self.jobs[jid]['limits']['minutes'] * 60]
            overdue = [(jid, worker['seen_output']) for jid, worker in self.workers.items()
                if self.jobs[jid]['status'] not in TERMINAL | {'waiting', 'stopping'}
                and now - worker['last_output'] > (1800 if worker['seen_output'] else 300)]
        for jid in budget_hits:
            self.stop(jid, reason='설정한 실행 시간 한도에 도달해 중단했습니다. 기존 변경은 보존했습니다.')
        for jid, initialized in overdue:
            reason = '30분간 작업자 출력이 없어 중단했습니다.' if initialized else '5분 안에 작업자가 시작 출력을 보내지 않아 중단했습니다.'
            self.store.event(jid, {'kind': 'diagnostic', 'text': reason})
            self.stop(jid, reason=reason)

    def watchdog(self):
        while not self.closing:
            self.check_timeouts(time.monotonic())
            time.sleep(1)


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    @property
    def manager(self):
        return self.server.manager

    def log_message(self, *_args):
        pass  # Never log authorization headers, bodies, pairing fragments or query strings.

    def reply(self, value, status=200):
        body = json.dumps(value, ensure_ascii=False).encode('utf-8')
        self.headers_out(status, 'application/json; charset=utf-8', len(body))
        self.wfile.write(body)

    def headers_out(self, status, content_type, length=None, attachment=None):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if length is not None:
            self.send_header('Content-Length', str(length))
        if self.close_connection:
            self.send_header('Connection', 'close')
        if attachment:
            from urllib.parse import quote
            self.send_header('Content-Disposition', "attachment; filename*=UTF-8''" + quote(attachment))
        self.end_headers()

    def boundary(self, auth=True, mutation=False):
        if self.headers.get('Host') != f'127.0.0.1:{self.manager.port}':
            raise PermissionError('잘못된 Host입니다.')
        site = self.headers.get('Sec-Fetch-Site')
        if site in ('cross-site', 'same-site'):
            raise PermissionError('다른 웹사이트의 요청은 허용하지 않습니다.')
        origin = self.headers.get('Origin')
        if (mutation and origin != self.manager.origin) or (origin and origin != self.manager.origin):
            raise PermissionError('같은 앱 화면에서 요청하세요.')
        if auth and not hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + self.manager.token):
            raise PermissionError('앱 화면을 다시 연결하세요.')

    def do_GET(self):
        try:
            url = urlparse(self.path)
            path = unquote(url.path)
            self.boundary(auth=path.startswith('/api/') and path != '/api/health')
            if path == '/api/health':
                return self.reply({'app': 'claudex-workbench', 'version': '0.1.0'})
            if path in ('/', '/app.js', '/workflow.js', '/style.css', '/glass.js', '/liquidglass.js'):
                filename = 'index.html' if path == '/' else path[1:]
                data = (ROOT / 'static' / filename).read_bytes()
                self.headers_out(200, mimetypes.guess_type(filename)[0] or 'text/plain', len(data))
                self.wfile.write(data)
            elif path == '/api/jobs':
                self.reply({'jobs': self.manager.public_jobs(), 'questions': self.manager.store.questions(), 'limit': self.manager.limit,
                    'providers': {p: bool(cli_path(p)) for p in ('claude', 'codex')},
                    'quota': workflows.quota_summary(self.manager.quota_snapshot())})
            elif re.fullmatch(r'/api/jobs/[a-f0-9]{32}/(workflow|changes|evidence)', path):
                _, _, _, jid, action = path.split('/')
                job = self.manager.jobs[jid]
                if action == 'changes':
                    self.reply(workflows.changes(self.manager, jid, parse_qs(url.query).get('path', [None])[0]))
                elif action == 'evidence':
                    self.reply(workflows.evidence(self.manager, jid))
                else:
                    self.reply({'findings': workflows.findings(self.manager, jid), 'usage': workflows.usage(self.manager, jid),
                        'parent': job.get('parent_id'), 'children': [{'id': j['id'], 'title': j['title'], 'status': j['status'], 'kind': j.get('followup_kind'), 'accepted_findings': j.get('accepted_findings', [])} for j in self.manager.public_jobs() if j.get('parent_id') == jid]})
            elif re.fullmatch(r'/api/jobs/[a-f0-9]{32}', path):
                jid = path.rsplit('/', 1)[-1]
                job = self.manager.jobs[jid]
                directory = self.manager.data / 'runs' / jid / 'artifacts'
                self.reply({'job': dict(job), 'extend_available': self.manager.extension_review(job) is not None, 'events': self.manager.store.events(job=jid, limit=10000),
                    'questions': self.manager.store.questions(jid), 'artifacts': [p.name for p in directory.iterdir() if p.is_file()] if directory.exists() else []})
            elif path.startswith('/api/artifacts/'):
                bits = path.split('/', 4)
                if len(bits) != 5 or not re.fullmatch('[a-f0-9]{32}', bits[3]) or bits[3] not in self.manager.jobs:
                    raise ValueError('잘못된 결과 파일입니다.')
                file = download_path(self.manager.data / 'runs' / bits[3] / 'artifacts', bits[4])
                data = file.read_bytes()
                self.headers_out(200, 'application/octet-stream', len(data), file.name)
                self.wfile.write(data)
            elif path == '/api/events':
                after = int(parse_qs(url.query).get('after', ['0'])[0])
                if after < 0:
                    raise ValueError('잘못된 이벤트 위치입니다.')
                self.headers_out(200, 'application/x-ndjson; charset=utf-8')
                deadline = time.monotonic() + 25
                while time.monotonic() < deadline and not self.manager.closing:
                    events = self.manager.store.events(after=after)
                    for event in events:
                        self.wfile.write((json.dumps(event, ensure_ascii=False) + '\n').encode())
                        after = event['id']
                    if not events:
                        self.wfile.write(b'{"heartbeat":true}\n')
                    self.wfile.flush()
                    with self.manager.cv:
                        self.manager.cv.wait(.5)
                self.close_connection = True
            else:
                self.reply({'error': '찾을 수 없습니다.'}, 404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except PermissionError as exc:
            self.reply({'error': str(exc)}, 403)
        except (KeyError, ValueError, FileNotFoundError) as exc:
            self.reply({'error': str(exc)}, 400)

    def do_POST(self):
        try:
            path = urlparse(self.path).path
            self.boundary(auth=path not in ('/api/pair', '/api/reopen', '/api/science-mcp'), mutation=True)
            if path == '/api/science-mcp':
                science_mcp.authorize(self.manager, self.headers.get('Authorization'))
            length = int(self.headers.get('Content-Length', '0'))
            body_limit = 800000 if path == '/api/science-mcp' else 200000
            if length < 0 or length > body_limit or self.headers.get_content_type() != 'application/json':
                raise ValueError('JSON 요청의 크기 또는 형식이 잘못됐습니다.')
            values = json.loads(self.rfile.read(length) or b'{}')
            if not isinstance(values, dict):
                raise ValueError('JSON 객체가 필요합니다.')
            if path == '/api/science-mcp':
                self.reply(science_mcp.dispatch(self.manager, values))
            elif path == '/api/science-mcp/setup':
                self.reply(science_mcp.setup(self.manager))
            elif path == '/api/pair':
                self.reply({'token': self.manager.pair(values.get('nonce'))})
            elif path == '/api/reopen':
                self.manager.reopen()
                self.reply({'opened': True})
            elif path == '/api/jobs':
                try:
                    self.reply(self.manager.create(values), 201)
                except workflows.QuotaWarning as exc:
                    self.reply({'error': str(exc), 'quota_warning': True}, 409)
            elif path == '/api/settings':
                limit = values.get('limit')
                if type(limit) is not int or not 1 <= limit <= 4:
                    raise ValueError('동시 실행 한도는 1~4입니다.')
                with self.manager.cv:
                    self.manager.limit = limit
                    self.manager.cv.notify_all()
                self.reply({'limit': limit})
            elif re.fullmatch(r'/api/jobs/[a-f0-9]{32}/(decision|followup|restore|limits|science)', path):
                _, _, _, jid, action = path.split('/')
                if action == 'science':
                    result = workflows.science(self.manager, jid, values)
                elif action == 'decision':
                    result = workflows.decide(self.manager, jid, values)
                elif action == 'followup':
                    result = workflows.followup(self.manager, jid, values)
                elif action == 'restore':
                    result = workflows.restore(self.manager, jid, values)
                else:
                    with self.manager.cv:
                        job = self.manager.jobs[jid]
                        job['limits'] = workflows.limits(values)
                        self.manager.store.save(job)
                        result = {'ok': True}
                self.reply(result)
            elif re.fullmatch(r'/api/jobs/[a-f0-9]{32}/(stop|resume|extend-review|answer)', path):
                _, _, _, jid, action = path.split('/')
                if jid not in self.manager.jobs:
                    raise KeyError('없는 작업입니다.')
                if action == 'stop':
                    self.manager.stop(jid)
                elif action == 'resume':
                    self.manager.resume(jid)
                elif action == 'extend-review':
                    self.manager.resume(jid, extend_review=True)
                else:
                    qid, answer = values.get('question'), values.get('answer')
                    if not isinstance(qid, str) or not isinstance(answer, dict):
                        raise ValueError('질문과 답변 형식을 확인하세요.')
                    if 'approved' in answer and type(answer['approved']) is not bool:
                        raise ValueError('승인 여부는 참 또는 거짓이어야 합니다.')
                    if not isinstance(answer.get('text', ''), str) or not isinstance(answer.get('values', {}), dict):
                        raise ValueError('답변 형식이 잘못됐습니다.')
                    question = next((q for q in self.manager.store.questions(jid) if q['id'] == qid), None)
                    if not question:
                        raise ValueError('이미 처리했거나 만료된 질문입니다.')
                    if question['question_type'] == 'input' and not answer.get('text', '').strip():
                        raise ValueError('답변을 입력하세요.')
                    if question['question_type'] in ('approval', 'form') and 'approved' not in answer:
                        raise ValueError('허용 여부를 선택하세요.')
                    if question['question_type'] == 'questions':
                        required = [q.get('id') or q['question'] for q in question.get('questions', [])]
                        if any(not isinstance(answer.get('values', {}).get(key), str) or not answer['values'][key].strip() for key in required):
                            raise ValueError('모든 질문에 답변하세요.')
                    if question['question_type'] == 'form' and answer.get('approved') is True:
                        import jsonschema
                        try:
                            jsonschema.validate(answer.get('values', {}), question.get('schema', {}))
                        except jsonschema.ValidationError as exc:
                            raise ValueError('요청 양식과 답변 형식이 다릅니다: ' + exc.message) from exc
                    self.manager.store.answer(jid, qid, answer)
                    with self.manager.cv:
                        self.manager.cv.notify_all()
                self.reply({'ok': True})
            else:
                self.reply({'error': '찾을 수 없습니다.'}, 404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except PermissionError as exc:
            self.close_connection = True  # The body may be unread; left in the stream it becomes the next request line.
            self.reply({'error': str(exc)}, 403)
        except (KeyError, ValueError, OSError, ReviewBlocked) as exc:
            self.close_connection = True
            self.reply({'error': str(exc)}, 400)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8769)
    parser.add_argument('--open', action='store_true')
    args = parser.parse_args()
    DATA.mkdir(exist_ok=True)
    backend_job = Job()
    backend_job.assign(os.getpid())
    manager = Manager(DATA, args.port)
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    server.daemon_threads = True
    server.manager = manager
    threading.Thread(target=manager.watchdog, daemon=True).start()
    if args.open:
        manager.reopen()
    print(f'Claudex Workbench: {manager.origin} (pair using {"start.ps1" if os.name == "nt" else "start.sh"})', flush=True)
    try:
        server.serve_forever()
    finally:
        manager.closing = True
        with manager.cv:
            manager.cv.notify_all()
        server.server_close()
        # Windows: the process-held Job Object closes on process exit and contains all descendants.
        # POSIX: workers watch their parent (processes.exit_with_parent) and kill their own tree.


if __name__ == '__main__':
    main()
