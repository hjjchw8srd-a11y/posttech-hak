$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot | Split-Path -Parent
$FrontendDir = Join-Path $ProjectRoot 'frontend'
$TempDir = Join-Path ([System.IO.Path]::GetTempPath()) ("postcode-typecheck-test-" + [guid]::NewGuid().ToString('N'))

try {
    New-Item -ItemType Directory -Force -Path $TempDir | Out-Null
    foreach ($file in @(
        'package.json',
        'tsconfig.json',
        'tsconfig.app.json',
        'tsconfig.node.json',
        'vite.config.ts',
        'vitest.config.ts',
        'playwright.config.ts',
        'eslint.config.js'
    )) {
        Copy-Item (Join-Path $FrontendDir $file) (Join-Path $TempDir $file)
    }
    Copy-Item -Recurse (Join-Path $FrontendDir 'src') (Join-Path $TempDir 'src')
    New-Item -ItemType Junction -Path (Join-Path $TempDir 'node_modules') -Target (Join-Path $FrontendDir 'node_modules') | Out-Null

    Push-Location $TempDir
    try {
        $appFiles = & (Join-Path $TempDir 'node_modules\.bin\tsc.cmd') -p tsconfig.app.json --noEmit --listFiles
        if ($LASTEXITCODE -ne 0) {
            throw 'Чистая проверка tsconfig.app.json завершилась с ошибкой.'
        }
        $nodeFiles = & (Join-Path $TempDir 'node_modules\.bin\tsc.cmd') -p tsconfig.node.json --noEmit --listFiles
        if ($LASTEXITCODE -ne 0) {
            throw 'Чистая проверка tsconfig.node.json завершилась с ошибкой.'
        }

        $hasBootstrap = ($appFiles | Where-Object { $_ -like '*bootstrap.tsx' }).Count -gt 0
        $hasViteConfig = ($nodeFiles | Where-Object { $_ -like '*vite.config.ts' }).Count -gt 0
        if (-not $hasBootstrap -or -not $hasViteConfig) {
            throw 'typecheck не включает ожидаемые исходные файлы проектов.'
        }

        Set-Content -Path (Join-Path $TempDir 'src\temp_type_error_fixture.ts') -Value 'export const brokenCount: number = "invalid";' -Encoding utf8
        $null = npm run typecheck 2>&1
        if ($LASTEXITCODE -eq 0) {
            throw 'npm run typecheck не обнаружил намеренную ошибку типов в src/.'
        }
    } finally {
        Pop-Location
    }
} finally {
    if (Test-Path $TempDir) {
        $junction = Join-Path $TempDir 'node_modules'
        if (Test-Path $junction) {
            cmd /c rmdir "$junction" | Out-Null
        }
        Remove-Item -Recurse -Force $TempDir
    }
}

Write-Host 'Regression-проверка typecheck (R3) пройдена успешно.'
