$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot

function Invoke-CheckStep {
    param(
        [Parameter(Mandatory = $true)][string]$Label,
        [Parameter(Mandatory = $true)][scriptblock]$Command
    )

    Write-Host "==> $Label"
    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw "Проверка завершилась с ошибкой ($LASTEXITCODE): $Label"
    }
}

Push-Location $ProjectRoot
try {
    if ($PSVersionTable.PSVersion.Major -lt 7) {
        throw "Обнаружен PowerShell $($PSVersionTable.PSVersion). Запускайте скрипт через PowerShell 7 (pwsh)."
    }

    $venvPython = Join-Path $ProjectRoot 'backend\.venv\Scripts\python.exe'
    if (-not (Test-Path $venvPython)) {
        throw 'Не найден backend\.venv. Сначала выполните: pwsh -File .\scripts\bootstrap.ps1'
    }

    Invoke-CheckStep -Label 'Ruff check backend' -Command {
        & $venvPython -m ruff check backend
    }
    Invoke-CheckStep -Label 'Pytest suite' -Command {
        & $venvPython -m pytest -c backend\pyproject.toml backend\tests -q
    }
    Invoke-CheckStep -Label 'PowerShell dev.ps1 regression tests' -Command {
        pwsh -NoProfile -File (Join-Path $ProjectRoot 'tests\scripts\test_dev_script.ps1')
    }
    Invoke-CheckStep -Label 'Frontend OpenAPI types check' -Command {
        npm --prefix frontend run api:check
    }
    Invoke-CheckStep -Label 'Frontend TypeScript check' -Command {
        npm --prefix frontend run typecheck
    }
    Invoke-CheckStep -Label 'Frontend TypeScript regression check' -Command {
        pwsh -NoProfile -File (Join-Path $ProjectRoot 'tests\scripts\test_typecheck.ps1')
    }
    Invoke-CheckStep -Label 'Frontend ESLint' -Command {
        npm --prefix frontend run lint
    }
    Invoke-CheckStep -Label 'Frontend Vitest' -Command {
        npm --prefix frontend run test -- --run
    }
    Invoke-CheckStep -Label 'Frontend Vite build' -Command {
        npm --prefix frontend run build
    }

    Write-Host 'Все проверки check.ps1 выполнены успешно.'
} finally {
    Pop-Location
}
