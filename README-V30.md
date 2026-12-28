# DealBasket V30 — mobile experience & acceptance candidate

This package is a cumulative mobile-only overlay from reviewed Git commit
ceae782a597533f3d2dedc6f28bce2e53554ae68 (V27). It retains the V29 secure
session changes and all five existing Flutter apps. It does not edit the
backend, database schemas, website, Render, Neon, Upstash, Firebase project,
payment settings or existing local checkout. It creates a fresh detached
worktree; any independent local changes are retained in the old worktree and
are not automatically merged. The deployed server remains V26.

## Changes beyond V29

- Customer: favourites for actual catalogue listing IDs, a saved-only filter
  of the currently loaded results (not a server-wide wishlist or cross-device
  sync), editable named addresses (save again with same label to replace),
  selection/removal of addresses, and clear-saved-data action. Current results
  must be reloaded for the chosen location; prices and stock come from the
  real backend. Up to 10 addresses and 200 saved listing IDs. Endpoint/account
  scoped secure storage on Android only if the user opted into V29 private
  device sign-in; otherwise preferences are memory-only. Explicit sign-out
  attempts to remove these preferences; no passwords or card data stored.
- Customer account: group real shopping, support, notifications and privacy
  actions, hide internal database details and old V17 diagnostic link from
  customer; deletion remains a support request, not an automatic purge.
- Checkout: read real V26 release pause state; new checkout is blocked in the
  app while ordering is paused, health/release is unavailable or launch-mode
  Maps is not configured. Existing unresolved checkout retry stays on original
  idempotency key; server is authoritative. No ordering/payment switch changed.
  Address geocoding button disabled when Maps is not configured, GPS/manual
  coordinate entry retained. No fabricated map or delivery estimate.
- Customer catalogue: load available shops before querying product results,
  clear stale results on a new search. No invented products or offers.
- Delivery/Admin: relabel legacy integration diagnostics, hide technical
  diagnostics action from the rider; retain all existing actions and routes.
- Merchant/Store: clearer empty order preparation status, retain branch,
  Excel inventory, POS and operator workflows without duplicated modules.
- Added three Flutter preference tests (round trip/validation/account isolation
  and clearing); these have not been executed in this Linux environment.
- Installer: validates V27 blob IDs and all overlay hashes, copies approved
  files only, can rerun isolated V28 QA, optionally rehearse private backups
  and check existing test accounts, analyzes/tests/builds all five apps before
  installing on an explicitly selected physical device. Optional existing
  Android upload keys and new Git development branch. No automatic merge,
  cloud redeploy, migration, new Firebase app, paid service, live payment or
  publication. Retains APK hashes and results JSON; stops on failure. Physical
  launch success is not a functional acceptance result.

## Run on Windows

Extract this package to a fresh temporary directory. With the phone connected
and authorized, run Install-V30.ps1 with -ProjectRoot pointing to the existing
V29 detached checkout (or exact V27 baseline) and -PhoneSerial equal to the
authorized physical Android device's ADB serial. Close the emulator before
building. The optional prompts are meaningful safety gates:

- BACKUP: authorized local/Neon direct connection credentials, paused writes,
  private logical dumps and isolated restore rehearsal; skipping does NOT
  approve migration. See README-V29 for details. Never migrate existing
  local data into the deployed database automatically.
- QA: run the bundled V28 isolated PostgreSQL/Redis test runner. Docker must be
  started for this optional step; it does not reuse production DBs or Redis.
- ACCOUNTS: existing authorized cloud test accounts only, hidden passwords;
  read/account authentication and token rotation/revocation only, no order
  creation or registration. Skipping is not a pass.
- SIGN: only existing authorized upload keys. Otherwise debug APKs are built.
- Firebase JSON: matching existing authorized project client JSON only,
  enter to skip if unavailable. Never enter server service-account credentials
  or enable service billing in the installer.
- PUSH: only after build/test steps, new development branch; review CI/PR,
  not automatic main merge or Render deployment.

The phone can remain connected for automatic installation of all 5 APKs
after all builds complete. No uninstall or package-data clear is used. If
debug certificate mismatch occurs, stop and inspect prior signed artifacts;
do not remove existing install to bypass the issue. V29 source and artifacts
remain available, but Android does not necessarily allow an APK downgrade
while preserving data.

## Remaining commercial gates (NOT completed by V30)

1. Physical device acceptance all five roles, valid private-device opt-in
   restart, logout, expired credentials, location permissions, address selection,
   favourite persistence, unavailable stock, network interruption.
2. Merchant real onboarding, branch/operator access, actual authorized Excel/POS
   data and stock reconciliation; synthetic order and delivery acceptance in
   isolated QA only. Actual merchants and riders, inventory and service area are
   client-provided.
3. Real Firebase push, approved SMTP/OTP, production phone auth (current phone
   path remains fictional test-only); Firebase service-account backend setup and
   store FCM client are not supplied by this package.
4. Approved Google Maps/Geocoding/Routes/Places configuration, verify quota and
   billing before any activation; actual route/ETA checks. Background tracking
   with permission/lifecycle/Android+iOS compliance not added.
5. Real online payment and order-linked refund/settlement integration, double-entry
   ledger, reconciliation and payout verification, commercial/tax policies.
   Existing sandbox/manual records do not move actual money. Never use actual
   payment apps for test QR; no live payments or commercial ordering authorization.
6. Full customer merchandising (server-side favourites/saved addresses,
   recommendations, coupons, verified reviews), merchant campaign management,
   advanced reporting, barcode workflow, push delivery and complete UX acceptance.
   Account deletion requires admin/support processing; review retention and privacy.
7. Production threat model, penetration/load testing, monitoring/alerts,
   verified provider quotas, restore/recovery plan. Apple/Xcode signing,
   Keychain and APNs, iOS device acceptance; store review and client approval.
   No parity claim with other apps.

## Test evidence

Previous user machine: V28 isolated PostgreSQL/Redis 77 automated backend checks;
V29 all five debug builds and 33 Flutter tests passed. Customer V29 signed-in
screen confirmed on physical Motorola phone. This is not V30 runtime evidence.
The V30 build and new Flutter tests require Windows Flutter/SDK; the current
Linux editing environment lacks Dart/Flutter, PowerShell and Android/iOS tools.
See verification.txt in the package for current-source static checks. The
installer must pass analysis/tests/builds before installation. A successful
install is not an all-feature production approval.
