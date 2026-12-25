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

// ---------- Phase 6: Supplier Discovery, RFQs, Quotations, Purchase Orders & Notifications ----------

export type CompatibilityClassification =
  | "EXACT"
  | "POTENTIAL_ALTERNATIVE"
  | "RELATED"
  | "INCOMPATIBLE";

export type SearchMatchTier =
  | "CANONICAL_PART_NUMBER"
  | "REGISTERED_ALIAS"
  | "MANUFACTURER_QUALIFIED"
  | "FULL_TEXT"
  | "FUZZY";

export interface SupplierStatistics {
  active_verified_listings: number;
  total_free_units: number;
  distinct_verified_parts: number;
  last_inventory_updated_at?: string | null;
}

export interface SupplierResponseMetrics {
  rfqs_received: number;
  quotations_submitted: number;
  response_rate?: number | null;
  avg_response_hours?: number | null;
}

export interface SupplierProfilePublic {
  id: string;
  name: string;
  org_type: OrgType;
  verification_status: VerificationStatus;
  is_discoverable: boolean;
  public_description?: string | null;
  supplier_categories: string[];
  supported_manufacturers: string[];
  city: string;
  state: string;
  country: string;
  latitude?: number | null;
  longitude?: number | null;
  coordinates_hidden: boolean;
  distance_km?: number | null;
  public_contact_email?: string | null;
  public_contact_phone?: string | null;
  statistics: SupplierStatistics;
  response_metrics?: SupplierResponseMetrics | null;
  is_synthetic: boolean;
}

export interface SupplierProfileSelfResponse extends SupplierProfilePublic {
  hide_exact_coordinates: boolean;
  show_public_contact: boolean;
  actual_latitude: number;
  actual_longitude: number;
  updated_at: string;
}

export interface SupplierProfileUpdateRequest {
  is_discoverable?: boolean;
  public_description?: string | null;
  supplier_categories?: string[];
  supported_manufacturers?: string[];
  hide_exact_coordinates?: boolean;
  show_public_contact?: boolean;
  public_contact_email?: string | null;
  public_contact_phone?: string | null;
}

