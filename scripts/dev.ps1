param(
    [string]$BindHost = '127.0.0.1',
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 5173,
    [string]$RootPath = '',
    [scriptblock]$SeedCommandRunner = $null,
    [scriptblock]$StackStarter = $null,
    [switch]$UsePreparedState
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

    if (-not $UsePreparedState) {
        New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot 'data\media') | Out-Null
    }

    $backendDir = Join-Path $ProjectRoot 'backend'
    $frontendDir = Join-Path $ProjectRoot 'frontend'
    $seedMain = Join-Path $ProjectRoot 'backend\app\seed\__main__.py'
    $stateFile = Join-Path $ProjectRoot 'data\demo-state.json'
    $backupFile = Join-Path $ProjectRoot 'data\demo-state.backup.json'
    $seedArgs = @('-m', 'app.seed', '--seed', '20261125', '--as-of', '2026-11-25T09:00:00Z')

    if ($UsePreparedState) {
        if (-not $env:STATE_FILE -or -not (Test-Path -LiteralPath $env:STATE_FILE)) {
            throw 'The prepared backend snapshot is unavailable.'
        }
    } elseif (Test-Path $seedMain) {
        if ((-not (Test-Path $stateFile)) -and (-not (Test-Path $backupFile))) {
            Write-Host '==> Первичная генерация синтетических данных (seed)'
            if ($null -ne $SeedCommandRunner) {
                & $SeedCommandRunner $venvPython $seedArgs $backendDir
            } else {
                $previousPythonPath = $env:PYTHONPATH
                $env:PYTHONPATH = $backendDir
                try {
                    & $venvPython @seedArgs
                    if ($LASTEXITCODE -ne 0) {
                        throw "Ошибка генерации демонстрационных данных (код $LASTEXITCODE)."
                    }
                } finally {
                    $env:PYTHONPATH = $previousPythonPath
                }
            }
        }
    } else {
        Write-Host 'Модуль seed (BE-01) ещё не добавлен: backend запускается в режиме health-only.'
    }

    $backendUrl = "http://${urlHost}:${BackendPort}"
    $frontendUrl = "http://${urlHost}:${FrontendPort}"
    $node = (Get-Command node -ErrorAction Stop).Source
    $vite = Join-Path $frontendModules 'vite/bin/vite.js'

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
        }
    }

    $frontendLaunch = @{
        FilePath = $node
        ArgumentList = @($vite, '--host', $normalizedHost, '--port', "$FrontendPort", '--strictPort')
        WorkingDirectory = $frontendDir
        Environment = @{
            VITE_BACKEND_TARGET = $backendUrl
            VITE_FRONTEND_HOST = $normalizedHost
            VITE_FRONTEND_PORT = "$FrontendPort"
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
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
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
