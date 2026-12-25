# PostgreSQL sync ownership diagnostic procedure

Version 1.0 — 2026-12-25

This procedure runs the isolated synchronization ownership diagnostics in
`backend/tests/test_sync_ownership_postgres.py`. It uses a newly created local
PostgreSQL 16 container, a random database name in the `se_sync_qa_*` namespace,
synthetic tenant/repository rows, and independent SQLAlchemy sessions. It does
not use application production data or a remote database.

## Prerequisites

- Windows PowerShell 7 (or PowerShell 5.1 with Python 3.12 installed).
- Docker Engine available through the `desktop-linux` context.
- Python 3.12 and the backend development lock installed in the backend virtual
  environment (`backend/requirements-dev.lock`).
- A free loopback TCP port. The example reserves one automatically.

## Run

From the repository root, execute this block. Change only `$python` if the
backend virtual environment is stored elsewhere.

```powershell
$ErrorActionPreference = 'Stop'
$python = (Resolve-Path '.\backend\.venv\Scripts\python.exe').Path
$container = 'se-sync-ownership-qa-' + [guid]::NewGuid().ToString('N').Substring(0, 10)
$db = 'se_sync_qa_' + [guid]::NewGuid().ToString('N').Substring(0, 10)
$password = [guid]::NewGuid().ToString('N')
$listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
try { $listener.Start(); $port = $listener.LocalEndpoint.Port }
finally { $listener.Stop() }
$envNames = @('DATABASE_URL','SYNC_DIAGNOSTIC_DATABASE_URL','SESSION_SECRET','AUDIT_HMAC_SECRET','WITHDRAWAL_MARKER_HMAC_SECRET','WITHDRAWAL_MARKER_KEY_ID')
$savedEnv = @{}
foreach ($name in $envNames) { $savedEnv[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
$created = $false
try {
    docker --context desktop-linux run --detach --name $container --rm `
      --env POSTGRES_USER=qa_user --env "POSTGRES_PASSWORD=$password" --env "POSTGRES_DB=$db" `
      --publish "127.0.0.1:${port}:5432" postgres:16-alpine | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Docker could not start the isolated PostgreSQL container ($LASTEXITCODE)." }
    $created = $true
    $ready = $false
    for ($attempt = 0; $attempt -lt 45; $attempt++) {
        docker --context desktop-linux exec $container pg_isready -U qa_user -d $db *> $null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 2
    }
    if (-not $ready) { throw 'Disposable PostgreSQL did not become ready within 90 seconds.' }

    $env:DATABASE_URL = "postgresql+psycopg://qa_user:${password}@127.0.0.1:${port}/${db}"
    $env:SYNC_DIAGNOSTIC_DATABASE_URL = $env:DATABASE_URL
    $env:SESSION_SECRET = 'qa-session-' + [guid]::NewGuid().ToString('N') + '-synthetic-only'
    $env:AUDIT_HMAC_SECRET = 'qa-audit-' + [guid]::NewGuid().ToString('N') + '-synthetic-only'
    $env:WITHDRAWAL_MARKER_HMAC_SECRET = 'qa-marker-' + [guid]::NewGuid().ToString('N') + '-synthetic-only'
    $env:WITHDRAWAL_MARKER_KEY_ID = 'qa-v1'

    Push-Location '.\backend'
    try {
        & $python -m alembic -c alembic.ini upgrade head
        if ($LASTEXITCODE -ne 0) { throw "Alembic upgrade failed ($LASTEXITCODE)." }
        & $python -m alembic -c alembic.ini heads
        if ($LASTEXITCODE -ne 0) { throw "Alembic heads failed ($LASTEXITCODE)." }
        & $python -m pytest -q -rA tests/test_sync_ownership_postgres.py
        if ($LASTEXITCODE -ne 0) { throw "PostgreSQL diagnostic tests failed ($LASTEXITCODE)." }
    }
    finally { Pop-Location }
}
finally {
    foreach ($name in $envNames) {
        if ($null -eq $savedEnv[$name]) { Remove-Item "Env:$name" -ErrorAction SilentlyContinue }
        else { Set-Item "Env:$name" $savedEnv[$name] }
    }
    if ($created) {
        docker --context desktop-linux rm --force $container
        if ($LASTEXITCODE -ne 0) { Write-Warning "Could not remove QA-owned container $container; remove that exact container after inspection." }
    }
}
```

The diagnostic module parses and validates the connection URL before connecting:
it requires `postgresql+psycopg`, host `127.0.0.1`, and a database name matching
`se_sync_qa_*`. Invalid or non-disposable connection targets stop the test run.
The script creates no Docker volume or shared network. It removes only the
container name it generated.

## Interpreting results

The current implementation has known synchronization races. A test reports an
expected-defect `XFAIL` only after it observes that test's specific race
signature. Setup errors, barrier/event timeouts, unexpected statuses, and other
assertion failures remain failures. A corrected implementation should satisfy
the ordinary regression assertions and report those tests as passed; an
unexpected pass is not treated as failure.

The diagnostics are not a production fix. They intentionally pause service
execution at deterministic events and do not imply that a simulated or
database-only observation proves all distributed-process failure modes.
