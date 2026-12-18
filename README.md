# PartSync — Industrial Spare Parts Intelligence Network

PartSync is a shared industrial spare-parts discovery, compatibility, and procurement network connecting **Factories**, **Suppliers/Dealers**, **Repair Shops**, and **Network Administrators**. Organizations upload disconnected Excel/CSV inventories, which PartSync normalizes into canonical part identities, evaluates for technical compatibility, surfaces geospatially via PostGIS, and enables safe, atomic stock reservations.

---

## System Architecture

```mermaid
flowchart LR
    UI["Next.js 15 Frontend<br/>(TypeScript, Tailwind, shadcn/ui)"] -->|REST + JWT /api/v1| API["FastAPI Modular Monolith"]
    subgraph Backend Modules
        API --> Auth["Auth & RBAC"]
        API --> Orgs["Organizations & Admin"]
        API --> Imports["Excel/CSV Import & Normalization"]
        API --> Search["Hybrid Search & Compatibility"]
        API --> Geo["Geospatial Discovery (PostGIS)"]
        API --> Proc["Procurement (RFQs, Quotes, POs)"]
        API --> Log["Logistics, Shipments & Stock Lock"]
        API --> Notif["Notifications"]
    end
    Backend Modules --> DB[("PostgreSQL 17 + PostGIS + pg_trgm + FTS")]
```

---

## Technology Stack

- **Frontend:** Next.js 15 (App Router), React 19, TypeScript, Tailwind CSS, shadcn/ui, Lucide Icons
- **Backend:** Python 3.11+ (tested on 3.13), FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, Pandas, OpenPyXL
- **Database:** PostgreSQL 15+ (tested on 17.10) with **PostGIS**, **Full-Text Search**, and **`pg_trgm`**
- **Authentication:** JWT (`HS256`) + Argon2/bcrypt password hashing + RBAC + organization isolation

---

## Prerequisites (Windows, No Docker)

1. **PostgreSQL 15+** (e.g., PostgreSQL 17) with **PostGIS** installed (via Stack Builder or the OSGeo PostGIS Windows bundle)
2. **Python 3.11+**
3. **Node.js 20 LTS+** & **npm**
4. **Git**

---

## Windows PowerShell Setup Instructions

### 1. Database Setup & Migrations
Ensure PostgreSQL is running locally with PostGIS installed, then create the database:
```powershell
psql -U postgres -c "CREATE DATABASE partsync_dev;"
```

### 2. Backend Setup & Startup
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env with your DATABASE_URL and a strong JWT_SECRET_KEY
alembic upgrade head
alembic current
uvicorn app.main:app --reload --port 8000
```

### 3. Frontend Setup & Startup
```powershell
cd frontend
npm install
Copy-Item .env.local.example .env.local
# Ensure NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api/v1
npm run dev
```

Open `http://localhost:3000/login` (or `http://localhost:3000/dashboard`).

---

## Environment Variables

Never commit `.env` or `.env.local` files.

### `backend/.env` (from `backend/.env.example`)
- `APP_NAME=PartSync API`
- `APP_ENV=development`
- `DEBUG=true`
- `DATABASE_URL=postgresql+psycopg://postgres:<password>@localhost:5432/partsync_dev`
- `JWT_SECRET_KEY=<generate-strong-random-secret>`
- `JWT_ALGORITHM=HS256`
- `ACCESS_TOKEN_EXPIRE_MINUTES=60`
- `CORS_ORIGINS=http://localhost:3000`

### `frontend/.env.local` (from `frontend/.env.local.example`)
- `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api/v1`

---

## Synthetic Demo Data Setup (Nagpur `6205-2RS` Scenario)

All demo records are clearly labelled `is_synthetic=True` and use `.demo.partsync.example.com` accounts.

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python scripts/seed_nagpur_demo.py          # Reset & seed Nagpur demo data
python scripts/seed_nagpur_demo.py --reset  # Remove synthetic demo data only
```

| Organization | Role / Location | Demo Login (`DemoPass!2026`) | Seeded Stock |
|---|---|---|---|
| **Factory Alpha (MIHAN Demo)** | Factory — MIHAN, Nagpur | `buyer@alpha-mihan.demo.partsync.example.com` | 0 units `6205-2RS` |
| **Factory Beta (Hingna MIDC Demo)** | Factory — Hingna, Nagpur | `ops@beta-hingna.demo.partsync.example.com` | 3 units `6205-2RS` |
| **Industrial Supplies (Butibori Demo)** | Supplier — Butibori, Nagpur | `sales@butibori-supplies.demo.partsync.example.com` | 8 units `6205-2RS`, 6 units `6205-ZZ` |
| **Network Governance (Demo)** | Network Admin | `admin.demo.partsync.example.com` | — |

---

## Running Tests

### Backend (`pytest`)
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pytest -q
```

### Frontend (TypeScript, ESLint, Production Build)
```powershell
cd frontend
npx tsc --noEmit
npm run lint
npm run build
```

---

## API Documentation Links

With the backend running on `http://localhost:8000`:
- **Swagger UI:** `http://localhost:8000/docs`
- **ReDoc:** `http://localhost:8000/redoc`
- **OpenAPI JSON:** `http://localhost:8000/openapi.json`
- **Health Check:** `http://localhost:8000/api/v1/health`

---

## Technical Blueprint Documentation

| Document | Description |
|---|---|
| [Architecture](docs/architecture.md) | Modular monolith design and core flows |
| [Database Schema](docs/database-schema.md) | PostgreSQL/PostGIS tables, UUID keys, constraints, indexes |
| [API Contracts](docs/api-contracts.md) | REST endpoints (`/api/v1`), schemas, auth, error cases |
| [Phase 8 Integration Report](docs/phase-8-integration-report.md) | Full Phase 8 integration & regression validation |
| [Phase 9 Presentation & Demo Script](docs/phase-9-presentation-and-demo-script.md) | Hackathon pitch outline & live 4-minute demo script |
