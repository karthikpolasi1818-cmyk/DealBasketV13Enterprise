param([int]$Port = 8010)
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
if (!$env:DEALBASKET_ORIGINS) { $env:DEALBASKET_ORIGINS = "http://localhost:3010,http://127.0.0.1:3010,http://localhost:3000,http://127.0.0.1:3000" }
$secretPath = ".\backend\.local-secret"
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
