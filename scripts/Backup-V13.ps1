$ErrorActionPreference="Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
New-Item -ItemType Directory -Force backups|Out-Null
$stamp=Get-Date -Format yyyyMMdd-HHmmss
# Use a binary dump in container, then docker cp; avoid PowerShell binary redirection.
docker compose exec -T db pg_dump -U dealbasket -Fc -f /tmp/dealbasket.dump dealbasket
if ($LASTEXITCODE -ne 0) {throw "Database dump failed."}
docker compose cp db:/tmp/dealbasket.dump "backups/dealbasket-$stamp.dump"
if ($LASTEXITCODE -ne 0) {throw "Backup copy failed."}
docker compose exec -T db rm -f /tmp/dealbasket.dump
Write-Host "Backup saved. Encrypt/store off-device and test restore separately."
