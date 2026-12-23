$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
if (!(Get-Command flutter -ErrorAction SilentlyContinue)) { throw "Install Flutter SDK and add its bin folder to PATH." }
if (!(Test-Path ".\mobile\android")) {
    $temp = Join-Path $env:TEMP ("dealbasket-flutter-" + [guid]::NewGuid().ToString("N"))
    flutter create --project-name dealbasket --platforms android,ios $temp
    if ($LASTEXITCODE -ne 0) { throw "Flutter scaffold failed" }
    Copy-Item "$temp\android" ".\mobile\" -Recurse
    Copy-Item "$temp\ios" ".\mobile\" -Recurse
    Copy-Item "$temp\.metadata" ".\mobile\" -Force
    Remove-Item $temp -Recurse -Force
}
# Permit emulator access to the local HTTP development backend.
$manifestPath = ".\mobile\android\app\src\main\AndroidManifest.xml"
$manifest = Get-Content $manifestPath -Raw
if ($manifest -notmatch "android.permission.INTERNET") {
    $manifest = $manifest.Replace('<application', '<uses-permission android:name="android.permission.INTERNET" />' + [Environment]::NewLine + '    <application')
}
if ($manifest -notmatch "android:usesCleartextTraffic") {
    $manifest = $manifest.Replace('<application', '<application android:usesCleartextTraffic="true"')
}
[IO.File]::WriteAllText((Resolve-Path $manifestPath), $manifest)
Set-Location .\mobile
flutter pub get
flutter analyze
Write-Host "Run flutter run --dart-define=API_URL=http://10.0.2.2:8010 for Android emulator."
