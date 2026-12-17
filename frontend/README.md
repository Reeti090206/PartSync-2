# PartSync Frontend

Next.js (App Router) + TypeScript + Tailwind CSS + shadcn/ui client for the PartSync Industrial Spare Parts Intelligence Network.

---

## Prerequisites (Windows)

- **Node.js 20 LTS+** (verified on Node.js v24.22.1) and **npm**
- Running PartSync FastAPI backend (default: `http://localhost:8000/api/v1`)
- No Docker required

> **PowerShell Execution Policy Note:** If Windows PowerShell blocks `npm.ps1` with `PSSecurityException`, run `npm.cmd` instead of `npm` (e.g., `npm.cmd install`, `npm.cmd run dev`).

---

## Windows PowerShell Setup & Run Commands

```powershell
cd frontend

# 1. Install dependencies
npm.cmd install

# 2. Configure local environment (never commit .env.local)
Copy-Item .env.local.example .env.local

# Verify NEXT_PUBLIC_API_BASE_URL in .env.local:
# NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api/v1

# 3. Start development server
npm.cmd run dev
```

Open `http://localhost:3000` in your browser.

### Quality Checks

```powershell
cd frontend
npm.cmd run lint
npm.cmd run build
```

---

## Environment Variables

| Variable | Description | Example |
|---|---|---|
| `NEXT_PUBLIC_API_BASE_URL` | Base URL for the FastAPI `/api/v1` endpoints | `http://localhost:8000/api/v1` |

---

## Implemented Routes (Phase 3)

| Route | Access | Purpose |
|---|---|---|
| `/login` | Public (guest-only) | Sign in with email and password (`POST /auth/login`), handles `session_expired` redirects |
| `/register` | Public (guest-only) | Register a new Factory / Supplier / Repair Shop (`POST /organizations` + `POST /auth/register`) or join an existing verified organization |
| `/dashboard` | Authenticated | Role-aware workspace overview, organization verification banner, and live `/health` check |
| `/organization` | Authenticated | Organization profile view; `ORG_ADMIN` / `NETWORK_ADMIN` can update details (`PATCH /organizations/me`) |
| `/admin` | `NETWORK_ADMIN` only | Organizations directory, verification status updates (`POST /admin/organizations/{id}/verify`), and audit logs |

Upcoming Phase 4+ routes (`/search`, `/inventory`, `/inventory/import`, `/requests`, `/reservations`) appear role-filtered in the sidebar as disabled placeholders.

---

## Architecture Highlights

- **Centralized API Client (`src/lib/api.ts`):** Uses `NEXT_PUBLIC_API_BASE_URL`, attaches `Authorization: Bearer <token>`, parses PartSync `{ error: { code, message, details } }` and FastAPI `422` validation responses into `ApiError`, and triggers automatic logout/redirect on `401` responses.
- **Session Persistence (`src/components/auth/auth-provider.tsx`, `src/lib/auth.ts`):** Persists JWT access token in `localStorage`, validates `exp` and hydrates `UserProfile` via `GET /auth/me` on mount, synchronizes sign-out across browser tabs, and never logs passwords or tokens.
- **Protected Route Guards (`src/components/auth/auth-guard.tsx`):** Redirects unauthenticated users to `/login?next=...` and enforces role/org restrictions on guarded pages such as `/admin`.
