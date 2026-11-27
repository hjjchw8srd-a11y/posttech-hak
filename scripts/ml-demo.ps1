param(
    [switch]$PrepareOnly,
    [switch]$BackendOnly,
    [int]$BackendPort = $(if ($env:BACKEND_PORT) { [int]$env:BACKEND_PORT } else { 8000 }),
    [int]$FrontendPort = 5173,
    [string]$DemoDataDir = '.ml-demo'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root 'backend/.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Install backend and ML dependencies before starting ML Demo Mode.'
}

Push-Location $root
try {
    $base = (New-Item -ItemType Directory -Force -Path $DemoDataDir).FullName
    $auth = (New-Item -ItemType Directory -Force (Join-Path $base 'auth')).FullName
    $state = Join-Path $base 'ml-state.json'
    $env:PYTHONPATH = Join-Path $root 'backend'
    $env:DATA_DIR = $auth
    $env:STATE_FILE = Join-Path $auth 'demo-state.json'
    $env:MEDIA_DIR = Join-Path $auth 'media'
    $env:TEST_DATA_DIR = $null
    $env:DEMO_MODE = 'true'
    $env:ML_DEMO_MODE = 'true'
    $env:ML_DEMO_STATE_FILE = $state
    $env:ML_DEMO_BUNDLE_DIR = Join-Path $root 'heat_results/heat_norm'

    if (-not (Test-Path -LiteralPath $state)) {
        & $python -m app.forecasts --state-file $state import --archive data/synthetic/data.zip --created-at 2026-11-27T00:00:00Z
        if ($LASTEXITCODE) { exit $LASTEXITCODE }
    }
    & $python -m app.forecasts --state-file $state refresh --resource heat
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    & $python -m app.seed --data-dir $auth
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    if ($PrepareOnly) { return }
    if ($BackendOnly) {
        & $python -m uvicorn app.main:app --host 127.0.0.1 --port $BackendPort
        exit $LASTEXITCODE
    }
    $localNode = Get-ChildItem frontend/.venv -Filter 'node-v24*' -Directory -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($localNode) { $env:Path = "$($localNode.FullName);$env:Path" }
    $env:VITE_ML_DEMO_MODE = 'true'
    & (Join-Path $PSScriptRoot 'dev.ps1') -UsePreparedState -BackendPort $BackendPort -FrontendPort $FrontendPort
} finally {
    Pop-Location
}
