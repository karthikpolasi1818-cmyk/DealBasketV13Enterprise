param([int]$Port=3011, [string]$ApiUrl="http://127.0.0.1:8011")
$ErrorActionPreference = "Stop"
Set-Location (Join-Path (Split-Path -Parent $PSScriptRoot) "web")
if (!(Get-Command npm -ErrorAction SilentlyContinue)) { throw "Install Node.js LTS and reopen PowerShell." }
& npm.cmd install
if ($LASTEXITCODE -ne 0) { throw "Frontend dependency installation failed." }
$env:NEXT_PUBLIC_API_URL = $ApiUrl
& npm.cmd run dev -- --port $Port
