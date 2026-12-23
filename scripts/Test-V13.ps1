$ErrorActionPreference="Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
$h=Invoke-RestMethod http://127.0.0.1:8011/api/health
$r=Invoke-RestMethod http://127.0.0.1:8011/api/ready
if ($h.ui_version -ne "enterprise-v13" -or $h.database -ne "PostgreSQL/PostGIS" -or !$r.ready -or !$r.redis) {throw "V13 dependencies not ready."}
docker compose exec -T db psql -U dealbasket -d dealbasket -c "SELECT PostGIS_Version(); SELECT count(*) AS migration_receipts FROM migration_receipts;"
if ($LASTEXITCODE -ne 0) {throw "PostGIS check failed."}
$h | Format-List
$r | Format-List
