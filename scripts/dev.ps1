param(
    [string]$BindHost = '127.0.0.1',
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 5173,
    [string]$RootPath = '',
    [string]$DataDir = '',
    [scriptblock]$SeedCommandRunner = $null,
    [scriptblock]$StackStarter = $null
)

$ErrorActionPreference = 'Stop'

function Assert-LoopbackHost {
    param(
        [Parameter(Mandatory = $true)][string]$HostValue
    )

    $trimmed = $HostValue.Trim()
    if ([string]::IsNullOrWhiteSpace($trimmed)) {
        throw 'Недопустимый BindHost: адрес не может быть пустым.'
    }
    if ($trimmed -ieq 'localhost') {
        return 'localhost'
    }
    $parsedIp = $null
    if ([System.Net.IPAddress]::TryParse($trimmed, [ref]$parsedIp)) {
        if ([System.Net.IPAddress]::IsLoopback($parsedIp)) {
            return $parsedIp.ToString()
        }
    }
    throw "Запрещённый BindHost '$HostValue': разрешены только локальные loopback-адреса (127.0.0.1, ::1, localhost)."
}

function Assert-ValidPorts {
    param(
        [Parameter(Mandatory = $true)][int]$Backend,
        [Parameter(Mandatory = $true)][int]$Frontend
    )

    if ($Backend -lt 1 -or $Backend -gt 65535) {
        throw "Недопустимый BackendPort: $Backend."
    }
    if ($Frontend -lt 1 -or $Frontend -gt 65535) {
        throw "Недопустимый FrontendPort: $Frontend."
    }
    if ($Backend -eq $Frontend) {
        throw "BackendPort и FrontendPort не должны совпадать ($Backend)."
    }
}

function Assert-PortAvailable {
    param(
        [Parameter(Mandatory = $true)][int]$Port
    )

    $listeners = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
    $busy = $listeners | Where-Object { $_.Port -eq $Port }
    if ($null -ne $busy) {
        throw "Порт $Port уже занят другим процессом. Освободите порт $Port и повторите запуск."
    }
}

function Start-ChildProcess {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string[]]$ArgumentList,
        [Parameter(Mandatory = $true)][string]$WorkingDirectory,
        [hashtable]$Environment = @{}
    )

    $psi = [System.Diagnostics.ProcessStartInfo]::new()
    $psi.FileName = $FilePath
    foreach ($arg in $ArgumentList) {
        [void]$psi.ArgumentList.Add($arg)
    }
    $psi.WorkingDirectory = $WorkingDirectory
    $psi.UseShellExecute = $false
    foreach ($entry in $Environment.GetEnumerator()) {
        $psi.Environment[$entry.Key] = [string]$entry.Value
    }

    $process = [System.Diagnostics.Process]::Start($psi)
    if ($null -eq $process) {
        throw "Не удалось запустить процесс: $FilePath"
    }
    return $process
}

function Stop-ManagedProcess {
    param(
        [System.Diagnostics.Process]$Process
    )

    if ($null -eq $Process) {
        return
    }
    try {
        if (-not $Process.HasExited) {
            $Process.Kill($true)
            [void]$Process.WaitForExit(5000)
        }
    } catch {
    } finally {
        $Process.Dispose()
    }
}

$normalizedHost = Assert-LoopbackHost -HostValue $BindHost
Assert-ValidPorts -Backend $BackendPort -Frontend $FrontendPort
$urlHost = if ($normalizedHost.Contains(':')) { "[$normalizedHost]" } else { $normalizedHost }
$ProjectRoot = if ([string]::IsNullOrWhiteSpace($RootPath)) { Split-Path -Parent $PSScriptRoot } else { $RootPath }

Push-Location $ProjectRoot
$backendProcess = $null
$frontendProcess = $null

