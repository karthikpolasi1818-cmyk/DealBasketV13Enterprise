# DealBasket V31 Final Production Edition — release candidate, NOT public launch approval

This is a source overlay for the existing published V30 development branch
`development/v30-mobile-20261228-133448-1677fada` on
`karthikpolasi1818-cmyk/DealBasketV13Enterprise`. It preserves the five
Flutter apps, existing FastAPI backend, website (untouched), prior V30 features,
and all existing PostgreSQL data. No external service, production configuration,
paid subscription, account, order or live payment is created by the installer.

## New source

- Customer: explicit authenticated cloud backup/restore/clear of saved addresses
  and favourite listing IDs, separate from existing address/cart/order records.
  User-only authorization, maximum 10 addresses/200 listings, optimistic revision
  checks, validation and rate limiting. Snapshot replacement requires confirmation;
  no background sync or storage of prices. Cloud snapshot is personal data;
  access and retention/deletion policies still need review. A new table is
  created additively at application startup. No schema alterations or destructive
  migration; the foreign key cascades only if the account is actually deleted.
- Merchant and branch operator: scoped inventory diagnostics — low/out of stock,
  hidden listings, snapshot freshness, revision, POS credential presence and last
  sync timestamp; verified GTIN lookup by typed barcode or keyboard-wedge scanner (not camera scanning). Existing authorized Excel preview/upload, POS inventory and
  transaction/reservation workflows remain the source of truth. No physical
  stock claims, no cross-branch access, no new paid POS provider.
- Delivery: optional Android geolocator foreground service plus notification,
  monotonic 25-second rate gate, online/active delivery checks, stop on logout,
  offline, service failure and detach; iOS remains foreground-only. Must be
  initiated by rider; no silent boot/force-stop tracking, no background location
  permission requested. Android process/notification permission, lifecycle and
  actual device behavior must be tested. This is not guaranteed continuous GPS.
- Admin: real scope-limited readiness API, existing metrics endpoint, stale
  enabled branch count, support queue and provider credential-presence flags.
  Provider presence is not service verification; no credentials returned.
- Legacy /api/health source_release remains 26.0.0-dev for older clients; new
  candidate_release and /api/v31/release distinguish the new backend. Existing
  ordering pause / live payment fences remain unchanged. Customer, merchant,
  store and admin new actions explicitly require a deployed V31 backend.
- Added backend tests and Flutter compatibility/throttle tests. Existing
  authentication, catalogue, stock reservations, multi-store order, dispatch,
  COD/refund/settlement and Razorpay *test* webhook logic retained; no real
  payment or double-entry payout implementation is claimed.

## One command / operation

Extract the entire ZIP and run Install-V31.ps1 as a normal Windows user with
Git, Flutter, Android SDK, Docker Desktop and authorized physical device
connected. The installer checks the exact published V30 branch and original
blob IDs, verifies a SHA256 manifest, creates a separate detached worktree,
runs isolated PostgreSQL/PostGIS/Redis commercial and V31 tests plus isolated
SQLite regressions. No existing DB is mounted by QA. The QA network is internal;
container images may need downloading. Only QA services are stopped, their
fixture volumes remain. Mobile builds run only after QA; Java/Kotlin warnings
are nonfatal but actual errors stop the run. The results and APK/AAB hashes
are saved to a timestamped Downloads folder.

Optional prompts:
- BACKUP: confirm authority and pause other writers. Provide existing local
  PostGIS container/DB and direct Neon hostname, version, role/password locally.
  Private logical dumps retained under ACL-restricted LOCALAPPDATA; isolated
  restores and five core row counts, plus local-to-Neon-version rehearsal.
  Use encrypted disk/storage, verify recovery and never share archives. This is
  not completeness proof or permission to apply a migration.
- ACCOUNTS: existing authorized test credentials, hidden passwords, compare
  correct roles and logout. No registration, order or payment.
- SIGN: existing authorized Android upload keystores, aliases and passwords only;
  no new upload key generated. Choose an unused version code >=31. Verify
  certificate identity in the existing Play Console before uploading. Debug
  builds are not release builds. No upload performed.
- Firebase: matching existing Android client JSON for dealbasket-518209 only.
  Client JSON can be discovered in the existing project or supplied locally.
  Store FCM is not implemented in existing app; merchant owner tools, customer,
  delivery and admin retain current FCM clients. No server credentials in APK.
