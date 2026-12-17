# PartSync — Industrial Spare Parts Intelligence Network

PartSync is a shared industrial spare-parts discovery and procurement network connecting **Factories**, **Suppliers/Dealers**, **Repair Shops**, and **Network Administrators**. Organizations upload disconnected Excel/CSV inventories, which PartSync normalizes into canonical part identities, evaluates for technical compatibility, surfaces geospatially on an interactive map, and enables safe, atomic stock reservations.

---

## Architecture & Tech Stack

- **Architecture:** Modular Monolith (independently runnable FastAPI backend + Next.js frontend)
- **Frontend:** Next.js (App Router), TypeScript, Tailwind CSS, shadcn/ui, Leaflet, Recharts
- **Backend:** Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy, Alembic, Pandas, OpenPyXL
- **Database:** PostgreSQL 15+ with **PostGIS**, **Full-Text Search**, and **`pg_trgm`**
- **Auth:** JWT + Argon2/bcrypt password hashing

---

## Prerequisites (No Docker)

Install the following directly on your Windows machine (or use a shared remote PostgreSQL dev database):

1. **PostgreSQL 15+** with **PostGIS** enabled
2. **Python 3.11+**
3. **Node.js 20 LTS+** & **npm**
4. **Git**

---

## Initial Setup (Windows PowerShell)

### 1. Initialize a Fresh PostgreSQL + PostGIS Database
1. Ensure PostgreSQL 15+ is running locally and **PostGIS** is installed via PostgreSQL Stack Builder (Spatial Extensions).
2. Create a fresh database (do not drop an existing database with data):
```powershell
psql -U postgres -c "CREATE DATABASE partsync_dev;"
```
3. Run Alembic migrations (automatically enables `pgcrypto`, `postgis`, `pg_trgm` and creates all 12 tables, FKs, indexes, and constraints):
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
Copy-Item .env.example .env
# Update .env with your DATABASE_URL and JWT_SECRET_KEY
alembic upgrade head
alembic current
```
4. Verify the 12 tables exist:
```powershell
psql -U postgres -d partsync_dev -c "\dt"
```

### 2. Backend Setup (PowerShell)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Update .env with your DATABASE_URL and JWT_SECRET_KEY
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```
Health check: `http://localhost:8000/health` and `http://localhost:8000/api/v1/health`

### 3. Frontend Setup (PowerShell)
```powershell
cd frontend
npm install
Copy-Item .env.local.example .env.local
# Ensure NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api/v1
npm run dev
```
Open `http://localhost:3000/dashboard` to verify live frontend-to-backend-to-PostgreSQL connectivity.

---

## Environment Variables

Never commit `.env` or `.env.local` files.

### `backend/.env`
- `DATABASE_URL=postgresql+psycopg://postgres:<password>@localhost:5432/partsync_dev`
- `JWT_SECRET_KEY=<generate-strong-random-secret>`
- `JWT_ALGORITHM=HS256`
- `ACCESS_TOKEN_EXPIRE_MINUTES=60`
- `CORS_ORIGINS=http://localhost:3000`

### `frontend/.env.local`
- `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api/v1`

---

## Technical Blueprint Documentation

| Document | Description |
|---|---|
| [Architecture](docs/architecture.md) | Modular monolith design, system diagram, core flows, 4-developer ownership |
| [Database Schema](docs/database-schema.md) | All 12 PostgreSQL/PostGIS tables, UUID keys, constraints, indexes |
| [API Contracts](docs/api-contracts.md) | REST endpoints (`/api/v1`), schemas, auth, error cases |
| [Data Models](docs/data-models.md) | Shared Pydantic/TypeScript structures and enums |
| [Folder Structure](docs/folder-structure.md) | Exact `backend/` and `frontend/` directory layout |
| [Development Workflow](docs/development-workflow.md) | Windows PowerShell setup, Git branching, migrations, testing |
| [UI Pages](docs/ui-pages.md) | Industrial SaaS design rules, page inventory, Nagpur demo UX |