export interface SupplierDiscoveryResponse {
  items: SupplierProfilePublic[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  applied_filters: Record<string, unknown>;
}

export interface CanonicalPartSummary {
  id: string;
  canonical_part_number: string;
  name: string;
  category: string;
  manufacturer?: string | null;
  description?: string | null;
  specs: Record<string, unknown>;
  aliases: string[];
  is_synthetic: boolean;
}

export interface SupplierRankSignal {
  signal: string;
  raw_value: number;
  weight: number;
  contribution: number;
  available: boolean;
  detail: string;
}

export interface SupplierSeparatedDimensions {
  supplier_relevance_score: number;
  compatibility_classification: CompatibilityClassification;
  is_valid_alternative: boolean;
  requires_engineering_validation: boolean;
  free_quantity: number;
  distance_km?: number | null;
  unit_price?: string | number | null;
  currency?: string | null;
  freshness_status: string;
  verified_supplier: boolean;
  response_rate?: number | null;
}

export interface SupplierRankingBreakdown {
  final_score: number;
  is_probability: boolean;
  score_note: string;
  dimensions: SupplierSeparatedDimensions;
  signals: SupplierRankSignal[];
  reasons: string[];
  warnings: string[];
}

export interface StockDiscoveryOffer {
  supplier: SupplierProfilePublic;
  part: CanonicalPartSummary;
  inventory_id: string;
  free_quantity: number;
  unit: string;
  condition: PartCondition;
  unit_price?: string | number | null;
  currency?: string | null;
  last_verified_at: string;
  freshness_status: string;
  location_label: string;
  distance_km?: number | null;
  match_tier: SearchMatchTier;
  compatibility_classification: CompatibilityClassification;
  is_valid_alternative: boolean;
  requires_engineering_validation: boolean;
  is_fuzzy_match: boolean;
  compatibility_note: string;
  is_own_organization: boolean;
  ranking_explanation?: SupplierRankingBreakdown | null;
  other_matching_listings_count: number;
}

export interface StockDiscoveryRequest {
  query?: string | null;
  manufacturer?: string | null;
  category?: string | null;
  target_part_id?: string | null;
  min_quantity?: number;
  condition?: PartCondition | null;
  lat?: number | null;
  lon?: number | null;
  radius_km?: number | null;
  use_my_location?: boolean;
  city?: string | null;
  exact_only?: boolean;
  exclude_incompatible?: boolean;
  include_own_organization?: boolean;
  deduplicate_by_supplier?: boolean;
  sort_by?: "recommended" | "relevance" | "distance" | "quantity" | "price";
  page?: number;
  page_size?: number;
}

export interface StockDiscoveryResponse {
  query_original?: string | null;
  query_normalized?: string | null;
  exact_match_found: boolean;
  items: StockDiscoveryOffer[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  applied_filters: Record<string, unknown>;
}

export type RequestUrgency = "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
export type RFQStatus = "DRAFT" | "SENT" | "RESPONSES_RECEIVED" | "CLOSED" | "CANCELLED";
export type RFQTargetStatus = "PENDING" | "QUOTED" | "DECLINED" | "EXPIRED";

export interface RFQTargetInput {
  supplier_organization_id: string;
  source_inventory_id?: string | null;
}

export interface RFQCreateRequest {
  part_id?: string | null;
  requested_part_number?: string | null;
  requested_part_name?: string | null;
  requested_manufacturer?: string | null;
  required_quantity: number;
  unit?: string;
  required_delivery_date?: string | null;
  delivery_city?: string | null;
  delivery_state?: string | null;
  delivery_country?: string | null;
  technical_notes?: string | null;
  urgency?: RequestUrgency;
  expires_at?: string | null;
  targets: RFQTargetInput[];
  send_immediately?: boolean;
  idempotency_key?: string | null;
}

export interface RFQTargetResponse {
  id: string;
  supplier_organization_id: string;
  supplier_name: string;
  supplier_city?: string | null;
  supplier_state?: string | null;
  source_inventory_id?: string | null;
  target_status: RFQTargetStatus;
  invited_at?: string | null;
  responded_at?: string | null;
  supplier_notes?: string | null;
}

export interface ProcurementEventResponse {
  id: string;
  entity_type: string;
  entity_id: string;
  organization_id?: string | null;
  actor_user_id?: string | null;
  event_type: string;
  previous_status?: string | null;
  new_status?: string | null;
  summary: string;
  metadata_json: Record<string, unknown>;
  created_at: string;
}

export interface RFQResponse {
  id: string;
  rfq_number: string;
  buyer_organization_id: string;
  buyer_organization_name: string;
  created_by_user_id: string;
  part_id?: string | null;
  requested_part_number?: string | null;
  requested_part_name: string;
  requested_manufacturer?: string | null;
  required_quantity: number;
  unit: string;
  required_delivery_date?: string | null;
  delivery_city?: string | null;
  delivery_state?: string | null;
  delivery_country?: string | null;
  technical_notes?: string | null;
  urgency: RequestUrgency;
  status: RFQStatus;
  expires_at?: string | null;
  sent_at?: string | null;
  closed_at?: string | null;
  selected_quotation_id?: string | null;
  created_at: string;
  updated_at: string;
  targets: RFQTargetResponse[];
  events: ProcurementEventResponse[];
}

export interface RFQListResponse {
  items: RFQResponse[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export type QuotationStatus = "PENDING" | "ACCEPTED" | "REJECTED" | "EXPIRED" | "WITHDRAWN";

export interface QuotationSubmitRequest {
  part_id?: string | null;
  source_inventory_id?: string | null;
  compatibility_classification?: string | null;
  unit_price: number;
  currency?: string;
  offered_quantity: number;
  lead_time_days: number;
  condition?: PartCondition;
  warranty_terms?: string | null;
  notes?: string | null;
  valid_until: string;
}

export interface QuotationVersionResponse {
  id: string;
  quotation_id: string;
  version_number: number;
  submitted_by_user_id: string;
  compatibility_classification: string;
  unit_price: string | number;
  currency: string;
  offered_quantity: number;
  lead_time_days: number;
  condition: PartCondition;
  warranty_terms?: string | null;
  notes?: string | null;
  valid_until: string;
  created_at: string;
}

export interface QuotationResponse {
  id: string;
  quotation_number: string;
  rfq_id: string;
  rfq_number: string;
  rfq_target_id: string;
  buyer_organization_id: string;
  supplier_organization_id: string;
  supplier_name: string;
  supplier_city?: string | null;
  submitted_by_user_id: string;
  part_id?: string | null;
  source_inventory_id?: string | null;
  compatibility_classification: string;
  unit_price: string | number;
  currency: string;
  offered_quantity: number;
  total_price: string | number;
  lead_time_days: number;
  condition: PartCondition;
  warranty_terms?: string | null;
  notes?: string | null;
  valid_until: string;
  is_expired: boolean;
  status: QuotationStatus;
  current_version: number;
  created_at: string;
  updated_at: string;
  versions: QuotationVersionResponse[];
}

export interface QuotationListResponse {
  items: QuotationResponse[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface QuoteComparisonItem {
  quotation: QuotationResponse;
  meets_required_quantity: boolean;
  distance_km?: number | null;
  is_compatible_exact: boolean;
  is_incompatible: boolean;
  requires_engineering_validation: boolean;
  is_eligible_for_selection: boolean;
  ineligible_reason?: string | null;
  warnings: string[];
  highlights: string[];
}

export interface QuoteComparisonResponse {
  rfq_id: string;
  rfq_number: string;
  required_quantity: number;
  unit: string;
  currencies_present: string[];
  currency_mismatch: boolean;
  currency_note?: string | null;
  lowest_unit_price_by_currency: Record<string, string>;
  lowest_total_price_by_currency: Record<string, string>;
  fastest_lead_time_quotation_id?: string | null;
  recommended_quotation_id?: string | null;
  recommendation_summary: string;
  items: QuoteComparisonItem[];
}

export interface SelectQuotationRequest {
  quotation_id: string;
  selection_note?: string | null;
  engineering_validation_confirmed?: boolean;
}

export interface SelectQuotationResponse {
  rfq: RFQResponse;
  selected_quotation: QuotationResponse;
  rejected_quotation_ids: string[];
}

export type PurchaseOrderStatus =
  | "DRAFT"
  | "SUBMITTED"
  | "ACKNOWLEDGED"
  | "PROCESSING"
  | "SHIPPED"
  | "DELIVERED"
  | "COMPLETED"
  | "CANCELLED"
  | "REJECTED";

export interface PurchaseOrderCreateRequest {
  quotation_id?: string | null;
  supplier_organization_id?: string | null;
  part_id?: string | null;
  part_number_snapshot?: string | null;
  part_name_snapshot?: string | null;
  quantity?: number | null;
  unit?: string;
  unit_price?: number | null;
  currency?: string;
  condition?: PartCondition;
  delivery_city?: string | null;
  delivery_state?: string | null;
  delivery_country?: string | null;
  delivery_address?: string | null;
  notes?: string | null;
  submit_immediately?: boolean;
  idempotency_key?: string | null;
}

export interface PurchaseOrderTransitionRequest {
  target_status: PurchaseOrderStatus;
  reason?: string | null;
  carrier_name?: string | null;
  shipping_reference?: string | null;
  expected_delivery_date?: string | null;
}

export interface PurchaseOrderResponse {
  id: string;
  order_number: string;
  buyer_organization_id: string;
  buyer_organization_name: string;
  supplier_organization_id: string;
  supplier_organization_name: string;
  created_by_user_id: string;
  rfq_id?: string | null;
  quotation_id?: string | null;
  part_id?: string | null;
  part_number_snapshot?: string | null;
  part_name_snapshot: string;
  quantity: number;
  unit: string;
  unit_price: string | number;
  total_amount: string | number;
  currency: string;
  condition: PartCondition;
  delivery_city?: string | null;
  delivery_state?: string | null;
  delivery_country?: string | null;
  delivery_address?: string | null;
  notes?: string | null;
  carrier_name?: string | null;
  shipping_reference?: string | null;
  expected_delivery_date?: string | null;
  status: PurchaseOrderStatus;
  submitted_at?: string | null;
  acknowledged_at?: string | null;
  shipped_at?: string | null;
  delivered_at?: string | null;
  completed_at?: string | null;
  cancelled_at?: string | null;
  rejected_at?: string | null;
  cancellation_reason?: string | null;
  created_at: string;
  updated_at: string;
  events: ProcurementEventResponse[];
}

export interface PurchaseOrderListResponse {
  items: PurchaseOrderResponse[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface NotificationResponse {
  id: string;
  organization_id: string;
  user_id?: string | null;
  notification_type: string;
  title: string;
  message: string;
  reference_type?: string | null;
  reference_id?: string | null;
  is_read: boolean;
  created_at: string;
}

export interface NotificationListResponse {
  items: NotificationResponse[];
  unread_count: number;
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

// --- Phase 7: Logistics, Fulfilment & Delivery Tracking ---

export type FulfilmentStatus =
  | "UNFULFILLED"
  | "PARTIALLY_FULFILLED"
  | "FULFILLED"
  | "CANCELLED";

export type ShipmentStatus =
  | "CREATED"
  | "READY_FOR_DISPATCH"
  | "DISPATCHED"
  | "PICKED_UP"
  | "IN_TRANSIT"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "DELAYED"
  | "DELIVERY_FAILED"
  | "RETURNED"
  | "CANCELLED"
  | "LOST";

export type ShipmentMilestoneCode =
  | "CREATED"
  | "READY_FOR_DISPATCH"
  | "DISPATCHED"
  | "PICKED_UP"
  | "IN_TRANSIT"
  | "OUT_FOR_DELIVERY"
  | "DELIVERY_ATTEMPTED"
  | "DELIVERED"
  | "EXCEPTION"
  | "RETURNED";

export type DeliveryExceptionType =
  | "DELAYED"
  | "FAILED_ATTEMPT"
  | "DAMAGED"
  | "LOST"
  | "INCORRECT_ADDRESS"
  | "CANCELLED"
  | "RETURNED"
  | "OTHER";

export type DeliveryExceptionStatus =
  | "OPEN"
  | "INVESTIGATING"
  | "RESOLVED"
  | "CLOSED";

export type InventoryMovementType =
  | "RESERVE_FOR_SHIPMENT"
  | "STOCK_DISPATCHED"
  | "RELEASE_RESERVATION"
  | "RETURN_RESTOCK_VERIFIED";

export interface PurchaseOrderItemResponse {
  id: string;
  purchase_order_id: string;
  line_number: number;
  part_id?: string | null;
  source_inventory_id?: string | null;
  part_number_snapshot?: string | null;
  part_name_snapshot: string;
  ordered_quantity: number;
  allocated_quantity: number;
  shipped_quantity: number;
  delivered_quantity: number;
  cancelled_quantity: number;
  returned_quantity: number;
  outstanding_quantity: number;
  unit: string;
  unit_price: string | number;
  condition: PartCondition;
}

export interface ShipmentItemInput {
  purchase_order_item_id?: string | null;
  quantity: number;
}

export interface ShipmentCreateRequest {
  purchase_order_id: string;
  items: ShipmentItemInput[];
  carrier_code?: string;
  carrier_name?: string | null;
  carrier_tracking_number?: string | null;
  carrier_metadata?: Record<string, unknown>;
  estimated_delivery_date?: string | null;
  notes?: string | null;
  dispatch_immediately?: boolean;
  idempotency_key?: string | null;
}

export interface CarrierAdapterInfoResponse {
  carrier_code: string;
  display_name: string;
  supports_live_api: boolean;
  mode: string;
}

export interface ManualTrackingUpdateRequest {
  description: string;
  location_text?: string | null;
  event_timestamp?: string | null;
  carrier_tracking_number?: string | null;
  idempotency_key?: string | null;
}

export interface ShipmentDispatchRequest {
  carrier_code?: string | null;
  carrier_name?: string | null;
  carrier_tracking_number?: string | null;
  estimated_delivery_date?: string | null;
  location_text?: string | null;
  notes?: string | null;
}

export interface ShipmentStatusUpdateRequest {
  target_status: ShipmentStatus;
  description?: string | null;
  location_text?: string | null;
  event_timestamp?: string | null;
  carrier_tracking_number?: string | null;
  idempotency_key?: string | null;
  confirm_physical_return?: boolean;
  target_inventory_id?: string | null;
}

export interface DeliveryConfirmRequest {
  recipient_name: string;
  delivery_notes?: string | null;
  proof_reference?: string | null;
  proof_storage_key?: string | null;
  verified_condition?: boolean;
  confirmed_at?: string | null;
}

export interface DeliveryExceptionCreateRequest {
  exception_type: DeliveryExceptionType;
  severity?: "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
  description: string;
  update_shipment_status?: boolean;
}

export interface DeliveryExceptionResolveRequest {
  status: DeliveryExceptionStatus;
  resolution_notes: string;
}

export interface ShipmentItemResponse {
  id: string;
  shipment_id: string;
  purchase_order_item_id: string;
  part_id?: string | null;
  source_inventory_id?: string | null;
  part_number_snapshot?: string | null;
  part_name_snapshot?: string | null;
  shipped_quantity: number;
  delivered_quantity: number;
  unit: string;
}

export interface ShipmentTrackingEventResponse {
  id: string;
  shipment_id: string;
  actor_user_id?: string | null;
  event_type: string;
  status: ShipmentStatus;
  milestone_code?: ShipmentMilestoneCode | null;
  description: string;
  location_text?: string | null;
  source: string;
  event_timestamp: string;
  created_at: string;
}

export interface ShipmentMilestoneResponse {
  id: string;
  shipment_id: string;
  milestone_code: ShipmentMilestoneCode;
  title: string;
  notes?: string | null;
  location_text?: string | null;
  occurred_at: string;
  created_at: string;
}

export interface DeliveryConfirmationResponse {
  id: string;
  shipment_id: string;
  confirmed_by_user_id: string;
  confirmed_by_org_id: string;
  recipient_name: string;
  confirmed_at: string;
  delivery_notes?: string | null;
  proof_reference?: string | null;
  has_proof_document: boolean;
  confirmation_source: string;
  verified_condition: boolean;
  created_at: string;
}

export interface DeliveryExceptionResponse {
  id: string;
  shipment_id: string;
  exception_type: DeliveryExceptionType;
  severity: string;
  description: string;
  reported_by_org_id: string;
  reported_by_user_id: string;
  status: DeliveryExceptionStatus;
  resolution_notes?: string | null;
  resolved_by_user_id?: string | null;
  resolved_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface InventoryMovementResponse {
  id: string;
  inventory_id: string;
  purchase_order_item_id: string;
  shipment_item_id: string;
  movement_type: InventoryMovementType;
  quantity: number;
  before_available: number;
  after_available: number;
  before_reserved: number;
  after_reserved: number;
  notes?: string | null;
  created_at: string;
}

export interface ShipmentResponse {
  id: string;
  shipment_number: string;
  purchase_order_id: string;
  order_number: string;
  supplier_organization_id: string;
  supplier_organization_name: string;
  buyer_organization_id: string;
  buyer_organization_name: string;
  created_by_user_id: string;
  status: ShipmentStatus;
  carrier_code: string;
  carrier_name?: string | null;
  tracking_number: string;
  carrier_tracking_number?: string | null;
  carrier_metadata: Record<string, unknown>;
  origin_city?: string | null;
  origin_state?: string | null;
  origin_country?: string | null;
  destination_city?: string | null;
  destination_state?: string | null;
  destination_country?: string | null;
  destination_address?: string | null;
  notes?: string | null;
  dispatched_at?: string | null;
  estimated_delivery_date?: string | null;
  actual_delivery_date?: string | null;
  cancelled_at?: string | null;
  cancellation_reason?: string | null;
  created_at: string;
  updated_at: string;
  items: ShipmentItemResponse[];
  tracking_events: ShipmentTrackingEventResponse[];
  milestones: ShipmentMilestoneResponse[];
  delivery_confirmation?: DeliveryConfirmationResponse | null;
  exceptions: DeliveryExceptionResponse[];
}

export interface ShipmentListResponse {
  items: ShipmentResponse[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface PurchaseOrderFulfilmentResponse {
  purchase_order_id: string;
  order_number: string;
  po_status: PurchaseOrderStatus;
  fulfilment_status: FulfilmentStatus;
  supplier_organization_id: string;
  supplier_organization_name: string;
  buyer_organization_id: string;
  buyer_organization_name: string;
  total_ordered_quantity: number;
  total_allocated_quantity: number;
  total_shipped_quantity: number;
  total_delivered_quantity: number;
  total_cancelled_quantity: number;
  total_returned_quantity: number;
  total_outstanding_quantity: number;
  backordered_quantity: number;
  is_backordered: boolean;
  fulfilment_percentage: number;
  is_partially_fulfilled: boolean;
  is_fully_fulfilled: boolean;
  items: PurchaseOrderItemResponse[];
  shipments: ShipmentResponse[];
}

export interface BackorderCancelRequest {
  purchase_order_item_id?: string | null;
  cancel_quantity: number;
  reason?: string | null;
}

export interface EligiblePurchaseOrderListResponse {
  items: PurchaseOrderFulfilmentResponse[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

// --- Blind Inventory Discovery (Phase 1: Organization Privacy Preferences) ---

export interface BlindDiscoveryPreferencesResponse {
  organization_id: string;
  blind_discovery_enabled: boolean;
  blind_allow_exact_match: boolean;
  blind_allow_potential_match: boolean;
  blind_min_order_quantity: number;
  blind_permitted_categories: string[];
  updated_at: string;
}

export interface BlindDiscoveryPreferencesUpdateRequest {
  blind_discovery_enabled?: boolean;
  blind_allow_exact_match?: boolean;
  blind_allow_potential_match?: boolean;
  blind_min_order_quantity?: number;
  blind_permitted_categories?: string[];
}

export interface BlindSearchRequest {
  query: string;
  required_quantity: number;
  category?: string;
  manufacturer?: string;
}

export interface BlindSearchResultItem {
  anon_supplier_ref: string;
  part_id: string;
  canonical_part_number: string;
  part_name: string;
  manufacturer?: string | null;
  category?: string | null;
  specs: Record<string, unknown>;
  match_type: string;
  compatibility_classification: string;
  requires_engineering_validation: boolean;
  condition: PartCondition;
  availability_band: string;
  distance_band: string;
}

export interface BlindSearchResponse {
  query: string;
  required_quantity: number;
  total: number;
  items: BlindSearchResultItem[];
}

export interface BlindOfferResponse {
  id: string;
  offered_quantity: number;
  unit_price: string | number;
  currency: string;
  condition: PartCondition;
  delivery_estimate: string;
  notes?: string | null;
  status: string;
  created_at: string;
}

export interface DisclosedOrganizationInfo {
  organization_id: string;
  name: string;
  org_type: string;
  city: string;
  state: string;
  country: string;
  contact_email: string;
  contact_phone?: string | null;
}

export interface BlindRequestResponse {
  id: string;
  request_number: string;
  role: "BUYER" | "SUPPLIER";
  anon_buyer_ref: string;
  anon_supplier_ref: string;
  part_id: string;
  requested_part_number: string;
  requested_part_name: string;
  required_quantity: number;
  specifications: Record<string, unknown>;
  delivery_requirements?: string | null;
  status: string;
  disclosure_status: "HIDDEN" | "PENDING" | "DISCLOSED" | "REJECTED";
  disclosure_requested_by?: "BUYER" | "SUPPLIER" | null;
  buyer_disclosure_approved: boolean;
  supplier_disclosure_approved: boolean;
  disclosed_at?: string | null;
  disclosed_partner?: DisclosedOrganizationInfo | null;
  accepted_offer_id?: string | null;
  purchase_order_id?: string | null;
  offers: BlindOfferResponse[];
  created_at: string;
  updated_at: string;
}

export interface BlindRequestListResponse {
  items: BlindRequestResponse[];
  total: number;
}

export interface AcceptBlindOfferResponse {
  request: BlindRequestResponse;
  offer: BlindOfferResponse;
  purchase_order_id: string;
  po_number: string;
  reserved_quantity: number;
}
