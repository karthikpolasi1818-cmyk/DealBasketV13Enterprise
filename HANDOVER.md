# DealBasket V25 — developer source handover / release preparation

This is a consolidated continuation of V24 and the verified five-app branding patch. It is NOT a live marketplace, a signed release or a store publication. Do not tell users they can shop or pay until the launch gates are cleared.

## Source and identities
| Application | Android application ID |
| --- | --- |
| DealBasket | com.dealbasket.dealbasket_customer |
| DealBasket Merchant | com.dealbasket.dealbasket_merchant |
| DealBasket Store | com.dealbasket.dealbasket_store |
| DealBasket Delivery Partner | com.dealbasket.dealbasket_delivery |
| DealBasket Admin | com.dealbasket.dealbasket_admin |

All original iOS bundle IDs are preserved. Version 25.0.0 / build 25 (if any prior store release has a higher build number, increase it before upload). API protocol version remains 22; this is intentional. Separate role credentials and existing branch permissions retained. Admin distribution should be restricted to authorized employees.

## Changes in this package
- All branded launcher icons and names integrated into full source.
- Fixed the PostgreSQL QA import failure: Docker sets PYTHONPATH and QA invokes the script as a Python module. The real PostgreSQL drill still needs execution on Docker.
- Wired customer email-code sign-in to existing server OTP request/verify endpoints. The app never displays or reads any demo code. Password login retained.
- Exposed verified SMTP STARTTLS configuration through production compose and its example; no credentials supplied. Added per-IP email OTP request limit, uniform real-mode success response text and three mock SMTP regression tests. This is not proof of external email delivery.
- Existing Android upload signing and iOS release scripts retained with V25 output naming. Existing launch-paused and production HTTPS guards retained. No public website added, no APKs included.

## Run the Windows script
Extract the archive and run Prepare-Developer-Handover.ps1 in Windows PowerShell. It stages a NEW project under Projects, builds the backend image and runs regression tests, creates a unique disposable internal PostgreSQL/Redis stack for synthetic migration and restore, removes only that QA stack, and runs analysis/tests for all five Flutter apps. It does not modify existing V13/V22/V24 directories, existing volumes, private fixtures, or production accounts. It does not generate APKs. See the generated Downloads verification report. A failed/blocked result is not a pass.
Optional -ReleaseOrigin https://your-client-approved-host invokes the signed Android workflow only after passed checks; client-controlled upload keys are requested locally. Never use placeholder or local domains. No key material in source or handover ZIP.

## Release handoff
Client creates/owns cloud VPS and domain, Google Play Console, Apple Developer, verified SMTP and (where needed) Maps/Firebase/Razorpay business accounts. Client grants least-privilege access; developer never needs their account passwords.
1. Run local Windows checks. Fix all failures before building any candidate.
2. On client VPS, copy .env.public.example to .env.public, fill credentials privately and restrict permissions. Review the policy pages with client and fill all REPLACE placeholders. Restore only an authorized, frozen private PostgreSQL snapshot to a new empty cloud DB using restore-new-cloud-db.sh; compare counts and test recovery. deploy-public.sh starts a paused public candidate after approval. This is NOT commerce activation.
3. Verify HTTPS, cert, health, PostgreSQL and Redis. Test with staging accounts; no real money or customer data for initial QA.
4. For Android, run Build-V22-AAB.ps1 in the staged project with -ApiOrigin (real approved HTTPS origin). The script produces separate verified signatures and SHA256 hashes, prompts for each private upload key, and never publishes. The name of the script is historical. Keep keys private, under client control; reuse registered keys if app already exists. Review the client-owned Play Console app identity before first upload.
5. For iOS, use macOS/Xcode, client-owned Apple team, configure signing and run build-ios-candidate.sh with the same HTTPS origin. Review signing, permissions, privacy declarations and physical-device behavior.
6. Create five separate app records, upload signed candidates to internal testing tracks, complete accurate store listings, screenshots, support contact, privacy and data safety, account deletion, content ratings, permissions and review credentials. Follow current console requirements for closed tests and production access. Do not submit for public production until real functionality, security and operator acceptance has been proven.
   - Google Play: https://play.google.com/console
   - Google release help: https://support.google.com/googleplay/android-developer/answer/9859348
   - Google testing requirements: https://support.google.com/googleplay/android-developer/answer/14151465
   - Apple review submission: https://developer.apple.com/help/app-store-connect/manage-submissions-to-app-review/submit-an-app

## Still outstanding (NOT simply client account creation)
- **Developer engineering still required:** live Razorpay UPI intent/QR checkout capture tied to actual order allocation, refunds and reconciliation; real merchant and rider payout scheduling and verified KYC/bank ownership; live phone authentication (current phone flow intentionally restricted to a pilot number); audited data deletion execution; performance/security review, production migration test, full real-device acceptance, GPS/push configuration and tests. Existing payment QR and payout simulations are intentionally test-only; current fulfillment is COD and production ordering is gated. Never disable gates just to get store approval.
- **Client decisions/access:** legal/business approvals, provider accounts, hosting, operational SLAs, payout rules, authorized merchant inventory, policy review, signing/store permissions.
- **Shared launch:** deploy staged backend and verify integrations with client-provided sandbox/live accounts; signed builds and store approvals, pilot acceptance, monitored rollout. No public store release, signed AAB/IPA, real payout or actual client-data restore was performed here.

## Evidence
Prior local user log (V24 branding) confirmed all five debug installations and foreground launches; it is not evidence of a V25 release build or end-to-end checkout. See backend-tests.txt for the fresh independent Python regression output. Flutter, Android signing tools, Docker/PostgreSQL and macOS/Xcode are not present in this execution environment. The new mobile UI and database fix therefore require verification on the developer machine.
