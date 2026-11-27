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
try {
    $before = Join-Path $tempWorkspace 'data/demo-state.json'
    Set-Content -LiteralPath $before -Value 'legacy fixture must be ignored'
    $hash = (Get-FileHash -LiteralPath $before).Hash
    $prepares = [System.Collections.Generic.List[object]]::new()
    $launches = [System.Collections.Generic.List[object]]::new()
    & $DevScript -BindHost 'localhost' -BackendPort 18080 -FrontendPort 15173 -RootPath $tempWorkspace `
        -PrepareCommandRunner { param($exe, $prepareArgs, $dir) $prepares.Add($prepareArgs) } `
        -StackStarter { param($backend, $frontend) $launches.Add(@($backend, $frontend)) }
    Assert-True ($prepares.Count -eq 1 -and $launches.Count -eq 1) 'Expected one prepare and launch.'
    $arguments = $prepares[0] -join ' '
    Assert-True ($arguments -match 'app.forecasts.+prepare-primary.+data/synthetic/heat-operations-demo.zip') 'Expected source archive preparation.'
    Assert-True ($launches[0][0].Environment.STATE_FILE -like "*.app-data*demo-state.json") 'Expected an isolated primary path.'
    Assert-True ($launches[0][0].Environment.FRONTEND_ORIGIN -eq 'http://localhost:15173') 'Unexpected frontend origin.'
    Assert-True ($launches[0][1].Environment.VITE_BACKEND_TARGET -eq 'http://localhost:18080') 'Unexpected proxy target.'
    Assert-True ((Get-FileHash -LiteralPath $before).Hash -eq $hash) 'Existing legacy snapshot was changed.'
    & $DevScript -PrepareOnly -RootPath $tempWorkspace `
        -PrepareCommandRunner { param($exe, $prepareArgs, $dir) $prepares.Add($prepareArgs) } `
        -StackStarter { throw 'PrepareOnly must never launch services.' }
    Assert-True ($prepares.Count -eq 2) 'PrepareOnly did not prepare source data.'
} finally {
    $expected = [IO.Path]::GetFullPath([IO.Path]::GetTempPath())
    $resolved = (Resolve-Path -LiteralPath $tempWorkspace).Path
    if ((Split-Path -Parent $resolved) -ne $expected.TrimEnd([IO.Path]::DirectorySeparatorChar) -or
        (Split-Path -Leaf $resolved) -notmatch '^postcode-dev-test-[0-9a-f]{32}$') {
        throw "Unexpected temporary workspace: $resolved"
    }
    Remove-Item -LiteralPath $resolved -Recurse -Force
}

Write-Host 'Launcher regression passed.'
