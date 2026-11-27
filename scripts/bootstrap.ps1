param(
    [switch]$WithBrowsers
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot

function Invoke-CheckedCommand {
    param(
        [Parameter(Mandatory = $true)][string]$Label,
        [Parameter(Mandatory = $true)][scriptblock]$Command
    )

    Write-Host "==> $Label"
    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw "Команда завершилась с ошибкой ($LASTEXITCODE): $Label"
    }
}

function Resolve-Python312 {
    $pyCmd = Get-Command py -ErrorAction SilentlyContinue
    if ($null -ne $pyCmd) {
        $resolved = & py -3.12 -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace($resolved)) {
            return $resolved.Trim()
        }
    }

    foreach ($candidate in @('python3.12', 'python')) {
        $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
        if ($null -ne $cmd) {
            $ver = & $cmd.Source -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
            if ($LASTEXITCODE -eq 0 -and $ver.Trim() -eq '3.12') {
                return $cmd.Source
            }
        }
    }

    throw 'Python 3.12 не найден. Установите Python 3.12 (например: py install 3.12) и повторите запуск.'
}

function Assert-NodeRuntime {
    $nodeCmd = Get-Command node -ErrorAction SilentlyContinue
    $npmCmd = Get-Command npm -ErrorAction SilentlyContinue
    if ($null -eq $nodeCmd -or $null -eq $npmCmd) {
        throw 'Требуются Node.js (>= 20.19, рекомендуется 24.x) и npm.'
    }

    $nodeVersionRaw = (& node -p "process.versions.node").Trim()
    $nodeVersion = [version]$nodeVersionRaw
    if ($nodeVersion.Major -ne 24) {
        throw "Обнаружен Node.js $nodeVersionRaw. Требуется Node.js 24.x."
    }
}

Push-Location $ProjectRoot
try {
    if ($PSVersionTable.PSVersion.Major -lt 7) {
        throw "Обнаружен PowerShell $($PSVersionTable.PSVersion). Запускайте скрипт через PowerShell 7 (pwsh)."
    }

    $python312 = Resolve-Python312
    Assert-NodeRuntime

    $venvDir = Join-Path $ProjectRoot 'backend\.venv'
    $venvPython = Join-Path $venvDir 'Scripts\python.exe'
    $recreateVenv = $false

    if (Test-Path $venvPython) {
        $venvVer = (& $venvPython -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null)
        if ($LASTEXITCODE -ne 0 -or $venvVer.Trim() -ne '3.12') {
            $recreateVenv = $true
        }
    } else {
        $recreateVenv = $true
    }

    if ($recreateVenv) {
        if (Test-Path $venvDir) {
            Remove-Item -Recurse -Force $venvDir
        }
        Invoke-CheckedCommand -Label 'Создание виртуального окружения Python 3.12' -Command {
            & $python312 -m venv $venvDir
        }
    }

    $requirementsLock = Join-Path $ProjectRoot 'backend\requirements.lock'
    if (-not (Test-Path $requirementsLock)) {
        throw 'Не найден файл фиксации зависимостей backend\requirements.lock.'
    }

    Invoke-CheckedCommand -Label 'Установка зависимостей backend по backend\requirements.lock' -Command {
        & $venvPython -m pip install --no-deps -r $requirementsLock
    }

    Invoke-CheckedCommand -Label 'Установка зависимостей ML' -Command {
        & $venvPython -m pip install -c $requirementsLock lightgbm==4.6.0 numpy==2.2.6 pandas==2.2.3 scikit-learn==1.6.1 scipy==1.15.3
    }

    $rootLock = Join-Path $ProjectRoot 'package-lock.json'
    if (-not (Test-Path $rootLock)) {
        throw 'Не найден файл фиксации зависимостей package-lock.json.'
    }
    Invoke-CheckedCommand -Label 'Установка корневых npm-скриптов по package-lock.json' -Command {
        npm ci
    }

    $frontendLock = Join-Path $ProjectRoot 'frontend\package-lock.json'
    if (-not (Test-Path $frontendLock)) {
        throw 'Не найден файл фиксации зависимостей frontend\package-lock.json.'
    }
    Invoke-CheckedCommand -Label 'Установка зависимостей frontend по frontend\package-lock.json' -Command {
        npm --prefix frontend ci
    }

    if ($WithBrowsers) {
        Invoke-CheckedCommand -Label 'Установка браузера Chromium для Playwright' -Command {
            npm --prefix frontend exec playwright install chromium
        }
    }

    New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot 'data\media') | Out-Null

    $envFile = Join-Path $ProjectRoot '.env'
    $envExample = Join-Path $ProjectRoot '.env.example'
    if (-not (Test-Path $envFile) -and (Test-Path $envExample)) {
        Copy-Item $envExample $envFile
    }

    Write-Host 'Инициализация окружения завершена успешно.'
} finally {
    Pop-Location
}
