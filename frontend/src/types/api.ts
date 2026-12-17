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

export type ImportFileType = "CSV" | "XLSX";
export type ImportStatus =
  | "PROCESSING"
  | "COMPLETED"
  | "COMPLETED_WITH_ERRORS"
  | "FAILED";
export type ImportWorkflowStatus =
  | "UPLOADED"
  | "MAPPED"
  | "VALIDATED"
  | "PREVIEW_READY"
  | "APPROVED"
  | "EXECUTING"
  | "COMPLETED"
  | "COMPLETED_WITH_ERRORS"
  | "FAILED"
  | "CANCELLED";
export type ImportRowValidationStatus =
  | "PENDING"
  | "VALID"
  | "WARNING"
  | "INVALID"
  | "DUPLICATE"
  | "MANUAL_REVIEW";
export type ImportMatchStatus =
  | "UNPROCESSED"
  | "EXACT_CANONICAL"
  | "EXACT_ALIAS"
  | "EXACT_MANUFACTURER"
  | "FUZZY_CANDIDATES"
  | "AMBIGUOUS"
  | "UNMATCHED"
  | "MANUAL_SELECTED"
  | "CREATE_NEW_PART";
export type ImportRowAction = "PENDING" | "INSERT" | "UPDATE" | "SKIP" | "ERROR";
export type ImportRowExecutionStatus =
  | "PENDING"
  | "APPLIED"
  | "SKIPPED"
  | "FAILED";
export type ImportQuantityMode = "REPLACE" | "INCREMENT";
export type PartCondition =
  | "NEW"
  | "REFURBISHED"
  | "SURPLUS_UNUSED"
  | "USED_TESTED";

export interface ImportRowIssue {
  code: string;
  field?: string;
  message: string;
}

export interface ImportRowCandidate {
  part_id: string;
  canonical_part_number: string;
  name: string;
  category: string;
  manufacturer?: string | null;
  match_type: string;
  relevance_score: number;
  compatibility_classification?: string;
  explanation: string;
}

export interface ImportJobSummary {
  id: string;
  organization_id: string;
  uploaded_by: string;
  file_name: string;
  file_type: ImportFileType;
  file_size_bytes: number;
  file_sha256?: string | null;
  status: ImportStatus;
  workflow_status: ImportWorkflowStatus;
  quantity_mode: ImportQuantityMode;
  detected_headers: string[];
  column_mapping: Record<string, string>;
  mapping_confidence: {
    scores?: Record<string, number>;
    uncertain_fields?: string[];
    unmapped_headers?: string[];
    missing_required_fields?: string[];
  };
  total_rows: number;
  valid_rows: number;
  warning_rows: number;
  duplicate_rows: number;
  manual_review_rows: number;
  skipped_rows: number;
  imported_rows: number;
  new_parts_created: number;
  failed_rows: number;
  error_summary: Array<{
    row_number: number;
    validation_status: string;
    errors: ImportRowIssue[];
    execution_error?: string;
  }>;
  approved_by?: string | null;
  approved_at?: string | null;
  executed_by?: string | null;
  execution_idempotency_key?: string | null;
  is_synthetic: boolean;
  created_at: string;
  completed_at?: string | null;
}

export interface ImportRowPreview {
  id: string;
  import_id: string;
  row_number: number;
  raw_data: Record<string, unknown>;
  raw_part_number?: string | null;
  normalized_part_number?: string | null;
  raw_name?: string | null;
  normalized_name?: string | null;
  raw_manufacturer?: string | null;
  normalized_manufacturer?: string | null;
  category?: string | null;
  raw_quantity?: string | null;
  normalized_quantity?: number | null;
  raw_unit?: string | null;
  normalized_unit?: string | null;
  unit_price?: string | number | null;
  currency: string;
  condition?: PartCondition | null;
  warehouse_location?: string | null;
  extracted_specs: Record<string, unknown>;
  normalization_provenance: Record<string, unknown>;
  validation_status: ImportRowValidationStatus;
  errors: ImportRowIssue[];
  warnings: ImportRowIssue[];
  match_status: ImportMatchStatus;
  matched_part_id?: string | null;
  match_candidates: ImportRowCandidate[];
  match_explanation?: string | null;
  create_new_part_approved: boolean;
  proposed_part_category?: string | null;
  action: ImportRowAction;
  execution_status: ImportRowExecutionStatus;
  target_inventory_id?: string | null;
  resulting_inventory_id?: string | null;
  execution_error?: string | null;
  expected_available_quantity?: number | null;
  existing_available_quantity?: number | null;
  existing_reserved_quantity?: number | null;
}

export interface ImportExpectedChangesSummary {
  expected_inserts: number;
  expected_updates: number;
  expected_skips: number;
  expected_errors: number;
  new_parts_to_create: number;
  blocking_review_count: number;
  ready_to_approve: boolean;
}

export interface ImportPreviewResponse {
  job: ImportJobSummary;
  expected_changes: ImportExpectedChangesSummary;
  missing_required_columns: string[];
  uncertain_columns: string[];
  items: ImportRowPreview[];
  total: number;
  page: number;
  page_size: number;
}

export interface ImportColumnMappingUpdateRequest {
  column_mapping: Record<string, string>;
  quantity_mode?: ImportQuantityMode;
}

export interface ImportRowReviewRequest {
  action?: ImportRowAction;
  matched_part_id?: string | null;
  create_new_part?: boolean;
  proposed_part_category?: string | null;
  corrected_quantity?: number | null;
  corrected_unit_price?: number | null;
  corrected_condition?: PartCondition | null;
  corrected_warehouse_location?: string | null;
}

export interface ImportExecuteRequest {
  quantity_mode?: ImportQuantityMode;
  idempotency_key?: string;
}
