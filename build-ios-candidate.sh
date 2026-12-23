#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
[[ "$(uname -s)" == Darwin ]] || { echo 'Requires macOS, Xcode and Apple signing.'; exit 1; }
[[ $# == 1 && "$1" =~ ^https://[A-Za-z0-9.-]+$ ]] || { echo 'Pass permanent HTTPS API origin.'; exit 1; }
api="$1"
curl -fsS "$api/api/v22/release" | python3 -c 'import sys,json; assert json.load(sys.stdin)["version"]=="22.0.0"'
curl -fsS "$api/api/v20/release" | python3 -c 'import sys,json; d=json.load(sys.stdin); assert d["version"]=="20.0.0" and d["production"] and d["public_candidate"] and d["ordering_paused"]'
curl -fsS "$api/api/ready" | python3 -c 'import sys,json; d=json.load(sys.stdin); assert d["ready"] and d["redis"] and d["database"]=="postgres"'
out="$PWD/ios-candidate-bundles";mkdir -p "$out"
for app in customer merchant store delivery admin; do
 role="$app";[[ "$app" != merchant ]] || role=vendor
 (
 cd "mobile/dealbasket_$app"
 flutter clean
 flutter pub get
 flutter analyze --no-fatal-infos --no-fatal-warnings
 flutter test
 # Requires configured distribution team and provisioning profiles in Runner.xcworkspace.
 flutter build ipa --release --dart-define="DB_ROLE=$role" --dart-define="DB_API=$api"
 for artifact in build/ios/ipa/*.ipa; do [[ -f "$artifact" ]]; cp "$artifact" "$out/DealBasket-$app-v25.ipa"; done
 )
done
echo "iOS candidate bundles: $out"
