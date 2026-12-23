# DealBasket V20 Public Launch Edition — release candidate

This is an original native Flutter release-candidate source package based on the supplied full V17, V18 patch and V19 source. It preserves existing user and order data by staging separately rather than replacing the current Windows checkout. It is NOT a published app, verified production commerce platform or completed public launch. No new shopping site or debug APK is delivered. The source retains inherited local web files for backward compatibility; the public proxy exposes only API and two compliance documents.

## What changed

- Merchant Excel picker moved from file_picker to file_selector and url_launcher. Removes the direct dependency that led to the observed package_info_plus downgrade. Native picker still limits .xlsx to 2 MB and uses the same authenticated preview/publish routes. Template opens an external HTTPS download. Generated Java plugin registrar and old lock/cache files removed from the staged source; clean build regenerates them. Actual Flutter dependency resolution/Gradle compile still needs verification.
- All four Flutter releases use a caller-supplied HTTPS API endpoint; release-mode local HTTP rejected. Android application IDs remain unchanged, version 20.0.0+20, minimum target API 36 (confirm latest Google Play target against Console). Android release signing requires a client-owned upload key; no release fallback to debug signing. iOS Info.plists validated and duplicate location keys removed.
- Added isolated V20 public-candidate Compose and Caddy configuration, explicit production guard, paused ordering, real-only PostGIS and Redis, no exposed DB/Redis/API ports outside Caddy. Public documentation endpoints and static shopping pages disabled in backend; Caddy serves only API and the approved privacy/deletion pages. These changes are a controlled candidate, not an authorization for real transactions.
- All four apps provide an account deletion REQUEST through authenticated support. Operator must handle actual verification, deletion, retention and timeline, and replace policy placeholders. Do not represent a submitted request as completed deletion.
- V18 phone OTP remains fictional-number private pilot and is disabled in production. Public candidate supports email/password only. Live SMS, UPI/payment settlement, background GPS, push notifications and live commercial ordering require further engineering, provider configuration and verification. Do not send marketing promises or publish as a fully working public commerce service yet.

## Windows: one command

Download the ZIP, keep existing Docker stack healthy and run:

```powershell
& {
  $ErrorActionPreference = "Stop"
  $zip = "$HOME\Downloads\DealBasket-V20-Public-Launch-Edition.zip"
  if (!(Test-Path $zip)) { throw "Download the V20 package first." }
  $work = Join-Path $env:TEMP ("DealBasket-V20-" + [guid]::NewGuid().ToString("N"))
  Expand-Archive -LiteralPath $zip -DestinationPath $work
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $work "Prepare-V20.ps1") -Root "$HOME\Projects\DealBasketV13Enterprise"
  if ($LASTEXITCODE -ne 0) { throw "Preparation/build stopped; review output." }
}
```

The script first checks running local PostgreSQL, creates a private point-in-time pg_dump, verifies its table of contents and SHA256, copies source into a unique new folder under Projects, and asks for your deployed HTTPS API. Blank means source preparation only; the local source and DB are unchanged. The dump is NOT synchronized with the original DB after creation. No cloud uploads occur automatically.

