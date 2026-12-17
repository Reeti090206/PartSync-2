# PartSync — Development Workflow & Team Coordination

## 1. Environment & Tooling Rules

- **Operating System:** Windows (PowerShell 5.1 / 7+).
- **No Docker:** Do not create `Dockerfile` or `docker-compose.yml`. Run PostgreSQL directly on Windows (or connect to a shared remote PostgreSQL dev server).
- **Backend:** Python 3.11+ inside a local `backend\.venv` virtual environment.
- **Frontend:** Node.js 20 LTS+ with `npm` inside `frontend\`.
- **No Paid AI APIs:** Do not add OpenAI, Anthropic, or other paid LLM SDKs.
- **Secrets:** Never commit `.env` or `.env.local`. Only `.env.example` and `.env.local.example` are tracked in Git.

---

## 2. Initial Setup Commands (Windows PowerShell)

### 2.1 PostgreSQL + PostGIS Setup (One-Time)
1. Install PostgreSQL 15+ (with PostGIS via Stack Builder or EnterpriseDB installer).
2. Open `psql` as superuser (`postgres`) and create the database & extensions:
   ```powershell
   psql -U postgres -c "CREATE DATABASE partsync_dev;"
   psql -U postgres -d partsync_dev -c "CREATE EXTENSION IF NOT EXISTS pgcrypto;"
   psql -U postgres -d partsync_dev -c "CREATE EXTENSION IF NOT EXISTS postgis;"
   psql -U postgres -d partsync_dev -c "CREATE EXTENSION IF NOT EXISTS pg_trgm;"
   ```

### 2.2 Backend Setup (PowerShell)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env with your DATABASE_URL and JWT_SECRET_KEY
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

### 2.3 Frontend Setup (PowerShell)
```powershell
cd frontend
npm install
Copy-Item .env.local.example .env.local
# Ensure NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api/v1
npm run dev
```

---

## 3. Four-Developer Parallel Workflow

### 3.1 Branching Strategy
- `main`: Always stable, runnable, and migration-clean.
- `dev/<track>-<feature>`: Short-lived feature branches per developer:
  - Dev 1: `dev/platform-auth-orgs`
  - Dev 2: `dev/inventory-import-norm`
  - Dev 3: `dev/search-compat-geo`
  - Dev 4: `dev/procurement-seed`

### 3.2 Sequencing & Dependencies
1. **Phase 1 (Foundation — Dev 1 leads, all review):**
   - Initialize `backend/` skeleton, `core/config.py`, `db/base.py`, `db/session.py`, all 12 ORM models, initial Alembic migration, `auth` & `organizations` endpoints, and `frontend/` Next.js + Tailwind + `shadcn/ui` shell.
2. **Phase 2 (Parallel Core Modules):**
   - **Dev 2** builds `normalization`, `inventory`, `imports` + `/inventory` & `/inventory/import` UI.
   - **Dev 3** builds `search`, `compatibility`, `geospatial` + `/search` & Leaflet map UI.
   - **Dev 4** builds `procurement` (requests, offers, reservations, transactions, notifications) + `scripts/seed_demo_data.py` + `/requests` & `/reservations` UI.
   - **Dev 1** builds `analytics`, `/admin` verification UI, `/organization` profile, and `/dashboard` Recharts KPIs.
3. **Phase 3 (Integration & Demo Verification):**
   - Run `python scripts/seed_demo_data.py` to populate the synthetic Nagpur demo scenario.
   - Verify end-to-end flow: Factory Alpha searches `6205-2RS` -> sees Factory Beta (3 units, Hingna MIDC) & Industrial Supplies (8 units, Butibori) + `6205-ZZ` flagged as `POTENTIAL_ALTERNATIVE` -> creates request -> receives & accepts offer -> stock reserved safely.

---

## 4. Database Migration Rules

- Only **Dev 1** creates the initial baseline Alembic migration containing all 12 tables from `docs/database-schema.md`.
- If any developer needs a schema change later:
  1. Discuss and update `docs/database-schema.md` first.
  2. Pull latest `main` before running `alembic revision --autogenerate -m "..."`.
  3. Never edit an already-merged migration file.

---

## 5. Testing & Quality Gates

Before opening a PR to `main`:
- **Backend:**
  ```powershell
  cd backend
  .\.venv\Scripts\Activate.ps1
  pytest
  ```
- **Frontend:**
  ```powershell
  cd frontend
  npm run lint
  npm run build
  ```
- **Synthetic Data Check:** Ensure any seeded demo data has `is_synthetic = true` and uses `.example` email domains.
