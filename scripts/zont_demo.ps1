param(
    [string]$Python = '',
    [int]$BackendPort = 8187,
    [int]$FrontendPort = 5187
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($Python)) {
    $Python = Join-Path $projectRoot 'backend\.venv\Scripts\python.exe'
}
if (-not (Test-Path -LiteralPath $Python)) {
    throw 'Сначала выполните scripts/bootstrap.ps1 или передайте путь -Python.'
}
if ($BackendPort -eq $FrontendPort -or $BackendPort -lt 1 -or $BackendPort -gt 65535 -or
    $FrontendPort -lt 1 -or $FrontendPort -gt 65535) {
    throw 'Задайте разные корректные порты backend и frontend.'
}
$listeners = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
if ($listeners | Where-Object { $_.Port -in @($BackendPort, $FrontendPort) }) {
    throw 'Один из портов демонстрации уже занят. Работающие серверы не остановлены.'
}
$directory = Join-Path $projectRoot 'outputs\zont-demo'
New-Item -ItemType Directory -Force -Path $directory | Out-Null
$environment = @{
    PYTHONPATH = Join-Path $projectRoot 'backend'
    PYTHONIOENCODING = 'utf-8'
    DATA_DIR = $directory
    TEST_DATA_DIR = $directory
    STATE_FILE = Join-Path $directory 'demo-state.json'
    MEDIA_DIR = Join-Path $directory 'media'
    OPS_METADATA_RUNTIME = 'false'
    STORAGE_BACKEND = 'json'
    AUTH_DATABASE_DSN = ''
    OPS_DATABASE_DSN = ''
    DEMO_MODE = 'true'
    ZONT_MODE = 'demo'
    ZONT_TOKEN = ''
    ZONT_NETWORK_ID = ''
    FRONTEND_ORIGIN = "http://127.0.0.1:$FrontendPort"
    VITE_BACKEND_TARGET = "http://127.0.0.1:$BackendPort"
    VITE_FRONTEND_HOST = '127.0.0.1'
    VITE_FRONTEND_PORT = "$FrontendPort"
}
$previous = @{}
$backendProcess = $null
foreach ($name in $environment.Keys) {
    $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
    [Environment]::SetEnvironmentVariable($name, $environment[$name], 'Process')
}
try {
    & $Python (Join-Path $PSScriptRoot 'prepare_zont_demo.py')
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось подготовить демонстрацию.' }
    $backendProcess = Start-Process -FilePath $Python -ArgumentList @(
        '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', "$BackendPort"
    ) -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $directory 'backend.log') `
        -RedirectStandardError (Join-Path $directory 'backend-error.log')
    $vite = Join-Path $projectRoot 'frontend\node_modules\vite\bin\vite.js'
    $frontendProcess = Start-Process -FilePath (Get-Command node -ErrorAction Stop).Source `
        -ArgumentList @(('"' + $vite + '"'), '--host', '127.0.0.1', '--port', "$FrontendPort", '--strictPort') `
        -WorkingDirectory (Join-Path $projectRoot 'frontend') -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $directory 'frontend.log') `
        -RedirectStandardError (Join-Path $directory 'frontend-error.log')
    @{ backend = $backendProcess.Id; frontend = $frontendProcess.Id } |
        ConvertTo-Json | Set-Content -LiteralPath (Join-Path $directory 'processes.json') -Encoding utf8
    Write-Host "Мониторинг: http://127.0.0.1:$FrontendPort/monitoring"
    Write-Host "Backend: http://127.0.0.1:$BackendPort/api/v1/health"
    Write-Host "Учётные данные: $(Join-Path $directory 'credentials.json')"
} finally {
    foreach ($name in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process')
    }
}
