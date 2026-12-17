# PartSync — Backend Setup & Operations Guide (Windows PowerShell)

## 1. Prerequisites (No Docker)
- Python 3.11+ (verified on Python 3.13.12)
- PostgreSQL 15+ (verified on PostgreSQL 17.10) with **PostGIS** installed via Application Stack Builder (Spatial Extensions)

---

## 2. Database Creation & Migration Commands
```powershell
# 1. Create fresh database (do not drop an existing DB with data)
psql -U postgres -c "CREATE DATABASE partsync_dev;"

# 2. Configure backend/.env
cd backend
Copy-Item .env.example .env
# Edit backend/.env with your DATABASE_URL and strong JWT_SECRET_KEY

# 3. Activate venv and apply Alembic migrations
.\.venv\Scripts\Activate.ps1
alembic upgrade head
alembic current
```

---

## 3. Starting the Backend Server
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --port 8000
```
- Swagger UI: `http://localhost:8000/docs`
- Health Check: `http://localhost:8000/api/v1/health`

---

## 4. Running Automated Tests
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pytest -v
```

---

## 5. Sample API Requests & Synthetic Demo Account Creation

### Step A: Register a Synthetic Organization
```powershell
$org = Invoke-RestMethod -Method Post -Uri "http://localhost:8000/api/v1/organizations" -ContentType "application/json" -Body '{
  "name": "Factory Alpha",
  "org_type": "factory",
  "address": "Sector 4, MIHAN SEZ",
  "city": "Nagpur",
  "state": "Maharashtra",
  "country": "India",
  "postal_code": "441108",
  "latitude": 21.0583,
  "longitude": 79.0485,
  "contact_email": "ops@factoryalpha.example",
  "is_synthetic": true
}'
```

### Step B: Register an Owner User Under That Organization
```powershell
$auth = Invoke-RestMethod -Method Post -Uri "http://localhost:8000/api/auth/register" -ContentType "application/json" -Body (@{
  organization_id = $org.id
  email = "owner@factoryalpha.example"
  password = "DemoPassword123"
  full_name = "Aarav Deshmukh"
  role = "owner"
} | ConvertTo-Json)
$headers = @{ Authorization = "Bearer $($auth.access_token)" }
```

### Step C: Verify Authenticated Profile
```powershell
Invoke-RestMethod -Method Get -Uri "http://localhost:8000/api/auth/me" -Headers $headers
```
