# DealBasket V27 Cloud Candidate

## Cloud backend

https://dealbasket-v26-api.onrender.com

## Infrastructure

- Render FastAPI V26 backend
- Neon PostgreSQL/PostGIS
- Upstash Redis
- Five native Flutter applications

## Installer checks

- Cloud health and readiness checked
- Local PostgreSQL archive created
- PostgreSQL archive listing validated
- Five Flutter apps configured for HTTPS
- Flutter analysis and tests completed
- Five Android debug APKs built

## Release gates

- Existing database migration requires staging validation
- Cloud database backup required before migration
- Firebase OTP and push configuration required
- Maps and routing configuration required
- Production Android signing required
- iOS build requires macOS and Xcode
- Real-device acceptance testing required
- Live payments remain disabled
- No automatic app-store publication
- Render free-tier cold starts remain a limitation
