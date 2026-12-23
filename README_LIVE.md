# V12 retailer onboarding reference (retained for V13)

This is a real-data, locally operated readiness pilot, not a publicly launched or certified production marketplace. It provides an authenticated partner inventory interface, live Google Routes integration, geographically constrained order acceptance, rider reservations, COD order records and measured delivery performance. No sample data is loaded into the launch database and no simulated payment is accepted in launch mode. The V8 demo and real-pilot SQLite databases and accounts are retained on disk, but they are not mixed with the new launch database.

## Discovery-first update

Location-based Google Maps search is shown before any retailer catalogs. Unregistered listings are informational only and cannot accept orders. The separate ordering zone, approved partner and route gates remain unchanged. No fabricated shop or catalog data is loaded. Partner catalog failures are displayed separately from discovery, and discovery starts independently of catalog loading. Google results are limited by provider coverage, request limits and licensing; display attribution, do not scrape or persist returned business particulars, and review provider terms for the intended commercial integration. Use a restricted key and respect billing quotas.

## Merchant marketplace update

After approving a retailer, the admin records the reference of the actual signed commercial agreement and the agreed commission rate under **Merchant agreements & settlements**. The retailer must acknowledge those terms in its vendor dashboard before its catalog becomes orderable. Existing approved stores must complete this step before accepting new orders; their data is preserved. Merchants prepare the independently routed store orders using the existing vendor workflow.

The checkout records the agreed commission and net seller proceeds for each new store order, excluding delivery fees from the commission base. After delivery, the admin reconciles actual COD cash received, then records the reference and amount of a payout already completed outside DealBasket. The app does not move funds. Unresolved returns prevent new payouts; adjustments after payout must be handled manually. Earlier orders are not retroactively commissioned. Tax, withholding, invoicing and automated settlement are not implemented.

## V12 integrations

- Google Places discovery, authorized CSV catalogs, store-scoped POS snapshot API and merchant agreement gates are independent. Places does not provide product inventory. Discovery listings cannot accept orders until verified local partners are configured and publish actual inventory.
- Launch starts in live-only mode (real launch DB). No sample data, simulated payments or fake fallback products. Existing separate demo DB remains available only when deliberately running demo without the live-only flag. The local server still rejects production deployment.
- POS API keys grant only inventory state and full snapshot write access for one store. Keys are hashed at rest, can be rotated or revoked in the vendor dashboard, and do not provide general account access.
- ONDC is **disabled by default**. The implemented connector is a normalized discovery bridge for an authorized buyer-side Technology Service Provider (TSP), not a native ONDC participant implementation. It does not sign ONDC requests, process network callbacks, place orders, settle payments or handle network returns. Connect a provider that performs those protocol functions and exposes the contract below. Sandbox mode is admin-only; no network result ever becomes a direct local listing or reaches checkout. In live mode, authenticated customers can search external catalogs after explicitly selecting the ONDC search button, but ordering remains disabled. No provider approval, credentials, access, endpoint or production connectivity was obtained in this update.

### ONDC provider setup

Join as a buyer network participant or contract with an authorized buyer-side TSP: https://ondc.org/pages/buyer-network-participants.html and https://ondc.org/pages/technology-service-provider.html. Confirm applicable network, catalog display and privacy requirements with your provider. Use its sandbox account first; obtain written production approval before setting live mode. The following variables configure DealBasket's custom bridge contract (not official ONDC API endpoint names). If the provider has a different interface, implement a private mapping service using the provider's documented API and agreement. Do not point the bridge at arbitrary public websites.

Before running the installer, set in the same PowerShell terminal:
```powershell
$env:DEALBASKET_ONDC_MODE = "sandbox"
$env:DEALBASKET_ONDC_BRIDGE_URL = Read-Host "Authorized TSP bridge HTTPS URL"
$secure = Read-Host "Bridge bearer credential" -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try { $env:DEALBASKET_ONDC_BRIDGE_KEY = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
# Only with actual production approval and production URL/key:
# $env:DEALBASKET_ONDC_APPROVAL_REF = Read-Host "Actual production approval reference"
# $env:DEALBASKET_ONDC_MODE = "live"
```
Use a separate sandbox and live endpoint and credential. On launch, the installer starts the backend with the key and removes the key from its own process before starting the frontend. Remove it from your original shell after startup: `Remove-Item Env:DEALBASKET_ONDC_BRIDGE_KEY`. Never commit secrets. Health only reports configuration, not verified network access.

