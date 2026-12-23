$ErrorActionPreference="Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
docker compose run --rm --no-deps api python tests/postgres_smoke.py
if ($LASTEXITCODE -ne 0) {throw "PostgreSQL smoke test failed. Keep ordering paused; inspect logs."}
