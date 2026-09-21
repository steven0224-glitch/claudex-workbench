param([int]$Port = 8769)
$ErrorActionPreference = 'Stop'
$appRoot = $PSScriptRoot
$origin = "http://127.0.0.1:$Port"
try {
    $health = Invoke-RestMethod "$origin/api/health" -TimeoutSec 2
} catch {
    $health = $null
}
if ($health) {
    if ($health.app -eq 'claudex-workbench') {
        Invoke-RestMethod "$origin/api/reopen" -Method Post -ContentType 'application/json' -Headers @{ Origin = $origin } -Body '{}' | Out-Null
        Write-Host '진행 중인 작업실을 새 화면으로 열었습니다.'
        exit 0
    }
    throw '해당 포트를 다른 앱이 사용하고 있습니다. -Port 값으로 다른 포트를 지정하세요.'
}
$python = Join-Path $appRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    python -m venv (Join-Path $appRoot '.venv')
    if ($LASTEXITCODE -ne 0) { throw 'Python 가상 환경 생성에 실패했습니다.' }
    & $python -m pip install -r (Join-Path $appRoot 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw '의존성 설치에 실패했습니다.' }
}
$dataDir = Join-Path $appRoot '.local'
New-Item -ItemType Directory -Path $dataDir -Force | Out-Null
$arguments = '"{0}" --port {1} --open' -f (Join-Path $appRoot 'app.py'), $Port
$backend = Start-Process -FilePath $python -ArgumentList $arguments -WorkingDirectory $appRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $dataDir 'server.log') -RedirectStandardError (Join-Path $dataDir 'server-error.log') -PassThru
Start-Sleep -Milliseconds 800
if ($backend.HasExited) { throw '앱 실행에 실패했습니다. .local/server-error.log를 확인하세요.' }
Write-Host "작업실을 시작했습니다: $origin"