**Custom provider contract:** server sends POST to the exact configured HTTPS address with Authorization: Bearer credential and JSON body {environment, query, lat, lon, radius_km, currency: "INR"}. TSP must use the correct authorized ONDC environment, complete provider-side discovery/signature validation, enforce catalog reuse permissions, and return an authenticated response:
```json
{"environment":"sandbox","results":[]}
```
Each result uses seller_id, item_id, seller_name, name, pack, currency ("INR"), price_paise (integer), optional mrp_paise (integer), available (boolean), serviceable (boolean), lat, lon, observed_at (actual Unix seconds). At most 100 results; 1 MB response limit, 12-second HTTP timeout. No demo fallback; stale, unavailable, non-serviceable or out-of-radius records are dropped. Wrong environment or invalid responses fail closed. The TSP must honor local network authorization, pricing rules and customer location consent. This bridge does not validate ONDC signatures directly or independently verify seller data. Production ONDC orders require the full authorized transaction lifecycle.

### POS synchronization

Vendor dashboard > Real data integrations > Manage POS connection > Generate / rotate key. Copy the one-time key and store ID securely. Use one feed per retailer, with actual stock allocated exclusively to DealBasket. A POS vendor must supply an export/API and implement the reservation reconciliation; this package does not connect automatically to any proprietary POS.

1. GET /api/integrations/pos/{store_id}/state with header X-DealBasket-POS-Key. Obtain revision and reservations.
2. Generate a new complete CSV from the real POS inventory AFTER state is read; ensure every SKU represents actual unreserved allocation after external sales and pending orders. Use partner-catalog-template.csv headers and true observation time.
3. POST /api/integrations/pos/{store_id}/snapshot with the same header. Body uses expected_revision, observed_at (Unix seconds), confirmed_unreserved (true), csv (full CSV text). Transactional validation, 409 on changed revision, five-minute observation age limit, 30-minute stock freshness expiry. Never blindly replay old stock; fetch new state and regenerate.
4. The reference Python client is provided at scripts/pos-feed.py. In a separate PowerShell terminal:
```powershell
cd "$HOME\Projects\DealBasketAdvanced\DealBasket"
$store = Read-Host "Store ID from vendor dashboard"
python .\scripts\pos-feed.py $store state
# Reconcile and export fresh stock AFTER reading the revision.
$rev = [int](Read-Host "Revision just returned")
$observed = [long](Read-Host "Actual observation timestamp, Unix seconds")
$csv = Read-Host "Path to actual reconciled CSV export"
python .\scripts\pos-feed.py $store push --revision $rev --observed-at $observed --csv $csv --confirmed-unreserved
```
Client prompts for the key; automated authorized services may read it from secret storage into DEALBASKET_POS_KEY. Run the process on each real POS inventory change or well inside the freshness timeout; automation must generate a genuinely fresh snapshot, not relabel old CSV. Use HTTPS for any remote connection. No POS brand-specific driver, webhook subscription, or autonomous schedule is included.

## Installation

Use V13 README_ENTERPRISE.md and Install-And-Start.ps1. Do not run the old local V12 scripts.

## Operator launch sequence

1. Create a new launch operator admin at the installer prompt and sign in. Keep ordering paused.
2. The initial proposed **Gachibowli** pilot is a configurable 2.5-km circular zone around coordinates 17.4401, 78.3489. Check these against the actual partner locations and service coverage. This is a proposed pilot boundary, not an independently verified business service area.
3. Arrange real partner authorizations, exclusive allocated stock, delivery fee/minimum order terms, actual preparation capacity, customer support, payment/cash reconciliation, local compliance and rider arrangements. Do not activate sellers or regulated categories without required approvals.
4. Retailers and riders apply through Sign in → Register a store / rider. Operator manually verifies identity and authority, including store location, Google Place ID and inventory responsibility, then approves applications. No existing supermarket or logistics company is automatically enrolled. Use the actual addresses and coordinates with partner consent.
5. Admin → Hyderabad launch control. Configure the zone radius (maximum 3 km) and each authorized partner's measured preparation minutes. The default zone remains paused until explicitly enabled. Store activation is separate; the store must also be open and verified.
6. Vendors sign in, select **Sync live stock**, read the reservation list, reconcile their actual unreserved inventory exclusively allocated to DealBasket, and upload a fresh complete SKU CSV. The CSV template uses integer paise and optional authorized HTTPS photos. Omissions hide products. Changes expire after 30 minutes, so sync frequently. Do not upload a generated demo catalog. During launch, legacy SKU/import editing is blocked; use stock sync.
7. Enrolled riders sign in, grant GPS permission and go online. Keep the tab active: the app sends a GPS heartbeat every 30 seconds. When the browser stops reporting fresh location, it becomes ineligible for new orders after 90 seconds. Browser GPS is self-reported, not independent proof of location. Do not accept jobs unless safe to do so.
8. Once operationally ready, explicitly activate the zone and relevant partners. Select customer delivery address with the correct pin, search real available products, add items from up to three stores, and click **Check delivery & order**. Use ASAP, no substitutions. For each shop, checkout shows a traffic-aware route estimate and the exact total before accepting COD. No payment card data is handled.
9. The store prepares the order, the reserved rider picks it up and completes the status sequence. At delivery, the assigned rider must enter the customer's delivery OTP and confirm cash actually collected. The app records the reported collection; it does not move money, pay out merchants/riders or verify cash against an account. The order summary is not a tax invoice.
10. Operator tracks delivered store orders, time to delivery, fraction within 15 minutes, and actual average. Investigate every late or canceled order; never rush riders or advertise guaranteed times.