After hosting is ready, repeat the command and enter the permanent origin (for example, https://api.your-owned-domain, NOT this illustrative address). The installer verifies HTTPS candidate version and Postgres/Redis readiness before building four signed AABs. It requests a password for each client upload key (not in chat). Key aliases are customer-upload, merchant-upload, delivery-upload, admin-upload; existing upload keys must be at indicated paths using correct alias/password. If already registered elsewhere, adapt key path/alias to match; never generate a new key for an already published app without approved key-reset procedure. New keys stored outside source under DealBasket-private-keys. Safely back up keys and passwords separately. Install Android SDK/API 36 or newer compatible SDK plus JDK and Flutter/Dart matching the supplied pubspec. On a failed build, do not distribute partial bundles. Release outputs go under Downloads/DealBasket-V20-AAB-<timestamp>. No debug APKs produced.

## Client-owned Linux VPS, permanent HTTPS

Suggested architecture: Ubuntu VPS (client owns account), Docker Engine + Compose v2 with --wait support, DNS A/AAAA records for client-owned hostname, Caddy 2.10, PostGIS 16, Redis 7.4, locked-down firewall. Do not expose 5432, 6379 or 8011. Allow SSH to authorized administrators and public TCP 80/443 only. Confirm VPS size/region, costs, reliability and data residency with the client; no hosting or domain has been purchased.

1. Copy the staged release SOURCE directory to a private VPS directory (e.g. via SSH/SCP or private Git). Do not commit the database dump, secrets or signing keys. Use a separately restricted access private transfer for the dump; verify SHA256, permissions and operator authorization.
2. On server copy .env.public.example to .env.public, chmod 600. Generate each required secret using openssl rand -hex 32; different random value for each. Set the actual DNS API hostname and restricted server Maps API key if configured. Leave DEALBASKET_RELEASE_APPROVED=0 until security review and operational approval. Default candidate will not accept checkout even if approved. DNS must point to the server, ports 80/443 open. Caddy will manage certificates for the domain. Do not substitute a short-lived tunnel.
3. Edit public-policy/privacy.html and delete-account.html using the operator's reviewed, accurate details; all REPLACE_ markers must be replaced. These are compliance templates, not a new shopping website, legal advice or verified policy. Make support mailbox and deletion process real. Testing and privacy notices must accurately reflect data practices.
4. Before final migration, freeze all writes on original stack (coordinate maintenance with merchants and riders; finish/reconcile active orders), take a fresh final dump and comparison counts. The Windows preparation backup is for testing/recovery only unless no writes have occurred. Transfer privately. On VPS run `bash restore-new-cloud-db.sh /private/path/postgres.dump`. It refuses to overwrite an existing target and restores in a single transaction. If restore fails, investigate the empty/new candidate DB rather than dropping existing data. Compare users, listings, orders and sampled non-sensitive data, extension availability and restore checks against source. Keep original stack, volumes and dump. Rotation of JWT signing secret means old sessions must reauthenticate.
5. After authorization and review, set DEALBASKET_RELEASE_APPROVED=1 and run `bash deploy-public.sh`. Builds/tests in network-isolated fixture container, starts only distinct project dealbasket-v20-public, never recreates local Windows volumes. It requires an already migrated database; it does not initialize or seed replacement data. It blocks placeholder compliance docs. Verify externally:
```bash
curl -fsS https://YOUR_REAL_API_HOST/api/health
curl -fsS https://YOUR_REAL_API_HOST/api/ready
curl -fsS https://YOUR_REAL_API_HOST/api/v20/release
```
Expect release 20.0.0, production true, ordering_paused true, readiness PostgreSQL + Redis. Verify HTTPS certificate, 423 checkout response without personal data, authentication/role isolation, logging, backup/restore drill, load/security testing and monitoring. Production candidate code intentionally does not allow enabling ordering. A subsequent reviewed release must enable checkout only after verified merchant contracts/inventory, rider operations, maps, authentication, payment/settlement, customer support, compliance and real end-to-end tests. Do not edit out the pause guard.
6. Configure durable backups off-site (encrypted, access-controlled, tested) and alerting. Single VPS is not high availability. Keep local and cloud isolated; do not operate both on the same production data concurrently. No automatic rollback of DB dumps; never use docker compose down -v.

## Google Play

Official Flutter documentation: https://docs.flutter.dev/deployment/android
Console: https://play.google.com/console/signup
Testing requirement: https://support.google.com/googleplay/android-developer/answer/14151465
Target API: https://support.google.com/googleplay/android-developer/answer/11926878
Data deletion: https://support.google.com/googleplay/android-developer/answer/13327111

- Client owns verified developer account and business details. Create separate records for customer, merchant and delivery; keep admin app private, not general public. Internal/closed testing first. Use corresponding unchanged application IDs in Android Gradle.
- Complete Play App Signing setup; upload the matching signed AAB (never debug APK); do not reuse/lossily regenerate keys for a published app. Use unique version codes greater than earlier submitted versions.
- Prepare original app icon, real release screenshots, store listings, content rating, data safety form, privacy policy URL, external deletion URL, account deletion process, access instructions/reviewer login and location permission disclosures. Review actual SDK data flows. Do not use fake product photos/listing claims. Location is foreground only.
- New personal accounts created after Nov 13, 2023 generally require at least 12 opted-in closed testers for 14 continuous days before applying for production access; verify account-specific requirements. Public approval has no guaranteed 24-hour timeline. Confirm target API at submission (API 36 policy applies to new apps/updates from Aug 31, 2026). A browse-only candidate is not a completed commercial listing; use closed testing rather than advertise live ordering.
- Once functional production release and review complete, submit staged rollout. Store links only exist after publication.

## Apple iOS

Official https://docs.flutter.dev/deployment/ios. On a Mac with Xcode, Flutter, signed Apple Developer team and app records, check each existing Runner bundle ID in Runner.xcodeproj/project.pbxproj. Open Runner.xcworkspace after pub get, configure Signing & Capabilities, app distribution certificates/profiles, app icons, privacy manifests and permissions. Run `bash build-ios-candidate.sh https://YOUR_REAL_API_HOST` from source. Test on physical iPhone/TestFlight and submit via App Store Connect/Transporter; admin remains private. iOS signed IPA builds cannot be performed on Windows alone. No iOS publication occurred.

## Verification and limits

54 Python fixture tests passed, including all 51 V19 tests and 3 V20 guard/status cases. SQLite/mocked integrations only. Python compile, YAML structure, Bash parsing, iOS plist and Android signing-source checks passed. Merchant picker refactoring is NOT verified by actual Flutter/Gradle execution; the reported failure may have an additional toolchain cause. No Flutter SDK, Android SDK, Xcode, PowerShell, Docker daemon, actual cloud host, DNS, production provider credentials or Play Console signing access were available in the authoring environment. No live PostgreSQL migration, cloud TLS, true payment/OTP, signed AAB, IPA or publication has been verified. The Windows logs supplied by user showed all 51 V19 backend tests and customer debug build passing, followed by merchant PackageInfoPlugin failure and successful rollback. V20 is an independently staged candidate, not proof of deployment. No local data altered by authoring.
