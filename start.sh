#!/usr/bin/env bash
# macOS launcher. Usage: ./start.sh [port] [--no-open]
set -euo pipefail
[[ "$(uname -s)" == Darwin ]] || { echo 'Claudex Workbench는 macOS 전용입니다.' >&2; exit 1; }
port="${1:-8769}"
open_browser="${2:-}"
[[ -z "$open_browser" || "$open_browser" == --no-open ]] || { echo '지원하지 않는 실행 옵션입니다.' >&2; exit 1; }
app_root="$(cd "$(dirname "$0")" && pwd)"
origin="http://127.0.0.1:$port"

if health="$(curl -fsS --max-time 2 "$origin/api/health" 2>/dev/null)"; then
    if [[ "$health" == *'"app": "claudex-workbench"'* || "$health" == *'"app":"claudex-workbench"'* ]]; then
        if [[ "$open_browser" == --no-open ]]; then
            echo '작업실 서버에 연결했습니다.'
            exit 0
        fi
        curl -fsS -X POST -H 'Content-Type: application/json' -H "Origin: $origin" -d '{}' "$origin/api/reopen" >/dev/null
        echo '진행 중인 작업실을 새 화면으로 열었습니다.'
        exit 0
    fi
    echo '해당 포트를 다른 앱이 사용하고 있습니다. ./start.sh <포트> 로 다른 포트를 지정하세요.' >&2
    exit 1
fi

python="$app_root/.venv/bin/python"
if [[ ! -x "$python" ]]; then
    base="$(command -v python3 || true)"
    [[ -x /opt/homebrew/bin/python3 ]] && base=/opt/homebrew/bin/python3
    [[ -n "$base" ]] || { echo 'Python 3.11 이상이 필요합니다.' >&2; exit 1; }
    "$base" -m venv "$app_root/.venv" || { echo 'Python 가상 환경 생성에 실패했습니다.' >&2; exit 1; }
    "$python" -m pip install -r "$app_root/requirements.txt" || { echo '의존성 설치에 실패했습니다.' >&2; exit 1; }
fi

data_dir="$app_root/.local"
mkdir -p "$data_dir"
cd "$app_root"
"$python" - "$app_root" "$port" "$open_browser" <<'PYTHON'
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import urlopen

root, port = Path(sys.argv[1]), int(sys.argv[2])
if not 1 <= port <= 65535:
    raise SystemExit('포트는 1~65535여야 합니다.')
with (root / '.local/server.log').open('ab') as out, (root / '.local/server-error.log').open('ab') as err:
    argv = [sys.executable, str(root / 'app.py'), '--port', str(port)]
    if sys.argv[3] != '--no-open': argv.append('--open')
    process = subprocess.Popen(argv,
        cwd=root, stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
origin = f'http://127.0.0.1:{port}'
for _ in range(40):
    if process.poll() is not None:
        raise SystemExit('앱 실행에 실패했습니다. .local/server-error.log를 확인하세요.')
    try:
        with urlopen(origin + '/api/health', timeout=1) as response:
            if json.load(response).get('app') == 'claudex-workbench':
                (root / '.local/server.pid').write_text(str(process.pid))
                print('작업실 서버 응답을 확인했습니다: ' + origin)
                break
    except (OSError, ValueError):
        pass
    time.sleep(0.25)
else:
    raise SystemExit('서버 응답이 지연되고 있습니다. .local/server-error.log를 확인하세요.')
PYTHON
