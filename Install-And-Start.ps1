param([string]$LegacyRoot="$HOME\Projects\DealBasketAdvanced\DealBasket")
$ErrorActionPreference="Stop"
Set-Location $PSScriptRoot
if (!(Get-Command docker -ErrorAction SilentlyContinue)) { throw "Install and start Docker Desktop first." }
docker info --format "{{.ServerVersion}}" | Out-Null
if ($LASTEXITCODE -ne 0) {throw "Docker Desktop is not running."}
function Compose {
    & docker compose @args
    if ($LASTEXITCODE -ne 0) {throw "Docker Compose failed. Inspect the output; no existing database was deleted."}
}
function New-RandomHex {
    $bytes=New-Object byte[] 32
    $rng=[Security.Cryptography.RandomNumberGenerator]::Create()
    try {$rng.GetBytes($bytes)} finally {$rng.Dispose()}
    return [BitConverter]::ToString($bytes).Replace("-","").ToLower()
}
function Read-Secret([string]$Prompt) {
    $s=Read-Host $Prompt -AsSecureString
    $ptr=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
    try {return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)}
    finally {[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)}
}
New-Item -ItemType Directory -Force migration-input,migration-work,backups | Out-Null
if (!(Test-Path ".env")) {
    $occupied=Get-NetTCPConnection -LocalPort 3011,8011 -State Listen -ErrorAction SilentlyContinue
    if ($occupied) {throw "Stop V12 frontend and backend with Ctrl+C before starting V13."}
    $maps=Read-Secret "Private replacement Google Maps server key (Enter to skip)"
    if ($maps -and $maps -notmatch '^[A-Za-z0-9_-]+$') {throw "Unexpected Maps key characters."}
    @(
        "DB_PASSWORD=$(New-RandomHex)"
        "REDIS_PASSWORD=$(New-RandomHex)"
        "DEALBASKET_SECRET=$(New-RandomHex)$(New-RandomHex)"
        "DEALBASKET_MAPS_KEY=$maps"
        "DEALBASKET_ENV=pilot"
    ) | Set-Content -Encoding ascii .env
    # Restrict local secrets to the current Windows user and SYSTEM.
    $who=[Security.Principal.WindowsIdentity]::GetCurrent().Name
    & icacls .env /inheritance:r /grant:r "${who}:(F)" "SYSTEM:(F)" | Out-Null
    if ($LASTEXITCODE -ne 0) {Write-Warning "Review .env file permissions before proceeding."}
    $maps=$null
}
$source=Join-Path $LegacyRoot "backend\data\dealbasket-launch.sqlite3"
if (!(Test-Path ".migration-complete")) {
    if (!(Test-Path "migration-input\source.sqlite3")) {
        if (Test-Path -LiteralPath $source) {
            $occupied=Get-NetTCPConnection -LocalPort 3011,8011 -State Listen -ErrorAction SilentlyContinue
            if ($occupied) {throw "Stop all older servers before taking the V12 snapshot."}
            $python=Join-Path $LegacyRoot "backend\.venv-dealbasket\Scripts\python.exe"
            if (!(Test-Path $python)) {$python="python"}
            # SQLite online backup captures any WAL contents; original file is read-only.
            & $python -c "import sqlite3,sys,pathlib; s=sqlite3.connect(pathlib.Path(sys.argv[1]).resolve().as_uri()+'?mode=ro',uri=True); d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close(); s.close()" $source "migration-input\source.sqlite3"
            if ($LASTEXITCODE -ne 0) {throw "V12 snapshot failed. Do not proceed; inspect migration-input."}
        } else {
            $answer=Read-Host "No V12 launch database found at $source. Type NEW to create a fresh database"
            if ($answer -cne "NEW") {throw "Cancelled. Supply the correct -LegacyRoot path."}
            "new database explicitly requested" | Set-Content .migration-complete
        }
    }
}
Compose up -d --wait db redis
Compose build api
if (!(Test-Path ".migration-complete")) {
    $stamp=Get-Date -Format "yyyyMMddHHmmss"
    Compose run --rm --no-deps api python -m app.migrate_v12 --source /migration/source.sqlite3 --backup "/migration-work/v12-$stamp.sqlite3"
    "V12 migration completed" | Set-Content .migration-complete
}
Compose up -d --wait api
$health=Invoke-RestMethod http://127.0.0.1:8011/api/health
$health | Format-List
if ($health.ui_version -ne "enterprise-v13" -or $health.database -ne "PostgreSQL/PostGIS") {throw "Unexpected backend. Check port conflicts."}
$create=Read-Host "Create new operator admin? Existing migrated admins can sign in (y/n)"
if ($create -eq "y") {
    $email=Read-Host "Admin email"
    Compose exec api python -m app.partner_admin admin --email $email
}
Start-Process "http://localhost:3011"
Write-Host "V13 local pilot running. Orders must be reviewed and activated by operator. Original V12 database preserved." -ForegroundColor Green
