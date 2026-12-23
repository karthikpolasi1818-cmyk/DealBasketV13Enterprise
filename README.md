# DealBasket V25

## Enterprise Hyperlocal Commerce and Multi-Store Delivery Platform

DealBasket provides five independent Flutter mobile applications
connected to a shared marketplace backend.

### Applications

- DealBasket Customer
- DealBasket Merchant
- DealBasket Store
- DealBasket Delivery Partner
- DealBasket Admin

### Technology Stack

- Flutter and Dart
- Python and FastAPI
- PostgreSQL and PostGIS
- Redis
- Docker and Docker Compose
- Android and iOS release workflows

### Verified Developer Testing

- 69 backend automated tests passed
- 18 Flutter automated tests passed
- PostgreSQL migration and recovery passed
- Five application source analysis checks passed

### Marketplace Features

- Multi-store ordering
- Merchant Excel inventory management
- Store branch management
- Role-based authentication
- Delivery partner operations
- Order tracking
- Cash on delivery
- Test-mode payment and settlement workflows

### Release Status

Tested developer handover candidate.

Live payment integrations, production deployment, signed store
builds and public store publication remain pending.

### Documentation

- [Developer HandOver](HANDOVER.md)
- [Backend Test Results](backend-tests.txt)
- [Previous Documentation](README-V13-REFERENCE.md)

The original Windows preparation script is included under handover/.
Use it with the original V25 ZIP directory structure.

Never commit private credentials, signing keys or customer databases.
