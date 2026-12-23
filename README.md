<div align="center">

# DEALBASKET

### Enterprise Hyperlocal Commerce & Multi-Store Delivery Platform

**Discover Local. Shop Smarter. Deliver Efficiently.**

![Version](https://img.shields.io/badge/Version-V25-166534?style=for-the-badge)
![Mobile Apps](https://img.shields.io/badge/Mobile_Applications-5-2563EB?style=for-the-badge)
![Tests](https://img.shields.io/badge/Automated_Tests-87_Passed-success?style=for-the-badge)
![Status](https://img.shields.io/badge/Status-Developer_Handover-orange?style=for-the-badge)

![Flutter](https://img.shields.io/badge/Flutter-02569B?logo=flutter&logoColor=white)
![Dart](https://img.shields.io/badge/Dart-0175C2?logo=dart&logoColor=white)
![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-DC382D?logo=redis&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)

[Overview](#overview) |
[Applications](#application-ecosystem) |
[Features](#core-features) |
[Architecture](#architecture) |
[Testing](#verification-results) |
[Deployment](#deployment)

</div>

---

## Overview

DealBasket is a hyperlocal multi-vendor commerce platform
connecting customers, merchants, individual stores,
delivery partners and marketplace administrators.

The platform supports nearby store discovery, merchant-managed
inventory and independent simultaneous orders across multiple
retail stores.

## Application Ecosystem

| Application | Function |
|---|---|
| DealBasket | Customer shopping and order tracking |
| DealBasket Merchant | Business, inventory and branch management |
| DealBasket Store | Branch operations and order fulfillment |
| DealBasket Delivery Partner | Rider onboarding and deliveries |
| DealBasket Admin | Marketplace administration and approvals |

All five applications are independently configured Flutter
applications connected to a shared backend.

## Core Features

### Customer

- Location-based store discovery
- Product search and offers
- Multi-store shopping
- Independent shopping carts and orders
- Order tracking
- Cash-on-delivery workflow
- Customer authentication

### Merchant

- Business onboarding
- Multiple branch management
- Excel inventory upload
- Product pricing and stock management
- Inventory validation
- Merchant settlement test workflows

### Store

- Independent branch access
- Inventory management
- Incoming order management
- Packing and dispatch

### Delivery Partner

- Rider onboarding and profile management
- Assigned deliveries
- Order status updates
- Delivery tracking workflows
- Earnings and settlement test records

### Admin

- User and partner administration
- Merchant and rider approvals
- Marketplace monitoring
- Order oversight
- Settlement administration workflows

## Architecture

Five Flutter mobile applications communicate with a shared
FastAPI backend through REST APIs.

- Authentication and role-based authorization
- Merchant inventory management
- Multi-store order management
- Delivery management
- Payment and settlement test workflows
- PostgreSQL and PostGIS persistence
- Redis caching
- Dockerized infrastructure

## Technology Stack

| Layer | Technology |
|---|---|
| Mobile | Flutter and Dart |
| Backend | Python and FastAPI |
| Database | PostgreSQL and PostGIS |
| Cache | Redis |
| Infrastructure | Docker and Docker Compose |
| Inventory | Excel and CSV |
| Version Control | Git and GitHub |
| Distribution | Android and iOS release workflows |

## Repository Structure

    DealBasket/
    ├── backend/
    ├── mobile/
    │   ├── dealbasket_customer/
    │   ├── dealbasket_merchant/
    │   ├── dealbasket_store/
    │   ├── dealbasket_delivery/
    │   └── dealbasket_admin/
    ├── web/
    ├── scripts/
    ├── handover/
    ├── public-policy/
    ├── .github/
    ├── Dockerfile
    ├── compose.yaml
    ├── compose.public.yaml
    ├── HANDOVER.md
    └── README.md

## Verification Results

| Component | Verified Result |
|---|---|
| Backend | 69/69 tests passed |
| Customer App | 2/2 tests passed |
| Merchant App | 5/5 tests passed |
| Store App | 3/3 tests passed |
| Delivery Partner App | 4/4 tests passed |
| Admin App | 4/4 tests passed |
| PostgreSQL migration rehearsal | Passed |
| PostgreSQL backup and restore rehearsal | Passed |
| Redis verification | Passed |

### Total: 87 Automated Tests Passed

These results represent local development verification.
They are not production or app store certification.

## Local Development

The following URLs are available when the isolated fixture
backend is running:

| Application | URL |
|---|---|
| Customer | http://localhost:8022 |
| Merchant | http://localhost:8022/merchant |
| Store | http://localhost:8022/store |
| Delivery | http://localhost:8022/rider |
| Admin | http://localhost:8022/admin |
| API Health | http://localhost:8022/api/health |

## Deployment

The project includes cloud deployment configuration,
Android signing workflows and iOS release preparation.

Production deployment requires client-controlled hosting,
a permanent HTTPS domain, secure credentials and
verified business provider accounts.

## Security

The V25 handover excludes private signing keys,
production credentials and private database backups.

Production security assessment and physical-device
acceptance must be completed before public launch.

## Release Status

### Verified

- Five independent application source projects
- Automated backend and Flutter testing
- PostgreSQL migration and recovery rehearsal
- Separate Android application identities
- Mobile branding
- Developer handover documentation

### Pending Production Requirements

- Permanent cloud deployment
- Live authentication verification
- Live UPI payments and refund integration
- Automated merchant and rider payouts
- Production security and performance verification
- Signed Android AAB and iOS release verification
- Public application store publication

## Documentation

- [Developer Handover](HANDOVER.md)
- [Backend Test Results](backend-tests.txt)
- [Enterprise Documentation](README_ENTERPRISE.md)
- [Previous Version](README-V13-REFERENCE.md)

Use the original V25 handover ZIP for the supplied
PowerShell developer verification installer.

---

<div align="center">

### Developed by Karthik Polasi

**DealBasket | Full-Stack Mobile Commerce Platform**

[GitHub Profile](https://github.com/karthikpolasi1818-cmyk)

</div>
