param([int]$Port = 8011, [ValidateSet("real","demo")][string]$Mode = "real", [switch]$Launch)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
$path = ".\backend\.venv-dealbasket\Scripts\python.exe"
if (!(Test-Path $path)) {
    if (Get-Command python -ErrorAction SilentlyContinue) { python -m venv .\backend\.venv-dealbasket }
    elseif (Get-Command py -ErrorAction SilentlyContinue) { py -3.12 -m venv .\backend\.venv-dealbasket }
    else { throw "Python is missing. Install Python 3.12 and reopen PowerShell." }
    if ($LASTEXITCODE -ne 0) { throw "Virtual environment creation failed." }
}
$python = (Resolve-Path $path).Path
& $python -m ensurepip --upgrade
if ($LASTEXITCODE -ne 0) { throw "pip setup failed." }
& $python -m pip install -r .\backend\requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Backend dependency installation failed." }
$env:DEALBASKET_ENV = "development"
$env:DEALBASKET_STORE_MODE = $Mode
$env:DEALBASKET_LAUNCH = if ($Launch) {"1"} else {"0"}
if ($Launch) { $env:DEALBASKET_LIVE_ONLY = "1" }
if ($Launch -and $Mode -ne "real") {throw "Launch requires real mode."}
$env:DEALBASKET_CATALOG = "full"
if ($Mode -eq "real") {
    $dbName=if ($Launch) {"dealbasket-launch.sqlite3"} else {"dealbasket-real.sqlite3"}
    $env:DEALBASKET_DB = Join-Path (Get-Location).Path ("backend\data\"+$dbName)
    if (!$env:DEALBASKET_MAPS_KEY) { Write-Warning "No Google Maps key. Partner catalog still works; live map discovery is disabled." }
} else { $env:DEALBASKET_DB = Join-Path (Get-Location).Path "backend\data\dealbasket.sqlite3" }
if (!$env:DEALBASKET_ORIGINS) { $env:DEALBASKET_ORIGINS = "http://localhost:3011,http://127.0.0.1:3011,http://localhost:3010,http://127.0.0.1:3010,http://localhost:3000,http://127.0.0.1:3000" }
$secretPath = if ($Launch) { ".\backend\.launch-secret" } elseif ($Mode -eq "real") { ".\backend\.real-secret" } else { ".\backend\.local-secret" }
if (!$env:DEALBASKET_SECRET) {
    if (!(Test-Path $secretPath)) {
        $bytes = New-Object byte[] 48
        $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
        $rng.GetBytes($bytes); $rng.Dispose()
        [Convert]::ToBase64String($bytes) | Set-Content $secretPath
    }
    $env:DEALBASKET_SECRET = (Get-Content $secretPath -Raw).Trim()
}
Set-Location .\backend
Write-Host "DealBasket backend: http://127.0.0.1:$Port" -ForegroundColor Green
& $python -m uvicorn app.main:app --host 127.0.0.1 --port $Port
