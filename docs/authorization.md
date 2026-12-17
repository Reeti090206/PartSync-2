# PartSync — Authorization & Data Isolation Specification

## 1. Roles

| Role Name (API / Docs) | Database Enum (`UserRole`) | Scope |
|---|---|---|
| **Anonymous** | `None` (unauthenticated) | Public verified catalog/org summaries only |
| **Member** | `ORG_USER` | Standard operations within own organization |
| **Owner** | `ORG_ADMIN` | Full management within own organization |
| **Network Admin** | `NETWORK_ADMIN` | Network-wide governance, org verification, audit logs |

---

## 2. Core Isolation Rules

1. **JWT-Derived Identity:** `organization_id`, `user_id`, and `role` are extracted strictly from the verified JWT via `get_current_user` / `get_optional_current_user`. Client-supplied `organization_id` query/header parameters are **never** trusted for private operations.
2. **Service-Layer Enforcement:** Backend services enforce `ensure_org_access(actor, target_org_id)` and `ensure_owner_or_admin(actor, target_org_id)` in [rbac.py](file:///d:/PROJECTS/SpareSync/backend/app/core/rbac.py)—never relying on frontend UI hiding.
3. **Cross-Organization Denials:** Attempting to read, update, or delete another organization's private resources returns `403 Forbidden` (`CROSS_ORGANIZATION_ACCESS_DENIED`). Missing/invalid/expired JWTs return `401 Unauthorized`.

---

## 3. Endpoint Authorization Matrix

| Endpoint | Anonymous | Member (`ORG_USER`) | Owner (`ORG_ADMIN`) | Network Admin (`NETWORK_ADMIN`) |
|---|---|---|---|---|
| `POST /api/v1/organizations` | Allowed (`PENDING`) | Allowed (`PENDING`) | Allowed (`PENDING`) | Allowed (`PENDING`) |
| `GET /api/v1/organizations` | `VERIFIED` (`OrganizationPublic`) | `VERIFIED` + own org (`OrganizationPublic`) | `VERIFIED` + own org (`OrganizationPublic`) | All orgs (`OrganizationDetail`) |
| `GET /api/v1/organizations/{org_id}` | `VERIFIED` only (`OrganizationPublic`) | `VERIFIED` public; own org `OrganizationDetail` | `VERIFIED` public; own org `OrganizationDetail` | Any org (`OrganizationDetail`) |
| `PATCH /api/v1/organizations/me` | `401` | `403` | Own org only (`200`) | Own org (`200`) |
| `PATCH /api/v1/organizations/{org_id}` | `401` | `403` | Own org only (`200`), else `403` | Any org (`200`) |
| `POST /api/v1/admin/organizations/{org_id}/verify` | `401` | `403` | `403` | Allowed (`200`) |
| `GET /api/v1/admin/organizations/{org_id}/verification-logs` | `401` | `403` | `403` | Allowed (`200`) |
| `GET /api/auth/me` | `401` | Own profile (`200`) | Own profile (`200`) | Own profile (`200`) |
| `POST /api/v1/inventory` | `401` | Own `VERIFIED` org (`201`) | Own `VERIFIED` org (`201`) | Own `VERIFIED` org (`201`) |
| `GET /api/v1/inventory` | `401` | Own org only (`200`) | Own org only (`200`) | Own org only (`200`) |
| `GET /api/v1/inventory/{inventory_id}` | `401` | Own org only (`200`), else `403` | Own org only (`200`), else `403` | Own org only (`200`), else `403` |
| `PATCH /api/v1/inventory/{inventory_id}` | `401` | Own org only (`200`), else `403` | Own org only (`200`), else `403` | Own org only (`200`), else `403` |
| `POST /api/v1/inventory/{inventory_id}/verify` | `401` | Own org only (`200`), else `403` | Own org only (`200`), else `403` | Allowed (`200`) |
| `DELETE /api/v1/inventory/{inventory_id}` | `401` | `403` | Own org only (`204`), else `403` | Allowed (`204`) |
