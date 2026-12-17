# PartSync — Repository Folder Structure

This document defines the exact directory and file layout for the PartSync modular monolith. Both `backend/` and `frontend/` are independently runnable from the repository root.

```text
SpareSync/
├── .gitignore
├── README.md
├── docs/
│   ├── architecture.md
│   ├── database-schema.md
│   ├── api-contracts.md
│   ├── data-models.md
│   ├── folder-structure.md
│   ├── development-workflow.md
│   └── ui-pages.md
│
├── backend/
│   ├── .env.example
│   ├── requirements.txt
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── env.py
│   │   ├── script.py.mako
│   │   └── versions/                  # Database migrations (Dev 1 initializes)
│   ├── scripts/
│   │   └── seed_demo_data.py          # Synthetic demo data seeder (Dev 4 owns)
│   ├── tests/
│   │   ├── conftest.py
│   │   ├── test_auth.py
│   │   ├── test_imports_normalization.py
│   │   ├── test_search_compatibility.py
│   │   └── test_procurement.py
│   └── app/
│       ├── __init__.py
│       ├── main.py                    # FastAPI app factory, CORS, router registration
│       ├── core/
│       │   ├── __init__.py
│       │   ├── config.py              # Pydantic Settings reading .env
│       │   ├── security.py            # JWT encode/decode, Argon2/bcrypt hashing
│       │   ├── exceptions.py          # Standard HTTP/domain exceptions & error codes
│       │   └── pagination.py          # Shared pagination request/response helpers
│       ├── db/
│       │   ├── __init__.py
│       │   ├── base.py                # SQLAlchemy DeclarativeBase + common mixins
│       │   ├── session.py             # Engine & SessionLocal dependency
│       │   └── models.py              # Central import of all ORM models for Alembic
│       └── modules/
│           ├── auth/                  # Dev 1
│           │   ├── __init__.py
│           │   ├── models.py          # User ORM model
│           │   ├── schemas.py
│           │   ├── service.py
│           │   ├── dependencies.py    # get_current_user, require_roles
│           │   └── router.py
│           ├── organizations/         # Dev 1
│           │   ├── __init__.py
│           │   ├── models.py          # Organization, VerificationLog ORM models
│           │   ├── schemas.py
│           │   ├── service.py
│           │   └── router.py
│           ├── analytics/             # Dev 1
│           │   ├── __init__.py
│           │   ├── schemas.py
│           │   ├── service.py
│           │   └── router.py
│           ├── normalization/         # Dev 2
│           │   ├── __init__.py
│           │   ├── models.py          # Part, PartAlias ORM models
│           │   ├── schemas.py
│           │   ├── rules.py           # Deterministic token/part-number normalizers
│           │   ├── service.py
│           │   └── router.py
│           ├── inventory/             # Dev 2
│           │   ├── __init__.py
│           │   ├── models.py          # Inventory ORM model
│           │   ├── schemas.py
│           │   ├── service.py
│           │   └── router.py
│           ├── imports/               # Dev 2
│           │   ├── __init__.py
│           │   ├── models.py          # InventoryImport ORM model
│           │   ├── schemas.py
│           │   ├── parser.py          # Pandas / OpenPyXL Excel & CSV parser
│           │   ├── service.py
│           │   └── router.py
│           ├── search/                # Dev 3
│           │   ├── __init__.py
│           │   ├── schemas.py
│           │   ├── service.py         # Exact + FTS + pg_trgm + attribute filters
│           │   └── router.py
│           ├── compatibility/         # Dev 3
│           │   ├── __init__.py
│           │   ├── schemas.py
│           │   ├── engine.py          # Spec diff & classification rules
│           │   ├── service.py
│           │   └── router.py
│           ├── geospatial/            # Dev 3
│           │   ├── __init__.py
│           │   ├── schemas.py
│           │   ├── service.py         # PostGIS distance & composite ranking
│           │   └── router.py
│           └── procurement/           # Dev 4
│               ├── __init__.py
│               ├── models.py          # PartRequest, SupplierOffer, Reservation, Transaction, Notification
│               ├── schemas.py
│               ├── service.py         # Transactional reservation & workflow state machine
│               └── router.py
│
└── frontend/
    ├── .env.local.example
    ├── package.json
    ├── tsconfig.json
    ├── next.config.ts
    ├── tailwind.config.ts
    ├── components.json                # shadcn/ui configuration
    └── src/
        ├── app/
        │   ├── layout.tsx             # Root layout + font + providers
        │   ├── page.tsx               # Landing / redirect to dashboard or login
        │   ├── (auth)/
        │   │   ├── login/page.tsx     # Dev 1
        │   │   └── register/page.tsx  # Dev 1
        │   └── (dashboard)/
        │       ├── layout.tsx         # Authenticated sidebar + topbar shell (Dev 1)
        │       ├── dashboard/page.tsx # Role-aware overview + Recharts KPIs (Dev 1)
        │       ├── search/page.tsx    # Hybrid Search + Map + Compatibility (Dev 3)
        │       ├── inventory/
        │       │   ├── page.tsx       # Org inventory table & stock CRUD (Dev 2)
        │       │   └── import/page.tsx# Excel/CSV upload & normalization preview (Dev 2)
        │       ├── parts/
        │       │   └── [id]/page.tsx  # Canonical part detail & compatibility (Dev 2/3)
        │       ├── requests/
        │       │   ├── page.tsx       # Procurement requests list & create (Dev 4)
        │       │   └── [id]/page.tsx  # Request detail, offers & accept/reserve (Dev 4)
        │       ├── reservations/page.tsx # Active reservations & transaction log (Dev 4)
        │       ├── organization/page.tsx # Org profile & location settings (Dev 1)
        │       └── admin/page.tsx     # Network admin verification & oversight (Dev 1)
        ├── components/
        │   ├── ui/                    # shadcn/ui primitives
        │   ├── layout/                # Sidebar, Topbar, NotificationBell (Dev 1/4)
        │   ├── search/                # SearchFilters, ResultTable, CompatibilityModal (Dev 3)
        │   ├── map/                   # LeafletMap wrapper (dynamic SSR-disabled) (Dev 3)
        │   ├── inventory/             # ImportDropzone, ColumnMapper, StockForm (Dev 2)
        │   ├── procurement/           # RequestModal, OfferTable, ReservationCard (Dev 4)
        │   └── charts/                # Recharts KPI widgets (Dev 1)
        ├── lib/
        │   ├── api-client.ts          # Fetch wrapper with JWT header & error handling
        │   ├── auth.ts                # Token storage & session helpers
        │   └── utils.ts               # Formatting, distance, freshness helpers
        └── types/
            └── api.ts                 # Shared TypeScript interfaces matching data-models.md
```

---

## Key Structure Conventions

1. **No Nested Micro-Repos:** `backend/` and `frontend/` share one Git repository.
2. **Dynamic Leaflet Import:** All Leaflet components in `frontend/src/components/map/` must be loaded with `next/dynamic(..., { ssr: false })` because Leaflet requires `window`.
3. **ORM Model Discovery:** Every module's `models.py` must be imported into `backend/app/db/models.py` so Alembic `autogenerate` detects all 12 tables consistently.
4. **Environment Files:** Only `.env.example` and `.env.local.example` are committed to Git. Actual `.env` and `.env.local` files are gitignored.