## Actual quote logic

An offer must be active and stock and price must be supplied by a participating retailer. Comparisons still use the same declared brand/pack and exclude delivery fees. Stores inside the zone need a fresh stock snapshot; a route quote further requires an unoccupied, enrolled rider with recent browser GPS within 2 km straight-line of the pickup, plus a valid road route. Candidate selection is nearest available distinct rider per shop, not a global optimizer. The estimated duration is max(rider-to-store road duration, operator-declared preparation minutes) + store-to-customer road duration + a three-minute handoff allowance, rounded up. The estimated time must be at most 15 minutes or checkout is refused. The estimate is not a guarantee. Multi-store orders reserve one different rider per store. Quote lifetime is 60 seconds; checkout verifies price, quantity, address, fees, stock revision, zone, rider availability and movement, then reserves stock and riders transactionally. No route fallback to fake ETAs; no simulated online payment. Failed quotes never create orders. Manual dispatch override is disabled during launch; for exceptions, cancel before pickup or use a human incident-handling process. Existing order operations and return requests are retained; actual refunds are operator-handled. The launch is conservative and may reject feasible orders when the nearest rider does not qualify.

## Connect a retailer's real POS or feed

No universal supermarket inventory API exists in this package. Each retailer or POS vendor must provide authorization and a source of actual stock, prices and catalog. The app provides a backend feed interface for their integration. The CSV format is in `partner-catalog-template.csv`; currently a single complete feed supports 1–5,000 SKUs per retailer in the pilot. Larger catalogs require a validated bulk-feed implementation before onboarding. CSV timestamps are UTC Unix seconds; prices are INR paise. If a discounted price is supplied, include its actual start/end time. The legacy pilot quote rule falls back to MRP after a promotion expires; for launch, partners should explicitly publish current prices and re-sync before promotion changes. Photos are retailer-provided or displayed as unavailable, never substituted from demo imagery.

- Sign in: POST `/api/auth/login` using the vendor's account (never hard-code credentials).
- GET `/api/launch/vendor/{store_id}/sync-state` with the vendor bearer token. Returns revision and unpicked reservations by SKU.
- Generate a new complete snapshot AFTER reading the revision. Inventory is **actual unreserved stock allocated exclusively to DealBasket**; reconcile reservations and any intervening external sales. Do not upload an unchanged or stale file. Stock allocation is a partner obligation; the app does not reserve stock in an unrelated POS.
- POST `/api/launch/vendor/{store_id}/sync` using the same token. Payload shape:
  ```json
  {"expected_revision": 0, "observed_at": 1700000000, "confirmed_unreserved": true, "csv": "CURRENT COMPLETE CSV TEXT"}
  ```
  Values above are illustrative; use the current revision, genuine observation time and actual CSV. The observation must be no more than 5 minutes old, and cannot be more than 10 seconds in the future. A 409 means the operator settings/stock/order revision changed; fetch state, reconcile and regenerate. A successful upload updates all authorized SKUs atomically. Schedule regular feed pushes well inside the 30-minute expiry. If a partner cannot reconcile inventory, close their store.
- Endpoint owner checks forbid cross-vendor modifications, and older manual edits are disabled during launch.

## Production gap and rollout

The package runs on localhost and is intentionally not exposed to external users. SQLite, in-process auth rate limits, browser-reported GPS and a development Next.js server are not hardened production services. A public field pilot requires deployment behind TLS, persistent managed database, scoped service credentials, secret management, monitoring, backups, privacy/security and operational review, rate limits, abuse prevention, support/contact flows and verified partners. Real online payments/UPI, automated merchant settlement, tax invoices, automated third-party rider integrations, verified GPS hardware, native apps and brand-specific POS adapters and native ONDC checkout are not implemented. COD is the only new-order payment method. Actual retailer data, real rider participation, Google Routes connectivity, Windows installation and 10–15-minute field performance remain unverified. Activate only after genuine readiness.

**Tests:** 30 backend tests across isolated test processes (including two integration tests for POS key scope/revocation/revision and ONDC environment isolation); includes route adapter mocked payload, gated inventory/revision, role permissions, out-of-zone exclusion, no simulated payments, missing/malformed/slow route rejection, quote expiration, stale rider rejection, atomic multi-store checkout, idempotent replay and recorded COD requiring OTP. Six mocked dashboard rendering checks and existing storefront tests passed. No real retailer, route billing account, delivery, or physical cash was used for tests.

