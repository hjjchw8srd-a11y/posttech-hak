param(
    [ValidateSet('Prepare', 'ActivateSimulation', 'Start', 'ListOwners', 'SetOwner')]
    [string]$Step = 'Start',
    [string]$DemoDir = 'outputs\receipt-demo',
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 5173,
    [string]$UserId = '',
    [string]$Login = ''
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $python = Join-Path $root 'backend\.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        throw 'Сначала выполните pwsh -File .\scripts\bootstrap.ps1.'
    }
    $target = [System.IO.Path]::GetFullPath($DemoDir, $root)
    $env:PYTHONPATH = Join-Path $root 'backend'
    $env:PYTHONUTF8 = '1'
    if ($Step -eq 'Prepare') {
        & $python -m tools.energy_dataset.receipt_holdout --out $target
        if ($LASTEXITCODE -ne 0) { throw 'Ошибка подготовки демонстрационного снимка.' }
    }

    if ($Step -in 'Prepare', 'ActivateSimulation') {
        & $python -m tools.energy_dataset.receipt_simulation --prepared $target --activate
        if ($LASTEXITCODE -ne 0) { throw 'Ошибка выбора синтетических квитанций.' }
        return
    }

    if (-not (Test-Path -LiteralPath (Join-Path $target 'ready.json'))) {
        throw 'Сначала выполните receipt_demo.ps1 -Step Prepare в новом каталоге.'
    }
    $dataPath = Join-Path $target 'app'
    if ($Step -eq 'ListOwners') {
        & $python -m app.seed.credentials --data-dir $dataPath list-owners
    } elseif ($Step -eq 'SetOwner') {
        if ([string]::IsNullOrWhiteSpace($UserId) -or [string]::IsNullOrWhiteSpace($Login)) {
            throw 'Укажите параметры -UserId и -Login.'
        }
        & $python -m app.seed.credentials --data-dir $dataPath set-owner --user-id $UserId --login $Login
    } else {
        $env:DEMO_MODE = 'true'
        $env:OPS_METADATA_RUNTIME = 'false'
        $env:FORECAST_PYTHON = $python
        $env:FORECAST_FEATURES_DIR = Join-Path $target 'features'
        $env:FORECAST_DEMO_FILE = Join-Path $target 'forecasts.json'
        $receiptOcr = Join-Path $root 'backend\.venv\receipt-ocr'
        $bundledOcr = Join-Path $receiptOcr 'tesseract.exe'
        if (-not $env:RECEIPT_TESSERACT -and (Test-Path -LiteralPath $bundledOcr)) {
            $env:RECEIPT_TESSERACT = $bundledOcr
            $env:RECEIPT_TESSDATA = Join-Path $receiptOcr 'tessdata'
        }
        & (Join-Path $PSScriptRoot 'dev.ps1') -DataDir $dataPath -BackendPort $BackendPort -FrontendPort $FrontendPort
        return
    }
    if ($LASTEXITCODE -ne 0) { throw 'Команда настройки владельца завершилась с ошибкой.' }
} finally {
    Pop-Location
}
