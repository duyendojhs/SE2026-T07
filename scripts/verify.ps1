<#
.SYNOPSIS
Unified local verification mirroring .github/workflows/ci.yml (fail-fast).
.DESCRIPTION
Usage: .\scripts\verify.ps1 [--backend] [--frontend] [--compose] [--all]
#>
$ErrorActionPreference = "Stop"

$RootDir = Resolve-Path (Join-Path $PSScriptRoot "..")
Push-Location $RootDir

$RunBackend = $false
$RunFrontend = $false
$RunCompose = $false

if ($args.Count -eq 0) {
    $RunBackend = $true
    $RunFrontend = $true
    $RunCompose = $true
} else {
    foreach ($arg in $args) {
        switch ($arg) {
            "--backend"  { $RunBackend = $true }
            "--frontend" { $RunFrontend = $true }
            "--compose"  { $RunCompose = $true }
            "--all"      { $RunBackend = $true; $RunFrontend = $true; $RunCompose = $true }
            { $_ -in "-h", "--help" } {
                Write-Host "Usage: .\scripts\verify.ps1 [--backend] [--frontend] [--compose] [--all]"
                Pop-Location
                exit 0
            }
            default {
                Write-Error "Unknown flag: $arg. Usage: .\scripts\verify.ps1 [--backend] [--frontend] [--compose] [--all]"
                Pop-Location
                exit 2
            }
        }
    }
}

function Invoke-Step([string]$Label, [scriptblock]$Action) {
    Write-Host "==> $Label"
    & $Action
    if ($LASTEXITCODE -ne 0) {
        throw "$Label failed with exit code $LASTEXITCODE"
    }
}

try {
    if ($RunBackend) {
        Push-Location (Join-Path $RootDir "backend")
        try {
            # shortcut: mirrors ci.yml (ruff format --check deferred pending style(backend) PR).
            Invoke-Step "Backend: ruff check" { ruff check . }
            Invoke-Step "Backend: mypy app" { mypy app }
            Invoke-Step "Backend: pytest" { pytest -q }
        } finally {
            Pop-Location
        }
    }

    if ($RunFrontend) {
        Push-Location (Join-Path $RootDir "frontend")
        try {
            Invoke-Step "Frontend: lint" { npm run lint }
            Invoke-Step "Frontend: typecheck" { npm run typecheck }
            Invoke-Step "Frontend: format:check" { npm run format:check }
            Invoke-Step "Frontend: test" { npm test }
            Invoke-Step "Frontend: build" { npm run build }
        } finally {
            Pop-Location
        }
    }

    if ($RunCompose) {
        Invoke-Step "Compose: verify_compose_env.py" { python scripts/ci/verify_compose_env.py }
    }

    Write-Host "All selected verification checks passed."
} finally {
    Pop-Location
}
