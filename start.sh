#!/usr/bin/env bash
# macOS/Linux launcher; mirrors start.ps1. Usage: ./start.sh [port]
set -euo pipefail
port="${1:-8769}"
app_root="$(cd "$(dirname "$0")" && pwd)"
origin="http://127.0.0.1:$port"

if health="$(curl -fsS --max-time 2 "$origin/api/health" 2>/dev/null)"; then
    if [[ "$health" == *'"app": "claudex-workbench"'* || "$health" == *'"app":"claudex-workbench"'* ]]; then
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
nohup "$python" "$app_root/app.py" --port "$port" --open >"$data_dir/server.log" 2>"$data_dir/server-error.log" </dev/null &
backend=$!
sleep 0.8
if ! kill -0 "$backend" 2>/dev/null; then
    echo '앱 실행에 실패했습니다. .local/server-error.log를 확인하세요.' >&2
    exit 1
fi
echo "작업실을 시작했습니다: $origin"