try {
    if ($PSVersionTable.PSVersion.Major -lt 7) {
        throw "Обнаружен PowerShell $($PSVersionTable.PSVersion). Запускайте скрипт через PowerShell 7 (pwsh)."
    }

    $venvPython = Join-Path $ProjectRoot 'backend\.venv\Scripts\python.exe'
    $frontendModules = Join-Path $ProjectRoot 'frontend\node_modules'
    if (-not (Test-Path $venvPython) -or -not (Test-Path $frontendModules)) {
        throw 'Среда не подготовлена. Сначала выполните: pwsh -File .\scripts\bootstrap.ps1'
    }

    Assert-PortAvailable -Port $BackendPort
    Assert-PortAvailable -Port $FrontendPort

    $customData = -not [string]::IsNullOrWhiteSpace($DataDir)
    if ($customData) {
        $dataPath = (Resolve-Path -LiteralPath $DataDir).Path
    } else {
        $dataPath = Join-Path $ProjectRoot 'data'
    }
    $mediaPath = Join-Path $dataPath 'media'
    New-Item -ItemType Directory -Force -Path $mediaPath | Out-Null

    $backendDir = Join-Path $ProjectRoot 'backend'
    $frontendDir = Join-Path $ProjectRoot 'frontend'
    $seedMain = Join-Path $ProjectRoot 'backend\app\seed\dataset.py'
    $stateFile = Join-Path $dataPath 'demo-state.json'
    $backupFile = Join-Path $dataPath 'demo-state.backup.json'
    $datasetIndex = Join-Path $dataPath 'dataset-2.1.zip'
    $seedArgs = @('-m', 'app.seed.dataset')
    $usePostgresMetadata = $env:OPS_METADATA_RUNTIME -match '^(true|1|yes|on|y|t)$'
    $configPath = Join-Path $ProjectRoot '.env'
    $storageBackend = $env:STORAGE_BACKEND
    if ([string]::IsNullOrWhiteSpace($storageBackend) -and (Test-Path -LiteralPath $configPath)) {
        $storageSetting = Select-String -LiteralPath $configPath -CaseSensitive -Pattern '^\s*(?:export\s+)?STORAGE_BACKEND\s*=\s*(?<quote>[''"]?)(?<backend>postgres|json|auto)\k<quote>\s*(?:#.*)?$' | Select-Object -Last 1
        if ($null -ne $storageSetting) {
            $storageBackend = $storageSetting.Matches[0].Groups['backend'].Value
        }
    }
    $usePostgres = -not $customData -and $storageBackend -eq 'postgres'

    if ($usePostgresMetadata -and (-not (Test-Path $datasetIndex))) {
        throw 'Для режима PostgreSQL необходим индекс data/dataset-2.1.zip.'
    }

    if ($customData -and (-not (Test-Path -LiteralPath $stateFile) -or
            -not (Test-Path -LiteralPath $datasetIndex))) {
        throw 'В выбранном DATA_DIR нужны подготовленные снимок и индекс поставки.'
    }

    if (-not $customData -and -not $usePostgres -and -not $usePostgresMetadata -and (Test-Path $seedMain) -and
        (((Test-Path $stateFile) -and (Test-Path $datasetIndex)) -or
            ((-not (Test-Path $stateFile)) -and (-not (Test-Path $backupFile))))) {
        Write-Host '==> Проверка данных ОПС из поставки 2.1'
        if ($null -ne $SeedCommandRunner) {
            & $SeedCommandRunner $venvPython $seedArgs $backendDir
        } else {
            $previousPythonPath = $env:PYTHONPATH
            $env:PYTHONPATH = $backendDir
            try {
                & $venvPython @seedArgs
                if ($LASTEXITCODE -ne 0) {
                    throw "Ошибка подготовки данных ОПС (код $LASTEXITCODE)."
                }
            } finally {
                $env:PYTHONPATH = $previousPythonPath
            }
        }
    }

    $backendUrl = "http://${urlHost}:${BackendPort}"
    $frontendUrl = "http://${urlHost}:${FrontendPort}"
    $npmCmd = (Get-Command npm.cmd -ErrorAction Stop).Source

    $backendLaunch = @{
        FilePath = $venvPython
        ArgumentList = @('-m', 'uvicorn', 'app.main:app', '--host', $normalizedHost, '--port', "$BackendPort", '--workers', '1')
        WorkingDirectory = $ProjectRoot
        Environment = @{
            PYTHONPATH = $backendDir
            PYTHONUNBUFFERED = '1'
            BACKEND_HOST = $normalizedHost
            BACKEND_PORT = "$BackendPort"
            FRONTEND_ORIGIN = $frontendUrl
            DATASET_INDEX = $datasetIndex
        }
    }

    if ($customData) {
        $backendLaunch.Environment['STORAGE_BACKEND'] = 'json'
        $backendLaunch.Environment['DEMO_MODE'] = 'true'
        $backendLaunch.Environment['ZONT_MODE'] = 'demo'
        $backendLaunch.Environment['AUTH_DATABASE_DSN'] = ''
        $backendLaunch.Environment['OPS_DATABASE_DSN'] = ''
        $backendLaunch.Environment['DATA_DIR'] = $dataPath
        $backendLaunch.Environment['STATE_FILE'] = $stateFile
        $backendLaunch.Environment['MEDIA_DIR'] = $mediaPath
        $backendLaunch.Environment['TEST_DATA_DIR'] = $dataPath
    }
    if ($usePostgres) {
        $backendLaunch.Environment['DATASET_INDEX'] = ''
    }
    $frontendLaunch = @{
        FilePath = $npmCmd
        ArgumentList = @('run', 'dev', '--', '--host', $normalizedHost, '--port', "$FrontendPort", '--strictPort')
        WorkingDirectory = $frontendDir
        Environment = @{
            VITE_BACKEND_TARGET = $backendUrl
            VITE_FRONTEND_HOST = $normalizedHost
            VITE_FRONTEND_PORT = "$FrontendPort"
            VITE_DATASET_VERSION = '2.1'
            OPS_METADATA_DSN = ''
            AUTH_DATABASE_DSN = ''
            OPS_DATABASE_DSN = ''
        }
    }

    if ($null -ne $StackStarter) {
        & $StackStarter $backendLaunch $frontendLaunch
        return
    }

    Write-Host "==> Запуск backend на $backendUrl"
    $backendProcess = Start-ChildProcess @backendLaunch

    $healthUrl = "${backendUrl}/api/v1/health"
    $backendReady = $false
    for ($attempt = 0; $attempt -lt 240; $attempt++) {
        if ($backendProcess.HasExited) {
            throw "Процесс backend завершился преждевременно с кодом $($backendProcess.ExitCode)."
        }
        try {
            $health = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 1
            if ($health.status -eq 'ok') {
                $backendReady = $true
                break
            }
        } catch {
        }
        Start-Sleep -Milliseconds 250
    }

    if (-not $backendReady) {
        throw "Backend не ответил на $healthUrl за отведённое время."
    }

    Write-Host "==> Запуск frontend на $frontendUrl"
    $frontendProcess = Start-ChildProcess @frontendLaunch

    Write-Host ''
    Write-Host "Frontend: $frontendUrl"
    Write-Host "Health:   $healthUrl"
    Write-Host "OpenAPI:  ${backendUrl}/docs"
    Write-Host 'Для остановки обоих процессов нажмите Ctrl+C.'

    while ((-not $backendProcess.HasExited) -and (-not $frontendProcess.HasExited)) {
        Start-Sleep -Milliseconds 250
    }

    if ($backendProcess.HasExited) {
        throw "Процесс backend завершился с кодом $($backendProcess.ExitCode)."
    }
    if ($frontendProcess.HasExited) {
        throw "Процесс frontend завершился с кодом $($frontendProcess.ExitCode)."
    }
} finally {
    Stop-ManagedProcess -Process $frontendProcess
    Stop-ManagedProcess -Process $backendProcess
    Pop-Location
}
