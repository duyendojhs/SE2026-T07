# PostgreSQL sync ownership diagnostic procedure

Version 1.1 — 2026-12-25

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
it requires `postgresql+psycopg`, host `127.0.0.1`, a database name matching
`se_sync_qa_*`, and no URL query parameters. Query parameters are rejected
because psycopg options such as `host`, `hostaddr`, or `dbname` could override
the parsed loopback/database values. Invalid or non-disposable targets stop the test run.
The script creates no Docker volume or shared network. It removes only the
container name it generated.

## Interpreting results

The first three tests use the real `BackfillService`. Synthetic clients pause
the run at pagination/recomputation boundaries, while independent sessions
observe the persisted repository state. The simultaneous-acquisition test
signals when the second request reaches its repository read before it releases
the first run; it does not replace the service with a test double.

The live-run timeout test distinguishes an actual held run from an interrupted
row: the old run commits its first synthetic page, then waits at a deterministic
barrier while another session observes the aged `sync_started_at`. A second
request may be rejected, or may take over only if the old run is fenced. When
takeover occurs, the old run is forced to report a synthetic recomputation error
after release, and the test requires the newer terminal state to remain `ready`.
The separate interrupted-run test covers a `syncing` row with no live run.

The three known-defect tests use `pytest.mark.xfail(strict=True,
raises=ExpectedSyncDefect)` with specific reasons. Only the test's explicit,
verified defect signature raises `ExpectedSyncDefect`; setup assertions, event
timeouts, and other exceptions remain ordinary failures. When the production
correction makes a test satisfy its safe assertions, strict XPASS makes the
command fail until the corresponding XFAIL marker and defect-signature branch
are removed. After marker removal, a future regression fails normally.

These diagnostics are not a production fix. A run can establish the particular
barrier-controlled PostgreSQL behavior above; it does not establish every
distributed-process failure mode or prove that a proposed production design is
safe without the implementation's own fencing/ownership tests.
