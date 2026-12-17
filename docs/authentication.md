# PartSync — Authentication Specification

## 1. Password Security
- **Hashing:** Argon2 primary with bcrypt fallback via `passlib.context.CryptContext` in [security.py](file:///d:/PROJECTS/SpareSync/backend/app/core/security.py).
- **Validation:** Passwords must be 8–128 characters and include at least one letter and one digit.
- **Safety:** Plaintext passwords are never stored or logged; `password_hash` is never returned in any API response.

---

## 2. JWT Access Tokens
- **Library:** `PyJWT` (`HS256` by default, configured via `JWT_SECRET_KEY`, `JWT_ALGORITHM`, `ACCESS_TOKEN_EXPIRE_MINUTES` in `.env`).
- **Claims:** `sub` (user UUID), `org_id` (organization UUID), `role` (`ORG_USER` | `ORG_ADMIN` | `NETWORK_ADMIN`), `iat`, `exp`.
- **Validation:** Signature and `exp` are enforced on every protected request via `get_current_user` in [dependencies.py](file:///d:/PROJECTS/SpareSync/backend/app/modules/auth/dependencies.py).

---

## 3. Endpoints & Error Responses
- `POST /api/auth/register` (alias `/api/v1/auth/register`) — Registers a user under an existing `organization_id`. Self-registration allows `ORG_USER` (`member`) or `ORG_ADMIN` (`owner`); `NETWORK_ADMIN` is rejected (`422`).
- `POST /api/auth/login` (alias `/api/v1/auth/login`) — Authenticates email + password. Returns identical `401 INVALID_CREDENTIALS` for both unknown email and wrong password to prevent account enumeration. Inactive accounts return `403 USER_INACTIVE`.
- `GET /api/auth/me` (alias `/api/v1/auth/me`) — Returns `UserProfile` for the authenticated Bearer token. Missing token returns `401 AUTHENTICATION_REQUIRED`; expired token returns `401 TOKEN_EXPIRED`; invalid token returns `401 INVALID_TOKEN`.