- INSTALL: explicitly select physical phone, preserve application data with
  adb install -r; no uninstall or data clear.
- PUSH: publish reviewed changes/lockfiles to a unique development branch, not
  main. Before PUSH ensure authorized public source sharing and inspect diff.
  Never commit .env, service-account JSON, signing key, private backup or APK.
  Existing server remains V26 until a separately approved deployment.

## Provider configuration — existing authorized accounts ONLY

The server already supports these integrations. Use the existing dashboards:
https://dashboard.render.com, https://console.firebase.google.com/project/dealbasket-518209,
https://console.cloud.google.com, https://dashboard.razorpay.com.
Review account ownership, free limits, billing/quotas and provider terms;
do not enable a paid API, upgrade a plan or start KYC/payment activation
without client approval. Set authorized secrets in the server secret store
directly (not in Git, Flutter defines, terminal logs, or chat).

- Maps: server environment DEALBASKET_MAPS_KEY; restrict to required Google
  Places, Geocoding and Routes APIs and reviewed network/application policies.
  GPS does not imply Maps is configured. Use only approved, quota-capped
  staging requests; check real distance/ETA and failures.
- Firebase: existing approved project service account scoped to FCM, stored
  as Render secret file; GOOGLE_APPLICATION_CREDENTIALS = server absolute
  secret-file path, DEALBASKET_FCM_ENABLED=1 only after approval. Existing
  client JSON must match app package ID. Confirm test device notification
  permission, actual receipt, token rotation and logout removal. Store-specific
  notification integration, iOS APNs and production SMS OTP remain pending.
- Razorpay: existing sandbox requires DEALBASKET_RAZORPAY_TEST_KEY (rzp_test_
  only), DEALBASKET_RAZORPAY_TEST_SECRET, DEALBASKET_RAZORPAY_TEST_WEBHOOK_SECRET.
  Test endpoint /api/payments/sandbox/webhook validates raw HMAC and event ID;
  sandbox is disabled in production. Use isolated approved test environment
  only. Never set real keys or initiate actual money movement. Checkout-linked
  online capture, refunds, double-entry reconciliation, payouts, KYC and legal
  commercial policies remain separate work.
- Keep cloud DEALBASKET_V17_PAUSE_ORDERS=1, real launch-only, approved
  PostgreSQL/PostGIS and Redis configuration; no activation of real COD either.
  Back up before deploying. In Render select reviewed V31 branch/commit after
  CI and explicit deployment approval; do not merge/publish by default.
  Verify /api/health, /api/ready, /api/v26/release and /api/v31/release;
  authenticated admin /api/v31/admin/readiness. Confirm ordering_paused=true,
  live_payments=false, public_launch_approved=false before device testing.

## Rollback and acceptance

V30 worktree, old APKs, cloud DB and server deployment retained. On backend
rollback redeploy the prior known-good Render commit, do not drop the V31
table or restore over current live DB; preserve data for later reconciliation.
Restore into disconnected fresh DB first, prove recovery before any cutover.
Android downgrade may be rejected even for debug; rebuild the verified V30
source with a higher unused versionCode and same authorized signing key and
install -r after approval; do not uninstall or clear package data. App-store
rollback uses existing release channels, separately approved.

Use existing authorized accounts to verify saved login restart/logout for all
five roles, customer cloud backup/restore and stale revision, merchant/store
scoped inventory, rider notification/minimize/stop/offline/logout, admin
readiness, network loss and expiry. New V31 endpoints cannot operate against
the deployed V26 backend; normal V30 features remain usable. No real order
while paused. Run load and penetration tests against isolated QA, never the
public free-tier API without approval. Set up external monitoring/alerts only
with approved free usage. No security certification or commercial SLA.

iOS: on macOS with Xcode and authorized provisioning profiles/signing team,
run flutter pub get, flutter analyze, flutter test and flutter build ipa
--release --build-name=31.0.0 --build-number=<unused> with DB_API specified as
approved HTTPS endpoint and DB_ROLE=customer|vendor|store|delivery|admin.
Review Keychain workflow, APNs, permissions/disclosures, Apple and Google
store metadata and existing accounts. No automatic publication.
