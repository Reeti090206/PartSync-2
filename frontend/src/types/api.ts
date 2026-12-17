export type OrgType = "FACTORY" | "SUPPLIER" | "REPAIR_SHOP" | "ADMIN";
export type RegisterableOrgType = "FACTORY" | "SUPPLIER" | "REPAIR_SHOP";
export type VerificationStatus =
  | "PENDING"
  | "VERIFIED"
  | "REJECTED"
  | "SUSPENDED";
export type UserRole = "ORG_USER" | "ORG_ADMIN" | "NETWORK_ADMIN";
export type SelfRegisterableRole = "ORG_USER" | "ORG_ADMIN";

export interface HealthResponse {
  status: "ok" | "degraded";
  database: "connected" | "disconnected";
  postgis: boolean;
  detail?: string;
}

export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown>;
  };
}

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface OrganizationPublic {
  id: string;
  name: string;
  org_type: OrgType;
  verification_status: VerificationStatus;
  city: string;
  state: string;
  country: string;
  latitude: number;
  longitude: number;
  is_synthetic: boolean;
}

export interface OrganizationDetail extends OrganizationPublic {
  address: string;
  postal_code?: string | null;
  contact_email: string;
  contact_phone?: string | null;
  created_at: string;
  updated_at: string;
}

export interface OrganizationCreateRequest {
  name: string;
  org_type: RegisterableOrgType;
  address: string;
  city: string;
  state: string;
  country?: string;
  postal_code?: string | null;
  latitude: number;
  longitude: number;
  contact_email: string;
  contact_phone?: string | null;
  is_synthetic?: boolean;
}

export interface OrganizationUpdateRequest {
  name?: string;
  address?: string;
  city?: string;
  state?: string;
  country?: string;
  postal_code?: string | null;
  latitude?: number;
  longitude?: number;
  contact_email?: string;
  contact_phone?: string | null;
}

export interface OrganizationVerifyRequest {
  new_status: "VERIFIED" | "REJECTED" | "SUSPENDED";
  reason?: string | null;
}

export interface UserProfile {
  id: string;
  organization_id: string;
  email: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
  last_login_at?: string | null;
  organization?: OrganizationPublic | null;
}

export interface UserRegisterRequest {
  organization_id: string;
  email: string;
  password: string;
  full_name: string;
  role: SelfRegisterableRole;
}

export interface UserLoginRequest {
  email: string;
  password: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  user: UserProfile;
}

export interface VerificationLogItem {
  id: string;
  organization_id: string;
  admin_user_id: string;
  previous_status: VerificationStatus;
  new_status: VerificationStatus;
  reason?: string | null;
  created_at: string;
}
