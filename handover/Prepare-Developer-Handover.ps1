[CmdletBinding()]
param([string]$ReleaseOrigin='')
$ErrorActionPreference='Stop'
$stamp=(Get-Date -Format yyyyMMdd-HHmmss)+'-'+[guid]::NewGuid().ToString('N').Substring(0,8)
$stage=Join-Path $HOME "Projects\DealBasketV25-Handover-$stamp"
$report=Join-Path $HOME "Downloads\DealBasketV25-Checks-$stamp.txt"
$qaProject='dealbasket-v25-qa-'+[guid]::NewGuid().ToString('N').Substring(0,12)
$results=[ordered]@{}
$initial=Get-Location
function Native([scriptblock]$Action) {
    & $Action
    if($LASTEXITCODE -ne 0){throw "Native command failed: $LASTEXITCODE"}
}
function Check([string]$Name,[scriptblock]$Action) {
    Write-Host "=== $Name ===" -ForegroundColor Cyan
    try { & $Action; $results[$Name]='PASSED'; Write-Host "$Name PASSED" -ForegroundColor Green }
    catch { $results[$Name]='FAILED / BLOCKED'; Write-Warning "$Name : $($_.Exception.Message)" }
}
if(!(Test-Path -LiteralPath (Join-Path $PSScriptRoot 'source\Dockerfile'))){throw 'Invalid source package.'}
New-Item -ItemType Directory -Path $stage -ErrorAction Stop | Out-Null
robocopy (Join-Path $PSScriptRoot 'source') $stage /E /XJ /R:1 /W:1 /NFL /NDL /NJH /NJS /NP
if($LASTEXITCODE -ge 8){throw 'Source copy failed.'}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'HANDOVER.md') -Destination $stage
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'backend-tests.txt') -Destination $stage
try {
    Set-Location $stage
    $qa=Join-Path $stage 'compose.v24-qa.yaml'
    $env:DB_QA_PASSWORD=[guid]::NewGuid().ToString('N')
    $env:DB_QA_SECRET=[guid]::NewGuid().ToString('N')+[guid]::NewGuid().ToString('N')
    try {
        Check 'Backend image and isolated regression suite' {
            Native { docker compose -p $qaProject -f $qa build api }
            Native { docker compose -p $qaProject -f $qa run --rm --no-deps api python -m tests.run_v17_suite }
        }
        Check 'Disposable PostgreSQL/PostGIS migration, Redis, restore' {
            Native { docker compose -p $qaProject -f $qa up -d --wait db redis }
            Native { docker compose -p $qaProject -f $qa run --rm --no-deps api python -m tests.v24_postgres_qa }
            Native { docker compose -p $qaProject -f $qa exec -T db sh /qa/restore.sh }
        }
    } finally {
        if($qaProject -match '^dealbasket-v25-qa-[a-f0-9]{12}$'){
            docker compose -p $qaProject -f $qa down --volumes | Out-Host
            if($LASTEXITCODE -ne 0){$results['Disposable QA cleanup']='FAILED / BLOCKED'}
        }
        Remove-Item Env:DB_QA_PASSWORD,Env:DB_QA_SECRET -ErrorAction SilentlyContinue
    }
    if(Test-Path 'C:\Flutter\flutter\bin'){$env:Path="C:\Flutter\flutter\bin;$env:Path"}
    if(Test-Path 'C:\Program Files\Android\Android Studio\jbr'){$env:JAVA_HOME='C:\Program Files\Android\Android Studio\jbr';$env:Path="$env:JAVA_HOME\bin;$env:Path"}
    foreach($app in @('customer','merchant','store','delivery','admin')){
        Check "$app Flutter source analysis and tests" {
            Set-Location (Join-Path $stage "mobile\dealbasket_$app")
            Native { flutter pub get }
            Native { flutter analyze --no-fatal-infos --no-fatal-warnings }
            Native { flutter test }
        }
    }
    Set-Location $stage
    if($ReleaseOrigin -and $results.Values -notcontains 'FAILED / BLOCKED'){
        Check 'Five signed Android AAB candidates' {
            Native { powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $stage 'Build-V22-AAB.ps1') -ApiOrigin $ReleaseOrigin }
        }
    } else { $results['Signed Android AAB candidates']='NOT RUN (client HTTPS/signing or failed checks)' }
    $results['iOS signed builds']='NOT RUN (macOS/Xcode and Apple team required)'
    $results['Public publication and live commerce']='NOT VERIFIED / NOT PUBLISHED'
    @("Source: $stage","Date: $(Get-Date -Format o)","No existing database/project was targeted.","Validation report (not release approval):") | Set-Content -LiteralPath $report
    $results.GetEnumerator() | Format-Table -AutoSize | Out-String | Add-Content -LiteralPath $report
    Get-Content -LiteralPath $report
    if($results.Values -contains 'FAILED / BLOCKED'){throw "One or more developer checks failed. See $report"}
    Write-Host "Source staged and specified local checks passed. See $report. Not a public launch." -ForegroundColor Green
} finally { Set-Location $initial }
