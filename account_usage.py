"""Read account limits through logged-in CLIs; never read or return credentials."""
import asyncio
import json
import math
from pathlib import Path
import threading
import time

from processes import Job
from providers import cli_path, installed_runner


def window(label, value, field, reset):
    value = value if isinstance(value, dict) else {}
    used = value.get(field)
    remaining = round(max(0, min(100, 100 - used)), 1) if type(used) in (int, float) and math.isfinite(used) else None
    return {'label': label, 'remaining': remaining, 'resets_at': value.get(reset)}


def normalize_claude(data):
    limits = data.get('rate_limits') or {}
    result = [window('5시간', limits.get('five_hour'), 'utilization', 'resets_at'),
              window('주간', limits.get('seven_day'), 'utilization', 'resets_at')]
    fable = next((x for x in (limits.get('model_scoped') or []) if 'fable' in str(x.get('display_name', '')).lower()), None)
    if fable is None:
        fable = next(({'utilization': x.get('percent'), 'resets_at': x.get('resets_at')}
            for x in (limits.get('limits') or []) if x.get('kind') == 'weekly_scoped' and 'fable' in str(((x.get('scope') or {}).get('model') or {}).get('display_name', '')).lower()), None)
    result.append(window('Fable 주간', fable or limits.get('seven_day_fable'), 'utilization', 'resets_at'))
    return {'windows': result}


def normalize_codex(data):
    buckets = data.get('rateLimitsByLimitId')
    buckets = buckets if isinstance(buckets, dict) and buckets else {'codex': data.get('rateLimits') or {}}
    windows = []
    for name, bucket in buckets.items():
        if not isinstance(bucket, dict):
            continue
        for key in ('primary', 'secondary'):
            value = bucket.get(key)
            if not isinstance(value, dict):
                continue
            minutes = value.get('windowDurationMins')
            label = {300: '5시간', 10080: '주간'}.get(minutes, f'{minutes}분' if minutes else '사용 한도')
            if name != 'codex':
                label = (bucket.get('limitName') or name) + ' · ' + label
            windows.append(window(label, value, 'usedPercent', 'resetsAt'))
    for label in ('5시간', '주간'):
        if not any(w['label'] == label for w in windows):
            windows.append(window(label, None, 'usedPercent', 'resetsAt'))
    return {'windows': windows}


async def claude_usage(folder):
    argv = [cli_path('claude'), '--output-format', 'stream-json', '--input-format', 'stream-json',
        '--verbose', '--tools', '', '--setting-sources', '', '--settings', '{"disableAllHooks":true}',
        '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}', '--no-session-persistence']
    return normalize_claude(await read_cli(folder, argv, claude=True))


async def codex_usage(folder):
    runner, _ = installed_runner()
    argv = runner.cli_prefix('codex', cli_path('codex')) + ['app-server', '--stdio']
    return normalize_codex(await read_cli(folder, argv))


async def read_cli(folder, argv, claude=False):
    """Only initialization and account usage RPCs; no model turn or auth export."""
    containment, proc = Job(), None
    try:
        proc = await asyncio.create_subprocess_exec(*argv, cwd=str(folder),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, creationflags=0x08000000, limit=8*1024*1024)
        containment.assign(proc.pid)
        async def rpc(number, method, params):
            request = {'type': 'control_request', 'request_id': str(number), 'request': {'subtype': method, **params}} if claude else {'id': number, 'method': method, 'params': params}
            proc.stdin.write((json.dumps(request)+'\n').encode())
            await proc.stdin.drain()
            while line := await proc.stdout.readline():
                message = json.loads(line)
                if claude:
                    response = message.get('response', {})
                    if message.get('type') == 'control_response' and response.get('request_id') == str(number):
                        if response.get('subtype') != 'success':
                            raise ValueError('CLI usage unavailable')
                        return response.get('response', {})
                elif message.get('id') == number:
                    if 'error' in message:
                        raise ValueError('CLI usage unavailable')
                    return message['result']
            raise ValueError('CLI disconnected')
        if claude:
            await rpc(1, 'initialize', {'hooks': {}})
            return await rpc(2, 'get_usage', {})
        await rpc(1, 'initialize', {'clientInfo': {'name': 'claudex_usage', 'version': '1'}, 'capabilities': {'experimentalApi': True}})
        proc.stdin.write(b'{"method":"initialized","params":{}}\n')
        await proc.stdin.drain()
        return await rpc(2, 'account/rateLimits/read', {})
    finally:
        containment.close()
        if proc:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            await proc.wait()


class UsageCache:
    def __init__(self, folder):
        self.folder, self.lock, self.value = Path(folder), threading.Lock(), None

    async def collect(self):
        async def read(provider, callback):
            try:
                if not cli_path(provider):
                    raise ValueError('CLI missing')
                return await asyncio.wait_for(callback(self.folder), timeout=40)
            except Exception:
                return {'windows': [], 'error': '조회 불가 · CLI 로그인과 연결을 확인하세요.'}
        claude, codex = await asyncio.gather(read('claude', claude_usage), read('codex', codex_usage))
        return {'claude': claude, 'codex': codex, 'checked_at': time.time()}

    def read(self):
        with self.lock:
            if self.value is None or time.time() - self.value['checked_at'] >= 60:
                self.folder.mkdir(parents=True, exist_ok=True)
                self.value = asyncio.run(self.collect())
            return self.value
