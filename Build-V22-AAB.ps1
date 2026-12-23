param([string]$ApiOrigin="",[string]$KeyDirectory="$HOME\DealBasket-private-keys")
$ErrorActionPreference='Stop'
function Native([scriptblock]$Command){& $Command;if($LASTEXITCODE -ne 0){throw "External command failed ($LASTEXITCODE)."}}
$stage=$PSScriptRoot
$root=Get-Location
$out=Join-Path $HOME ("Downloads\DealBasket-V25-AAB-"+(Get-Date -Format yyyyMMdd-HHmmss))
if(!$ApiOrigin){$ApiOrigin=(Read-Host 'Enter deployed permanent HTTPS API origin, or press Enter to prepare only').Trim()}
if(!$ApiOrigin){Write-Host 'No deployed host supplied; no release built. No app bundle built.';return}
$uri=$null
if(![Uri]::TryCreate($ApiOrigin,[UriKind]::Absolute,[ref]$uri) -or $uri.Scheme -ne 'https' -or $uri.HostNameType -ne [UriHostNameType]::Dns -or $uri.Host -in @('localhost','example.com') -or $uri.AbsolutePath -ne '/' -or $uri.Query -or $uri.Fragment -or $uri.UserInfo){throw 'Supply a real DNS HTTPS origin, no path/query.'}
$ApiOrigin=$ApiOrigin.TrimEnd('/')
$r=Invoke-RestMethod "$ApiOrigin/api/v20/release" -TimeoutSec 15
$v21=Invoke-RestMethod "$ApiOrigin/api/v22/release" -TimeoutSec 15
if($v21.version -ne '22.0.0'){throw 'V22 API required.'}
$ready=Invoke-RestMethod "$ApiOrigin/api/ready" -TimeoutSec 15
if($r.version -ne '20.0.0' -or !$r.production -or !$r.public_candidate -or !$r.ordering_paused -or !$ready.ready -or !$ready.redis -or $ready.database -ne 'postgres'){throw 'Permanent production candidate and database/Redis readiness not verified.'}
if(!(Get-Command flutter -ErrorAction SilentlyContinue) -and (Test-Path 'C:\Flutter\flutter\bin')){$env:Path="C:\Flutter\flutter\bin;$env:Path"}
if(Test-Path 'C:\Program Files\Android\Android Studio\jbr'){$env:JAVA_HOME='C:\Program Files\Android\Android Studio\jbr';$env:Path="$env:JAVA_HOME\bin;$env:Path"}
foreach($cmd in @('flutter','keytool','jarsigner')){if(!(Get-Command $cmd -ErrorAction SilentlyContinue)){throw "Install $cmd / Android Studio JDK before building."}}
New-Item -ItemType Directory -Path $out,$KeyDirectory -Force|Out-Null
$apps=[ordered]@{customer='customer';merchant='vendor';store='store';delivery='delivery';admin='admin'}
function Plain([Security.SecureString]$Value){
 $ptr=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($Value)
 try{[Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)}finally{[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)}
}
try{
 foreach($app in $apps.Keys){
  $dir=Join-Path $stage "mobile\dealbasket_$app"
  Set-Location $dir
  # Remove only generated files in isolated release workspace; never modify global caches.
  Native { flutter clean }
  foreach($rel in @('.dart_tool','.flutter-plugins-dependencies','android/.gradle','android/app/src/main/java/io/flutter/plugins/GeneratedPluginRegistrant.java')){
   if(Test-Path -LiteralPath $rel){Remove-Item -LiteralPath $rel -Recurse -Force}
  }
  Native { flutter pub get }
  Native { flutter analyze --no-fatal-infos --no-fatal-warnings }
  Native { flutter test }
  $alias="$app-upload"
  $key=Join-Path $KeyDirectory "dealbasket-$app-upload.p12"
  $secret=Read-Host "Enter private upload-key password for $app (not shared with ChatGPT)" -AsSecureString
  $env:DB_UPLOAD_STORE_PASSWORD=Plain $secret
  $env:DB_UPLOAD_KEY_PASSWORD=$env:DB_UPLOAD_STORE_PASSWORD
  if($env:DB_UPLOAD_STORE_PASSWORD.Length -lt 8){throw 'Use a strong password of at least eight characters.'}
  if(!(Test-Path $key)){
   if((Read-Host "Create NEW upload key for $app? Only for unpublished app (type CREATE)") -ne 'CREATE'){throw 'Existing published app must reuse its registered upload key.'}
   Native { keytool -genkeypair -v -keystore $key -storetype PKCS12 -alias $alias -keyalg RSA -keysize 3072 -validity 10000 -dname "CN=DealBasket $app Upload" -storepass:env DB_UPLOAD_STORE_PASSWORD -keypass:env DB_UPLOAD_KEY_PASSWORD }
  }
  $env:DB_UPLOAD_KEYSTORE=$key
  $env:DB_UPLOAD_ALIAS=$alias
  Native { keytool -list -keystore $key -alias $alias -storepass:env DB_UPLOAD_STORE_PASSWORD }
  Native { flutter --no-version-check build appbundle --release "--dart-define=DB_ROLE=$($apps[$app])" "--dart-define=DB_API=$ApiOrigin" }
  $bundle=Join-Path $dir 'build\app\outputs\bundle\release\app-release.aab'
  if(!(Test-Path $bundle)){throw 'Signed AAB was not produced.'}
  Native { keytool -printcert -jarfile $bundle }
  $verify=(jarsigner '-J-Duser.language=en' -verify $bundle | Out-String)
  if($LASTEXITCODE -ne 0 -or $verify -notmatch 'jar verified'){throw 'AAB signature verification failed.'}
  Copy-Item -LiteralPath $bundle -Destination (Join-Path $out "DealBasket-$app-v25.aab")
  Get-ChildItem Env:DB_UPLOAD_* | Remove-Item
 }
 @("API: $ApiOrigin","Built: $(Get-Date -Format o)","Release candidate only; ordering remains paused. Admin bundle private testing only.") | Set-Content "$out\RELEASE.txt"
 Get-ChildItem $out -Filter '*.aab' | Get-FileHash | Format-Table -AutoSize | Out-File "$out\SHA256.txt"
 Write-Host "All five signed AABs verified: $out" -ForegroundColor Green
}catch{Write-Warning "Build incomplete; do not submit partial bundles as a complete release. Stage: $stage";throw}
finally{Get-ChildItem Env:DB_UPLOAD_* | Remove-Item;Set-Location $root}
