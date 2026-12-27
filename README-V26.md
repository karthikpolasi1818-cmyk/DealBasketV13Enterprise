# DealBasket V26 commercial development candidate

Base: V25 commit a6eb5f60dfe2f75bbe256a9e8aac98af65bf7227. Source release is identified separately from the legacy UI protocol in /api/health and /api/v26/release.

## Actual changes
- PostgreSQL startup-only bounded retry, TCP health check in three Compose files; no fallback to SQLite when PostgreSQL is configured.
- Additive GTIN catalogue master and verified links. Existing store-local SKU/listing IDs and inventory ownership are unchanged. Existing comparison uses verified GTIN when present; a retailer identity change invalidates the link. Admin app supports verified mapping.
- Existing Excel/POS revisioned snapshots and transactional checkout remain the source of truth, including stock decrement/reservations and idempotency.
- Fresh rider heartbeat attempts bounded redispatch of unassigned pre-pickup orders; existing eligibility and pause controls apply. Foreground GPS and order notifications remain intact.
- All five apps target port 8011 rather than stale 8022 by default; OS password-manager autofill on password login. Explicit API override required for isolated QA. Merchant sign-out revokes refresh token. No application plaintext password persistence. Automatic session restoration is not implemented.
- Admin analytics for order states, delivered GMV, low stock and reconciled cash/payout records. Duplicate order-level cash and merchant payout references are rejected; unresolved return prevents rider payout recording.
- Existing COD checkout, test-only payment/webhook/refund and settlement modules are retained. No live online payment, paid provider, automated production payout, or public launch is enabled. Existing settlement ledger records manual reconciliation, not double-entry general ledger.

## Safe installation
Extract package, run Install-V26.ps1 from package root. It creates a separate Git worktree from exact V25 commit, verifies base blob hashes and copies only manifest-listed paths. Existing checkout and original PostgreSQL volume remain untouched. If the original V13 DB is running, it takes a read-only logical dump and validates its archive listing. The isolated QA project publishes 8026 and uses newly generated QA secrets kept outside the Git tree. It is not the client's live database. If the script stops, inspect output; no production rollback is necessary. Stop QA without deleting its data using the printed command. To publish, run the printed git push command after reviewing all changes. GitHub connector denied branch creation.

## Runtime validation
GET http://127.0.0.1:8026/api/health must report PostgreSQL/PostGIS and source_release 26.0.0-dev. GET /api/ready must report postgres and Redis ready. Old 8022 is not V26. The QA backend is deliberately order-paused and uses synthetic data only.
The installer runs the isolated PostgreSQL migration/auth/rollback QA and six new SQLite/mock tests, plus Flutter analyze/test if Flutter is installed. Real client database upgrade is deliberately separate: recover existing environment values from authorized backups, take and verify a fresh PostgreSQL backup, schedule maintenance, test a restored copy and obtain client approval. Do not invent or rotate the existing database password, signing key or Redis password. Do not use docker compose down -v.

## Remaining requirements
Native build/device validation (Flutter, Android SDK, iOS/Xcode), real PostgreSQL concurrent checkout and restore testing on Windows, business onboarding/catalogue verification, approved POS credentials and real allocated inventory, actual map/routing provider, client Firebase/SMTP configuration, signed commercial agreements, payment gateway onboarding and approval, true online order-linked payment/refund ledger and automated settlement integration, review of returns and tax handling, secure session restoration across app restart, production penetration/load tests, monitoring and cloud/HTTPS deployment. No 15-minute guarantee or full competitor parity. V26 remains a development candidate.
