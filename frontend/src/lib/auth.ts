import type { OrgType, UserRole, VerificationStatus } from "@/types/api";

export const TOKEN_STORAGE_KEY = "partsync_access_token";

export interface JwtClaims {
  sub?: string;
  org_id?: string;
  role?: string;
  iat?: number;
  exp?: number;
}

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token: string): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } catch {
    // Ignore storage quota errors in restricted browsing contexts
  }
}

export function clearStoredToken(): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(TOKEN_STORAGE_KEY);
  } catch {
    // Ignore storage errors
  }
}

export function decodeJwtPayload(token: string): JwtClaims | null {
  try {
    const parts = token.split(".");
    if (parts.length !== 3) return null;
    const base64Url = parts[1];
    const base64 = base64Url.replace(/-/g, "+").replace(/_/g, "/");
    const padded = base64.padEnd(base64.length + ((4 - (base64.length % 4)) % 4), "=");
    const json = atob(padded);
    return JSON.parse(json) as JwtClaims;
  } catch {
    return null;
  }
}

export function isTokenExpired(token: string): boolean {
  const claims = decodeJwtPayload(token);
  if (!claims || typeof claims.exp !== "number") return true;
  const nowSeconds = Math.floor(Date.now() / 1000);
  return claims.exp <= nowSeconds;
}

export function formatOrgType(orgType: OrgType | string | undefined): string {
  switch (orgType) {
    case "FACTORY":
      return "Factory";
    case "SUPPLIER":
      return "Supplier / Dealer";
    case "REPAIR_SHOP":
      return "Repair Shop";
    case "ADMIN":
      return "Network Admin";
    default:
      return orgType ?? "Organization";
  }
}

export function formatUserRole(role: UserRole | string | undefined): string {
  switch (role) {
    case "ORG_USER":
      return "Member";
    case "ORG_ADMIN":
      return "Organization Admin";
    case "NETWORK_ADMIN":
      return "Network Administrator";
    default:
      return role ?? "User";
  }
}

export function getVerificationBadgeVariant(
  status: VerificationStatus | string | undefined
): "success" | "warning" | "destructive" | "outline" {
  switch (status) {
    case "VERIFIED":
      return "success";
    case "PENDING":
      return "warning";
    case "REJECTED":
    case "SUSPENDED":
      return "destructive";
    default:
      return "outline";
  }
}
