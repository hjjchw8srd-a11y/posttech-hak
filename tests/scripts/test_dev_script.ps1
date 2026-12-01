$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot | Split-Path -Parent
$DevScript = Join-Path $ProjectRoot 'scripts\dev.ps1'

function Assert-True {
    param(
        [Parameter(Mandatory = $true)][bool]$Condition,
        [Parameter(Mandatory = $true)][string]$Message
    )

    if (-not $Condition) {
        throw "Проверка не пройдена: $Message"
    }
}

function New-TempWorkspace {
    $tempRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("postcode-dev-test-" + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Force -Path (Join-Path $tempRoot 'backend\.venv\Scripts') | Out-Null
    New-Item -ItemType Directory -Force -Path (Join-Path $tempRoot 'backend\app\seed') | Out-Null
    New-Item -ItemType Directory -Force -Path (Join-Path $tempRoot 'frontend\node_modules') | Out-Null
    New-Item -ItemType Directory -Force -Path (Join-Path $tempRoot 'data\media') | Out-Null
    New-Item -ItemType File -Force -Path (Join-Path $tempRoot 'backend\.venv\Scripts\python.exe') | Out-Null
    return $tempRoot
}

$script:launcherCalled = $false
foreach ($badHost in @('0.0.0.0', '::', '192.168.1.10', 'evil.example', ' ')) {
    $threw = $false
    try {
        & $DevScript -BindHost $badHost -StackStarter {
            param($b, $f)
            $script:launcherCalled = $true
        }
    } catch {
        $threw = $true
    }
    Assert-True -Condition $threw -Message "Недопустимый BindHost '$badHost' должен быть отклонён."
    Assert-True -Condition (-not $script:launcherCalled) -Message "Launcher не должен вызываться при '$badHost'."
}

$tempWorkspace = New-TempWorkspace
$previousMetadataMode = $env:OPS_METADATA_RUNTIME
$previousStorageBackend = $env:STORAGE_BACKEND
try {
    $env:OPS_METADATA_RUNTIME = 'false'
    $env:STORAGE_BACKEND = $null
    $seedMain = Join-Path $tempWorkspace 'backend\app\seed\dataset.py'
    Set-Content -Path $seedMain -Value '' -Encoding utf8

    $capturedSeedCalls = [System.Collections.Generic.List[object]]::new()
    $capturedStackCalls = [System.Collections.Generic.List[object]]::new()

    & $DevScript `
        -BindHost 'localhost' `
        -BackendPort 18080 `
        -FrontendPort 15173 `
        -RootPath $tempWorkspace `
        -SeedCommandRunner {
            param($exe, $seedArgs, $backendDir)
            $capturedSeedCalls.Add(@{ Exe = $exe; Args = $seedArgs; BackendDir = $backendDir })
        } `
        -StackStarter {
            param($backendLaunch, $frontendLaunch)
            $capturedStackCalls.Add(@{ Backend = $backendLaunch; Frontend = $frontendLaunch })
        }

    Assert-True -Condition ($capturedSeedCalls.Count -eq 1) -Message 'Seed должен запускаться один раз при отсутствии snapshot и backup.'
    $actualArgs = $capturedSeedCalls[0].Args -join ' '
    Assert-True -Condition ($actualArgs -eq '-m app.seed.dataset') -Message "Неверная команда seed: $actualArgs"

    Assert-True -Condition ($capturedStackCalls.Count -eq 1) -Message 'StackStarter должен быть вызван один раз.'
    $backendEnv = $capturedStackCalls[0].Backend.Environment
    $frontendEnv = $capturedStackCalls[0].Frontend.Environment
    Assert-True -Condition ($backendEnv.FRONTEND_ORIGIN -eq 'http://localhost:15173') -Message 'FRONTEND_ORIGIN должен совпадать с портом frontend.'
    Assert-True -Condition ($frontendEnv.VITE_BACKEND_TARGET -eq 'http://localhost:18080') -Message 'VITE_BACKEND_TARGET должен совпадать с портом backend.'

    Set-Content -Path (Join-Path $tempWorkspace 'data\demo-state.backup.json') -Value '{}' -Encoding utf8
    $capturedSeedCalls.Clear()
    & $DevScript `
        -BackendPort 18080 `
        -FrontendPort 15173 `
        -RootPath $tempWorkspace `
        -SeedCommandRunner {
            param($exe, $seedArgs, $backendDir)
            $capturedSeedCalls.Add($seedArgs)
        } `
        -StackStarter {
            param($backendLaunch, $frontendLaunch)
        }
    Assert-True -Condition ($capturedSeedCalls.Count -eq 0) -Message 'Seed не должен запускаться при наличии demo-state.backup.json.'

    Remove-Item (Join-Path $tempWorkspace 'data\demo-state.backup.json')
    Set-Content -Path (Join-Path $tempWorkspace 'data\demo-state.json') -Value '{corrupted' -Encoding utf8
    $capturedSeedCalls.Clear()
    & $DevScript `
        -BackendPort 18080 `
        -FrontendPort 15173 `
        -RootPath $tempWorkspace `
        -SeedCommandRunner {
            param($exe, $seedArgs, $backendDir)
            $capturedSeedCalls.Add($seedArgs)
        } `
        -StackStarter {
            param($backendLaunch, $frontendLaunch)
        }
    Assert-True -Condition ($capturedSeedCalls.Count -eq 0) -Message 'Seed не должен перезаписывать существующий (включая повреждённый) demo-state.json.'

    Remove-Item -LiteralPath (Join-Path $tempWorkspace 'data\demo-state.json')
    New-Item -ItemType File -Path (Join-Path $tempWorkspace 'data\dataset-2.1.zip') | Out-Null
    $env:OPS_METADATA_RUNTIME = 'true'
    & $DevScript -BackendPort 18080 -FrontendPort 15173 -RootPath $tempWorkspace -SeedCommandRunner {
        throw 'Неожиданный запуск seed в режиме PostgreSQL.'
    } -StackStarter {
        param($backendLaunch, $frontendLaunch)
        Assert-True -Condition ($frontendLaunch.Environment.OPS_METADATA_DSN -eq '') -Message 'DSN передаётся только серверу.'
    }
    $env:OPS_METADATA_RUNTIME = 'false'
    foreach ($setting in @('STORAGE_BACKEND=postgres', 'STORAGE_BACKEND="postgres"', "STORAGE_BACKEND='postgres'", ' STORAGE_BACKEND = postgres # local')) {
        Set-Content -LiteralPath (Join-Path $tempWorkspace '.env') -Value $setting -Encoding utf8
        $capturedSeedCalls.Clear()
        & $DevScript -BackendPort 18080 -FrontendPort 15173 -RootPath $tempWorkspace -SeedCommandRunner {
            param($exe, $seedArgs, $backendDir)
            $capturedSeedCalls.Add($seedArgs)
        } -StackStarter {
            param($backendLaunch, $frontendLaunch)
        }
        Assert-True -Condition ($capturedSeedCalls.Count -eq 0) -Message "PostgreSQL не должен запускать seed при настройке '$setting'."
    }
    Set-Content -LiteralPath (Join-Path $tempWorkspace '.env') -Value 'STORAGE_BACKEND=postgres' -Encoding utf8
    $env:STORAGE_BACKEND = 'json'
    $capturedSeedCalls.Clear()
    & $DevScript -BackendPort 18080 -FrontendPort 15173 -RootPath $tempWorkspace -SeedCommandRunner {
        param($exe, $seedArgs, $backendDir)
        $capturedSeedCalls.Add($seedArgs)
    } -StackStarter {
        param($backendLaunch, $frontendLaunch)
    }
    Assert-True -Condition ($capturedSeedCalls.Count -eq 1) -Message 'Переменная STORAGE_BACKEND=json должна иметь приоритет над .env.'
    Set-Content -LiteralPath (Join-Path $tempWorkspace '.env') -Value 'STORAGE_BACKEND=json' -Encoding utf8
    $env:STORAGE_BACKEND = 'postgres'
    $capturedSeedCalls.Clear()
    & $DevScript -BackendPort 18080 -FrontendPort 15173 -RootPath $tempWorkspace -SeedCommandRunner {
        param($exe, $seedArgs, $backendDir)
        $capturedSeedCalls.Add($seedArgs)
    } -StackStarter {
        param($backendLaunch, $frontendLaunch)
    }
    Assert-True -Condition ($capturedSeedCalls.Count -eq 0) -Message 'Переменная STORAGE_BACKEND=postgres должна иметь приоритет над .env.'
} finally {
    $env:OPS_METADATA_RUNTIME = $previousMetadataMode
    $env:STORAGE_BACKEND = $previousStorageBackend
    $resolvedWorkspace = (Resolve-Path -LiteralPath $tempWorkspace).Path
    $tempBase = [System.IO.Path]::GetFullPath([System.IO.Path]::GetTempPath()).TrimEnd('\', '/')
    if ($resolvedWorkspace.StartsWith($tempBase + [System.IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase) -and
        (Split-Path -Leaf $resolvedWorkspace) -like 'postcode-dev-test-*') {
        Remove-Item -Recurse -Force -LiteralPath $resolvedWorkspace
    }
}

Write-Host 'Все regression-проверки scripts/dev.ps1 пройдены.'
