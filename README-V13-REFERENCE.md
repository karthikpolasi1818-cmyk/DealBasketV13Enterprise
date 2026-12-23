<div align="center">

# DEALBASKET

### Enterprise Hyperlocal Commerce & Multi-Store Delivery Platform

**Discover Local. Compare Prices. Order Smarter.**

![Version](https://img.shields.io/badge/Version-13.0-2563EB?style=for-the-badge)
![Architecture](https://img.shields.io/badge/Architecture-Enterprise-111827?style=for-the-badge)
![Status](https://img.shields.io/badge/Status-Pilot_Development-orange?style=for-the-badge)

![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-000000?style=flat-square&logo=nextdotjs)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-7.4-DC382D?style=flat-square&logo=redis&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white)

---

[Overview](#overview) |
[Features](#core-features) |
[Architecture](#system-architecture) |
[Installation](#installation) |
[Roadmap](#development-roadmap)

</div>

## Overview

DealBasket is an enterprise-oriented hyperlocal commerce
platform designed to connect customers, local retailers,
delivery partners and marketplace operators through a
unified digital ecosystem.

Unlike conventional single-store shopping platforms,
DealBasket is designed to support product discovery,
price comparison, multi-store shopping and independent
simultaneous orders.

Version 13 introduces a PostgreSQL/PostGIS and Redis
architecture, authorized inventory integrations,
transactional order processing and operational
readiness monitoring.

## Business Objectives

- Connect local retailers with digital customers.
- Enable product-first shopping across multiple stores.
- Support transparent product and price comparisons.
- Reduce dependency on manual inventory management.
- Enable independent simultaneous order fulfillment.
- Support scalable hyperlocal commerce operations.
- Target 10-15 minute delivery in eligible service zones.

Delivery targets depend on verified stock, retailer
preparation time, rider availability and route estimates.

## Core Features

### Customer Experience

- Location-based retailer discovery.
- Product-first shopping experience.
- Multi-store shopping carts.
- Independent simultaneous orders.
- Full product catalog with offers and regular products.
- Product search and price comparison.
- Cash on Delivery checkout.
- Order status and delivery tracking workflows.

### Retailer Management

- Retailer registration and approval.
- Merchant onboarding and agreements.
- Product and inventory management.
- Authorized CSV inventory synchronization.
- Store-specific POS inventory integration.
- Order acceptance and fulfillment workflows.
- Commission and settlement management foundations.

### Administration

- Centralized marketplace administration.
- Retailer verification and approval.
- Service-zone management.
- Order and inventory oversight.
- Integration configuration.
- Operational health monitoring.
- Role-based platform access.

### Delivery Operations

- Delivery partner workflows.
- Rider allocation.
- GPS tracking support.
- Delivery status management.
- Delivery OTP verification.
- Serviceability validation.

## System Architecture

```mermaid
flowchart TD
    C[Customer Application]
    R[Retailer Dashboard]
    A[Admin Dashboard]
    D[Delivery Dashboard]

    C --> API
    R --> API
    A --> API
    D --> API

    API[FastAPI Application Layer]

    API --> AUTH[Authentication and Authorization]
    API --> CAT[Catalog and Inventory]
    API --> ORD[Order Management]
    API --> DEL[Delivery Operations]
    API --> INT[Integration Services]

    AUTH --> DB
    CAT --> DB
    ORD --> DB
    DEL --> DB

    DB[(PostgreSQL and PostGIS)]
    API --> REDIS[(Redis)]

    INT --> MAPS[Google Maps]
    INT --> POS[Authorized Retailer POS]
    INT --> CSV[CSV Inventory]
    INT -.-> PAY[Razorpay Sandbox]
    INT -.-> ONDC[Optional ONDC Bridge]
```

External integrations require separate configuration
and authorization. Dashed connections represent optional
integrations that are not active in the current environment.

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js, TypeScript, JavaScript, HTML, CSS |
| Backend | Python 3.12, FastAPI |
| Database | PostgreSQL 16 |
| Geospatial | PostGIS 3.4 |
| Distributed State | Redis 7.4 |
| Containerization | Docker, Docker Compose |
| Reverse Proxy | Caddy |
| Maps | Google Maps Platform |
| Inventory | Authorized POS API, CSV |
| Payments | COD, optional Razorpay sandbox |
| Automation | PowerShell, GitHub Actions |
| Testing | Python backend and frontend verification scripts |

## Enterprise Capabilities

| Capability | Description |
|---|---|
| Transactional Database | PostgreSQL-based persistent storage |
| Geospatial Operations | PostGIS location infrastructure |
| Distributed Rate Limiting | Redis-backed request controls |
| Inventory Synchronization | Authorized retailer data ingestion |
| Authentication | Hardened password and token handling |
| Container Security | Non-root execution and privilege restrictions |
| Observability | Health and readiness endpoints |
| Database Migration | V12 SQLite to PostgreSQL migration tooling |
| Backup | Database backup and verification tooling |
| HTTPS | Optional Caddy TLS configuration |
| CI/CD | GitHub Actions verification workflow |

## Project Structure

```text
DealBasketV13Enterprise/
|
|-- .github/
|   `-- workflows/
|       `-- verify.yml
|
|-- backend/
|   |-- app/
|   |   |-- main.py
|   |   |-- db.py
|   |   |-- postgres.py
|   |   |-- hardening.py
|   |   |-- platform.py
|   |   |-- integrations.py
|   |   |-- maps_provider.py
|   |   |-- launch.py
|   |   |-- launch_api.py
|   |   |-- partner_admin.py
|   |   |-- payment_sandbox.py
|   |   `-- migrate_v12.py
|   |
|   |-- tests/
|   |-- requirements.txt
|   `-- requirements-enterprise.txt
|
|-- web/
|   |-- app/
|   |-- public/
|   |-- package.json
|   `-- next.config.ts
|
|-- scripts/
|   |-- Backup-V13.ps1
|   |-- Test-Postgres.ps1
|   |-- Test-V13.ps1
|   |-- backend.ps1
|   |-- frontend.ps1
|   `-- pos-feed.py
|
|-- Dockerfile
|-- compose.yaml
|-- compose.tls.yaml
|-- Caddyfile
|-- Install-And-Start.ps1
|-- README_ENTERPRISE.md
|-- README_LIVE.md
`-- README.md
```

## Installation

### Prerequisites

- Windows 10 or Windows 11
- Docker Desktop with WSL2
- Git
- PowerShell
- Internet connection for dependency installation

### Clone Repository

```powershell
git clone https://github.com/karthikpolasi1818-cmyk/DealBasketV13Enterprise.git

cd DealBasketV13Enterprise
```

### Start Docker Desktop

Ensure the Docker engine is running.

```powershell
docker info
```

### Install and Launch

```powershell
powershell -ExecutionPolicy Bypass -File .\Install-And-Start.ps1
```

Follow the installer prompts to configure the environment
and initialize the application.

## Environment Configuration

Create or configure the local `.env` file.

```env
DB_PASSWORD=<strong-random-password>
REDIS_PASSWORD=<strong-random-password>
DEALBASKET_SECRET=<strong-random-secret>

DEALBASKET_ENV=pilot

DEALBASKET_MAPS_KEY=

DEALBASKET_RAZORPAY_TEST_KEY=
DEALBASKET_RAZORPAY_TEST_SECRET=
DEALBASKET_RAZORPAY_TEST_WEBHOOK_SECRET=
```

Never commit actual API keys, database credentials,
payment credentials or customer information.

## Application Endpoints

| Service | Local URL |
|---|---|
| Customer Application | http://localhost:3011 |
| Backend API | http://localhost:8011 |
| Swagger Documentation | http://localhost:8011/docs |
| Health Endpoint | http://localhost:8011/api/health |
| Readiness Endpoint | http://localhost:8011/api/ready |

## Runtime Verification

```powershell
Invoke-RestMethod http://127.0.0.1:8011/api/health

Invoke-RestMethod http://127.0.0.1:8011/api/ready
```

### Verified V13 Local Runtime

| Component | Status |
|---|---|
| Backend | Healthy |
| Application Version | enterprise-v13 |
| Database | PostgreSQL/PostGIS |
| Database Readiness | Passed |
| Redis Connectivity | Passed |
| Overall Readiness | Passed |
| Runtime Mode | Real |
| Catalog Mode | Full |
| Payment Mode | COD only |

These results confirm local infrastructure readiness,
not complete commercial production readiness.

## Integration Status

| Integration | Current Status |
|---|---|
| PostgreSQL/PostGIS | Running |
| Redis | Running |
| CSV Inventory | Implemented |
| Authorized POS Push | Implemented |
| Cash on Delivery | Enabled |
| Google Maps | Configuration required |
| Razorpay Sandbox | Configuration required |
| ONDC Bridge | Disabled |
| ONDC Checkout | Not enabled |
| Live Retailer Inventory | Partner onboarding required |
| Public Deployment | Pending |

## Testing

### PostgreSQL Smoke Tests

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Test-Postgres.ps1
```

### Enterprise Verification

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Test-V13.ps1
```

### Container Monitoring

```powershell
docker compose ps

docker compose logs --tail=100
```

## Security and Privacy

DealBasket V13 includes infrastructure and application
security foundations:

- Hardened authentication.
- Role-based access controls.
- Distributed rate limiting.
- Non-root container execution.
- Environment-based credential management.
- Authorized retailer inventory access.
- Database backup tooling.
- Optional HTTPS configuration.

Independent security testing, privacy compliance review
and production infrastructure validation are required
before commercial deployment.

## Development Roadmap

### Phase 1 - Core Marketplace

- [x] Customer shopping interface
- [x] Multi-store ordering foundations
- [x] Retailer management
- [x] Administration dashboard
- [x] Delivery workflows

### Phase 2 - Enterprise Infrastructure

- [x] PostgreSQL/PostGIS architecture
- [x] Redis integration
- [x] Docker containerization
- [x] Health and readiness monitoring
- [x] Database migration tooling
- [x] Authorized inventory integration

### Phase 3 - Live Commercial Integrations

- [ ] Configure Google Maps
- [ ] Onboard verified retail partners
- [ ] Validate live inventory synchronization
- [ ] Complete end-to-end real order testing
- [ ] Configure payment gateway
- [ ] Validate rider operations

### Phase 4 - Production Launch

- [ ] Public cloud deployment
- [ ] Production domain and HTTPS
- [ ] Security audit
- [ ] Load and performance testing
- [ ] Disaster recovery validation
- [ ] Commercial pilot launch

### Phase 5 - Future Expansion

- [ ] Android and iOS applications
- [ ] AI-powered basket optimization
- [ ] Demand forecasting
- [ ] Intelligent delivery optimization
- [ ] Dynamic retailer recommendations
- [ ] ONDC production integration
- [ ] Multi-city expansion

## Documentation

- [Enterprise Documentation](README_ENTERPRISE.md)
- [Live Integration Documentation](README_LIVE.md)
- [Docker Configuration](compose.yaml)
- [CI/CD Verification](.github/workflows/verify.yml)

## Developer

**Karthik Polasi**

Project Developer | AI Systems Engineering

[GitHub Profile](https://github.com/karthikpolasi1818-cmyk)

## Usage Notice

This repository contains a marketplace platform under
active development. Commercial use, redistribution and
deployment are subject to applicable ownership,
licensing and client agreements.

---

<div align="center">

### DEALBASKET ENTERPRISE

**Connecting Local Commerce Through Technology**

Version 13.0 | Enterprise Edition | 2026

</div>