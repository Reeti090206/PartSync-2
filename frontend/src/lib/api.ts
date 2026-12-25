import { clearStoredToken, getStoredToken } from "@/lib/auth";
import type {
  AcceptBlindOfferResponse,
  ApiErrorBody,
  BackorderCancelRequest,
  BlindDiscoveryPreferencesResponse,
  BlindDiscoveryPreferencesUpdateRequest,
  BlindRequestListResponse,
  BlindRequestResponse,
  BlindSearchRequest,
  BlindSearchResponse,
  CarrierAdapterInfoResponse,
  DeliveryConfirmRequest,
  DeliveryConfirmationResponse,
  DeliveryExceptionCreateRequest,
  DeliveryExceptionResolveRequest,
  DeliveryExceptionResponse,
  EligiblePurchaseOrderListResponse,
  HealthResponse,
  ImportColumnMappingUpdateRequest,
  ImportExecuteRequest,
  ImportJobSummary,
  ImportMatchStatus,
  ImportPreviewResponse,
  ImportQuantityMode,
  ImportRowPreview,
  ImportRowReviewRequest,
  ImportRowValidationStatus,
  ImportWorkflowStatus,
  InventoryMovementResponse,
  ManualTrackingUpdateRequest,
  NotificationListResponse,
  NotificationResponse,
  OrganizationCreateRequest,
  OrganizationDetail,
  OrganizationPublic,
  OrganizationUpdateRequest,
  OrganizationVerifyRequest,
  OrgType,
  PaginatedResponse,
  ProcurementEventResponse,
  PurchaseOrderCreateRequest,
  PurchaseOrderFulfilmentResponse,
  PurchaseOrderListResponse,
  PurchaseOrderResponse,
  PurchaseOrderStatus,
  PurchaseOrderTransitionRequest,
  QuotationListResponse,
  QuotationResponse,
  QuotationStatus,
  QuotationSubmitRequest,
  QuoteComparisonResponse,
  RFQCreateRequest,
  RFQListResponse,
  RFQResponse,
  RFQStatus,
  SelectQuotationRequest,
  SelectQuotationResponse,
  ShipmentCreateRequest,
  ShipmentDispatchRequest,
  ShipmentListResponse,
  ShipmentMilestoneResponse,
  ShipmentResponse,
  ShipmentStatus,
  ShipmentStatusUpdateRequest,
  StockDiscoveryRequest,
  StockDiscoveryResponse,
  SupplierDiscoveryResponse,
  SupplierProfilePublic,
  SupplierProfileSelfResponse,
  SupplierProfileUpdateRequest,
  TokenResponse,
  UserLoginRequest,
  UserProfile,
  UserRegisterRequest,
  VerificationLogItem,
  VerificationStatus,
} from "@/types/api";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details?: Record<string, unknown>;
  readonly fieldErrors?: Record<string, string>;

  constructor(options: {
    status: number;
    code: string;
    message: string;
    details?: Record<string, unknown>;
    fieldErrors?: Record<string, string>;
  }) {
    super(options.message);
    this.name = "ApiError";
    this.status = options.status;
    this.code = options.code;
    this.details = options.details;
    this.fieldErrors = options.fieldErrors;
  }
}

type UnauthorizedHandler = () => void;
let unauthorizedHandler: UnauthorizedHandler | null = null;

export function registerUnauthorizedHandler(
  handler: UnauthorizedHandler | null
): void {
  unauthorizedHandler = handler;
}

export function getApiBaseUrl(): string {
  const raw = process.env.NEXT_PUBLIC_API_BASE_URL?.trim();
  if (!raw) {
    throw new Error(
      "NEXT_PUBLIC_API_BASE_URL is not configured. Set it in frontend/.env.local."
    );
  }
  return raw.replace(/\/+$/, "");
}

interface ValidationDetailItem {
  loc?: Array<string | number>;
  msg?: string;
  type?: string;
}

function parseErrorPayload(
  status: number,
  rawText: string,
  statusText: string
): ApiError {
  if (!rawText) {
    return new ApiError({
      status,
      code: `HTTP_${status}`,
      message: statusText || "Request failed.",
    });
  }

  try {
    const parsed = JSON.parse(rawText) as Partial<ApiErrorBody> & {
      detail?: string | ValidationDetailItem[] | ApiErrorBody;
    };

    // Standard PartSync envelope: { error: { code, message, details } }
    if (parsed.error && typeof parsed.error === "object") {
      return new ApiError({
        status,
        code: parsed.error.code || `HTTP_${status}`,
        message: parsed.error.message || statusText || "Request failed.",
        details: parsed.error.details,
      });
    }

    // FastAPI Pydantic validation error: { detail: [ { loc, msg, type } ] }
    if (Array.isArray(parsed.detail)) {
      const fieldErrors: Record<string, string> = {};
      const messages: string[] = [];
      for (const item of parsed.detail) {
        const msg = item.msg?.replace(/^Value error,\s*/i, "") || "Invalid value.";
        const field =
          item.loc && item.loc.length > 0
            ? String(item.loc[item.loc.length - 1])
            : "";
        if (field && field !== "body" && !fieldErrors[field]) {
          fieldErrors[field] = msg;
        }
        messages.push(field && field !== "body" ? `${field}: ${msg}` : msg);
      }
      return new ApiError({
        status,
        code: "VALIDATION_ERROR",
        message: messages[0] || "Please check the submitted fields.",
        fieldErrors,
      });
    }

    if (typeof parsed.detail === "string") {
      return new ApiError({
        status,
        code: `HTTP_${status}`,
        message: parsed.detail,
      });
    }
  } catch {
    // Fall through to plain text handling
  }

  return new ApiError({
    status,
    code: `HTTP_${status}`,
    message: rawText,
  });
}

export interface ApiRequestOptions extends Omit<RequestInit, "body"> {
  body?: unknown;
  token?: string | null;
  skipAuth?: boolean;
  handleUnauthorized?: boolean;
}

export async function apiRequest<T>(
  path: string,
  options: ApiRequestOptions = {}
): Promise<T> {
  const {
    body,
    token,
    skipAuth = false,
    handleUnauthorized = true,
    headers: customHeaders,
    ...rest
  } = options;

  const baseUrl = getApiBaseUrl();
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const url = `${baseUrl}${normalizedPath}`;

  const headers = new Headers(customHeaders);
  if (body !== undefined && !(body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const resolvedToken = skipAuth ? null : (token ?? getStoredToken());
  if (resolvedToken && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${resolvedToken}`);
  }

  let response: Response;
  try {
    response = await fetch(url, {
      ...rest,
      headers,
      body:
        body === undefined
          ? undefined
          : body instanceof FormData
            ? body
            : JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw new ApiError({
      status: 0,
      code: "NETWORK_ERROR",
      message:
        "Unable to reach the PartSync API server. Verify the backend is running and NEXT_PUBLIC_API_BASE_URL is correct.",
    });
  }

  if (!response.ok) {
    const rawText = await response.text();
    const apiError = parseErrorPayload(
      response.status,
      rawText,
      response.statusText
    );

    if (response.status === 401 && handleUnauthorized && !skipAuth) {
      clearStoredToken();
      unauthorizedHandler?.();
    }

    throw apiError;
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export const api = {
  health: {
    check: () =>
      apiRequest<HealthResponse>("/health", {
        skipAuth: true,
        handleUnauthorized: false,
      }),
  },

  auth: {
    login: (payload: UserLoginRequest) =>
      apiRequest<TokenResponse>("/auth/login", {
        method: "POST",
        body: payload,
        skipAuth: true,
        handleUnauthorized: false,
      }),

    register: (payload: UserRegisterRequest) =>
      apiRequest<TokenResponse>("/auth/register", {
        method: "POST",
        body: payload,
        skipAuth: true,
        handleUnauthorized: false,
      }),

    me: (token?: string) =>
      apiRequest<UserProfile>("/auth/me", {
        method: "GET",
        token,
      }),
  },

  organizations: {
    create: (payload: OrganizationCreateRequest) =>
      apiRequest<OrganizationDetail>("/organizations", {
        method: "POST",
        body: payload,
        skipAuth: true,
        handleUnauthorized: false,
      }),

    list: (params?: {
      org_type?: OrgType;
      verification_status?: VerificationStatus;
      city?: string;
      page?: number;
      page_size?: number;
    }) => {
      const search = new URLSearchParams();
      if (params?.org_type) search.set("org_type", params.org_type);
      if (params?.verification_status) {
        search.set("verification_status", params.verification_status);
      }
      if (params?.city) search.set("city", params.city);
      if (params?.page) search.set("page", String(params.page));
      if (params?.page_size) search.set("page_size", String(params.page_size));
      const qs = search.toString();
      return apiRequest<PaginatedResponse<OrganizationPublic | OrganizationDetail>>(
        `/organizations${qs ? `?${qs}` : ""}`,
        { method: "GET" }
      );
    },

    getById: (orgId: string) =>
      apiRequest<OrganizationDetail | OrganizationPublic>(
        `/organizations/${orgId}`,
        { method: "GET" }
      ),

    updateMe: (payload: OrganizationUpdateRequest) =>
      apiRequest<OrganizationDetail>("/organizations/me", {
        method: "PATCH",
        body: payload,
      }),

    verify: (orgId: string, payload: OrganizationVerifyRequest) =>
      apiRequest<OrganizationDetail>(`/admin/organizations/${orgId}/verify`, {
        method: "POST",
        body: payload,
      }),

    listVerificationLogs: (orgId: string) =>
      apiRequest<VerificationLogItem[]>(
        `/admin/organizations/${orgId}/verification-logs`,
        { method: "GET" }
      ),
  },

  imports: {
    downloadTemplate: async (): Promise<Blob> => {
      const baseUrl = getApiBaseUrl();
      const token = getStoredToken();
      const res = await fetch(`${baseUrl}/imports/template`, {
        method: "GET",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        cache: "no-store",
      });
      if (!res.ok) {
        throw new ApiError({
          status: res.status,
          code: `HTTP_${res.status}`,
          message: "Failed to download CSV sample template.",
        });
      }
      return res.blob();
    },

    upload: (
      file: File,
      options?: {
        quantity_mode?: ImportQuantityMode;
        column_mapping?: Record<string, string>;
        is_synthetic?: boolean;
      }
    ) => {
      const formData = new FormData();
      formData.append("file", file);
      if (options?.quantity_mode) {
        formData.append("quantity_mode", options.quantity_mode);
      }
      if (options?.column_mapping) {
        formData.append("column_mapping", JSON.stringify(options.column_mapping));
      }
      if (options?.is_synthetic !== undefined) {
        formData.append("is_synthetic", String(options.is_synthetic));
      }
      return apiRequest<ImportJobSummary>("/imports/upload", {
        method: "POST",
        body: formData,
      });
    },

    list: (params?: {
      workflow_status?: ImportWorkflowStatus;
      page?: number;
      page_size?: number;
    }) => {
      const search = new URLSearchParams();
      if (params?.workflow_status) {
        search.set("workflow_status", params.workflow_status);
      }
      if (params?.page) search.set("page", String(params.page));
      if (params?.page_size) search.set("page_size", String(params.page_size));
      const qs = search.toString();
      return apiRequest<PaginatedResponse<ImportJobSummary>>(
        `/imports${qs ? `?${qs}` : ""}`,
        { method: "GET" }
      );
    },

    getJob: (importId: string) =>
      apiRequest<ImportJobSummary>(`/imports/${importId}`, {
        method: "GET",
      }),

    updateMapping: (
      importId: string,
      payload: ImportColumnMappingUpdateRequest
    ) =>
      apiRequest<ImportJobSummary>(`/imports/${importId}/mapping`, {
        method: "PUT",
        body: payload,
      }),

    preview: (
      importId: string,
      params?: {
        validation_status?: ImportRowValidationStatus;
        match_status?: ImportMatchStatus;
        page?: number;
        page_size?: number;
      }
    ) => {
      const search = new URLSearchParams();
      if (params?.validation_status) {
        search.set("validation_status", params.validation_status);
      }
      if (params?.match_status) {
        search.set("match_status", params.match_status);
      }
      if (params?.page) search.set("page", String(params.page));
      if (params?.page_size) search.set("page_size", String(params.page_size));
      const qs = search.toString();
      return apiRequest<ImportPreviewResponse>(
        `/imports/${importId}/preview${qs ? `?${qs}` : ""}`,
        { method: "GET" }
      );
    },

    reviewRow: (
      importId: string,
      rowId: string,
      payload: ImportRowReviewRequest
    ) =>
      apiRequest<ImportRowPreview>(`/imports/${importId}/rows/${rowId}`, {
        method: "PATCH",
        body: payload,
      }),

    approve: (importId: string) =>
      apiRequest<ImportJobSummary>(`/imports/${importId}/approve`, {
        method: "POST",
      }),

    execute: (importId: string, payload?: ImportExecuteRequest) =>
      apiRequest<ImportJobSummary>(`/imports/${importId}/execute`, {
        method: "POST",
        body: payload ?? {},
      }),

    cancel: (importId: string) =>
      apiRequest<ImportJobSummary>(`/imports/${importId}/cancel`, {
        method: "POST",
      }),
  },

  suppliers: {
    discover: (params?: {
      q?: string;
      org_type?: string;
      category?: string;
      manufacturer?: string;
      city?: string;
      radius_km?: number;
      use_my_location?: boolean;
      sort_by?: "name" | "distance";
      page?: number;
      page_size?: number;
    }) => {
      const search = new URLSearchParams();
      if (params?.q) search.set("q", params.q);
      if (params?.org_type) search.set("org_type", params.org_type);
      if (params?.category) search.set("category", params.category);
      if (params?.manufacturer) search.set("manufacturer", params.manufacturer);
      if (params?.city) search.set("city", params.city);
      if (params?.radius_km !== undefined) search.set("radius_km", String(params.radius_km));
      if (params?.use_my_location !== undefined) {
        search.set("use_my_location", String(params.use_my_location));
      }
      if (params?.sort_by) search.set("sort_by", params.sort_by);
      if (params?.page) search.set("page", String(params.page));
      if (params?.page_size) search.set("page_size", String(params.page_size));
      const qs = search.toString();
      return apiRequest<SupplierDiscoveryResponse>(
        `/suppliers${qs ? `?${qs}` : ""}`,
        { method: "GET" }
      );
    },

    nearby: (params?: {
      radius_km?: number;
      use_my_location?: boolean;
      lat?: number;
      lon?: number;
      city?: string;
      manufacturer?: string;
      page?: number;
      page_size?: number;
    }) => {
      const search = new URLSearchParams();
      if (params?.radius_km !== undefined) search.set("radius_km", String(params.radius_km));
      if (params?.use_my_location !== undefined) {
        search.set("use_my_location", String(params.use_my_location));
      }
      if (params?.lat !== undefined) search.set("lat", String(params.lat));
      if (params?.lon !== undefined) search.set("lon", String(params.lon));
      if (params?.city) search.set("city", params.city);
      if (params?.manufacturer) search.set("manufacturer", params.manufacturer);
      if (params?.page) search.set("page", String(params.page));
      if (params?.page_size) search.set("page_size", String(params.page_size));
      const qs = search.toString();
      return apiRequest<SupplierDiscoveryResponse>(
        `/suppliers/nearby${qs ? `?${qs}` : ""}`,
        { method: "GET" }
      );
    },

    getProfile: (supplierId: string) =>
      apiRequest<SupplierProfilePublic>(`/suppliers/${supplierId}`, { method: "GET" }),

    getMyProfile: () =>
      apiRequest<SupplierProfileSelfResponse>("/suppliers/me", { method: "GET" }),

    updateMyProfile: (payload: SupplierProfileUpdateRequest) =>
      apiRequest<SupplierProfileSelfResponse>("/suppliers/me", {
        method: "PATCH",
        body: payload,
      }),

    stockDiscovery: (payload: StockDiscoveryRequest) =>
      apiRequest<StockDiscoveryResponse>("/suppliers/stock-discovery", {
        method: "POST",
        body: payload,
      }),

    recommendations: (payload: StockDiscoveryRequest) =>
      apiRequest<StockDiscoveryResponse>("/suppliers/recommendations", {
        method: "POST",
        body: payload,
      }),
  },

  rfqs: {
    create: (payload: RFQCreateRequest) =>
      apiRequest<RFQResponse>("/rfqs", { method: "POST", body: payload }),

    list: (params?: {
      role_view?: "all" | "buyer" | "supplier";
      status?: RFQStatus;
      page?: number;
      page_size?: number;
    }) => {
      const search = new URLSearchParams();
      if (params?.role_view) search.set("role_view", params.role_view);
      if (params?.status) search.set("status", params.status);
      if (params?.page) search.set("page", String(params.page));
      if (params?.page_size) search.set("page_size", String(params.page_size));
      const qs = search.toString();
      return apiRequest<RFQListResponse>(`/rfqs${qs ? `?${qs}` : ""}`, {
        method: "GET",
      });
    },

    get: (rfqId: string) => apiRequest<RFQResponse>(`/rfqs/${rfqId}`, { method: "GET" }),

    send: (rfqId: string) =>
      apiRequest<RFQResponse>(`/rfqs/${rfqId}/send`, { method: "POST" }),

    cancel: (rfqId: string, reason?: string) =>
      apiRequest<RFQResponse>(`/rfqs/${rfqId}/cancel`, {
        method: "POST",
        body: reason ? { reason } : {},
      }),

    close: (rfqId: string, reason?: string) =>
      apiRequest<RFQResponse>(`/rfqs/${rfqId}/close`, {
        method: "POST",
        body: reason ? { reason } : {},
      }),

    decline: (rfqId: string, reason?: string) =>
      apiRequest<RFQResponse>(`/rfqs/${rfqId}/decline`, {
        method: "POST",
        body: reason ? { reason } : {},
      }),

    submitQuotation: (rfqId: string, payload: QuotationSubmitRequest) =>
      apiRequest<QuotationResponse>(`/rfqs/${rfqId}/quotations`, {
        method: "POST",
        body: payload,
      }),

    listQuotations: (rfqId: string) =>
      apiRequest<QuotationResponse[]>(`/rfqs/${rfqId}/quotations`, {
        method: "GET",
      }),

    compare: (rfqId: string) =>
      apiRequest<QuoteComparisonResponse>(`/rfqs/${rfqId}/compare`, {
        method: "GET",
      }),

    selectQuotation: (rfqId: string, payload: SelectQuotationRequest) =>
      apiRequest<SelectQuotationResponse>(`/rfqs/${rfqId}/select-quotation`, {
        method: "POST",
        body: payload,
      }),
  },

  quotations: {
    list: (params?: {
      role_view?: "all" | "buyer" | "supplier";
      status?: QuotationStatus;
      page?: number;
      page_size?: number;
    }) => {
      const search = new URLSearchParams();
      if (params?.role_view) search.set("role_view", params.role_view);
      if (params?.status) search.set("status", params.status);
      if (params?.page) search.set("page", String(params.page));
      if (params?.page_size) search.set("page_size", String(params.page_size));
      const qs = search.toString();
      return apiRequest<QuotationListResponse>(`/quotations${qs ? `?${qs}` : ""}`, {
        method: "GET",
      });
    },

    get: (quotationId: string) =>
      apiRequest<QuotationResponse>(`/quotations/${quotationId}`, { method: "GET" }),

    revise: (quotationId: string, payload: QuotationSubmitRequest) =>
      apiRequest<QuotationResponse>(`/quotations/${quotationId}`, {
        method: "PUT",
        body: payload,
      }),

    withdraw: (quotationId: string) =>
      apiRequest<QuotationResponse>(`/quotations/${quotationId}/withdraw`, {
        method: "POST",
      }),

    reject: (quotationId: string, reason?: string) =>
      apiRequest<QuotationResponse>(`/quotations/${quotationId}/reject`, {
        method: "POST",
        body: reason ? { reason } : {},
      }),
  },

  purchaseOrders: {
    create: (payload: PurchaseOrderCreateRequest) =>
      apiRequest<PurchaseOrderResponse>("/purchase-orders", {
        method: "POST",
        body: payload,
      }),

    list: (params?: {
      role_view?: "all" | "buyer" | "supplier";
      status?: PurchaseOrderStatus;
      page?: number;
      page_size?: number;
    }) => {
      const search = new URLSearchParams();
      if (params?.role_view) search.set("role_view", params.role_view);
      if (params?.status) search.set("status", params.status);
      if (params?.page) search.set("page", String(params.page));
      if (params?.page_size) search.set("page_size", String(params.page_size));
      const qs = search.toString();
      return apiRequest<PurchaseOrderListResponse>(
        `/purchase-orders${qs ? `?${qs}` : ""}`,
        { method: "GET" }
      );
    },

    get: (poId: string) =>
      apiRequest<PurchaseOrderResponse>(`/purchase-orders/${poId}`, { method: "GET" }),

    transition: (poId: string, payload: PurchaseOrderTransitionRequest) =>
      apiRequest<PurchaseOrderResponse>(`/purchase-orders/${poId}/transition`, {
        method: "POST",
        body: payload,
      }),

    timeline: (poId: string) =>
      apiRequest<ProcurementEventResponse[]>(`/purchase-orders/${poId}/timeline`, {
        method: "GET",
      }),
  },

  notifications: {
    list: (params?: { unread_only?: boolean; page?: number; page_size?: number }) => {
      const search = new URLSearchParams();
      if (params?.unread_only) search.set("unread_only", "true");
      if (params?.page) search.set("page", String(params.page));
      if (params?.page_size) search.set("page_size", String(params.page_size));
      const qs = search.toString();
      return apiRequest<NotificationListResponse>(
        `/notifications${qs ? `?${qs}` : ""}`,
        { method: "GET" }
      );
    },

    markRead: (notificationId: string) =>
      apiRequest<NotificationResponse>(`/notifications/${notificationId}/read`, {
        method: "PATCH",
      }),

    markAllRead: () =>
      apiRequest<{ updated_count: number }>("/notifications/read-all", {
        method: "POST",
      }),

    checkExpiringQuotes: (withinHours = 48) =>
      apiRequest<{ alerts_created: number }>(
        `/notifications/check-expiring-quotes?within_hours=${withinHours}`,
        { method: "POST" }
      ),
  },

  logistics: {
    eligiblePurchaseOrders: (params?: { page?: number; page_size?: number }) => {
      const search = new URLSearchParams();
      if (params?.page) search.set("page", String(params.page));
      if (params?.page_size) search.set("page_size", String(params.page_size));
      const qs = search.toString();
      return apiRequest<EligiblePurchaseOrderListResponse>(
        `/logistics/eligible-purchase-orders${qs ? `?${qs}` : ""}`,
        { method: "GET" }
      );
    },

    carriers: () =>
      apiRequest<CarrierAdapterInfoResponse[]>("/logistics/carriers", {
        method: "GET",
      }),

    poFulfilment: (poId: string) =>
      apiRequest<PurchaseOrderFulfilmentResponse>(
        `/purchase-orders/${poId}/fulfilment`,
        { method: "GET" }
      ),

    cancelBackorder: (poId: string, payload: BackorderCancelRequest) =>
      apiRequest<PurchaseOrderFulfilmentResponse>(
        `/purchase-orders/${poId}/cancel-backorder`,
        { method: "POST", body: payload }
      ),

    listShipments: (params?: {
      role_view?: "all" | "buyer" | "supplier";
      status?: ShipmentStatus;
      purchase_order_id?: string;
      q?: string;
      page?: number;
      page_size?: number;
    }) => {
      const search = new URLSearchParams();
      if (params?.role_view) search.set("role_view", params.role_view);
      if (params?.status) search.set("status", params.status);
      if (params?.purchase_order_id) {
        search.set("purchase_order_id", params.purchase_order_id);
      }
      if (params?.q) search.set("q", params.q);
      if (params?.page) search.set("page", String(params.page));
      if (params?.page_size) search.set("page_size", String(params.page_size));
      const qs = search.toString();
      return apiRequest<ShipmentListResponse>(
        `/shipments${qs ? `?${qs}` : ""}`,
        { method: "GET" }
      );
    },

    createShipment: (payload: ShipmentCreateRequest) =>
      apiRequest<ShipmentResponse>("/shipments", {
        method: "POST",
        body: payload,
      }),

    getShipment: (shipmentId: string) =>
      apiRequest<ShipmentResponse>(`/shipments/${shipmentId}`, {
        method: "GET",
      }),

    dispatchShipment: (shipmentId: string, payload: ShipmentDispatchRequest) =>
      apiRequest<ShipmentResponse>(`/shipments/${shipmentId}/dispatch`, {
        method: "POST",
        body: payload,
      }),

    addTrackingEvent: (
      shipmentId: string,
      payload: ManualTrackingUpdateRequest
    ) =>
      apiRequest<ShipmentResponse>(`/shipments/${shipmentId}/tracking-events`, {
        method: "POST",
        body: payload,
      }),

    transitionStatus: (
      shipmentId: string,
      payload: ShipmentStatusUpdateRequest
    ) =>
      apiRequest<ShipmentResponse>(`/shipments/${shipmentId}/status`, {
        method: "POST",
        body: payload,
      }),

    milestones: (shipmentId: string) =>
      apiRequest<ShipmentMilestoneResponse[]>(
        `/shipments/${shipmentId}/milestones`,
        { method: "GET" }
      ),

    confirmDelivery: (shipmentId: string, payload: DeliveryConfirmRequest) =>
      apiRequest<ShipmentResponse>(
        `/shipments/${shipmentId}/confirm-delivery`,
        { method: "POST", body: payload }
      ),

    getDeliveryConfirmation: (shipmentId: string) =>
      apiRequest<DeliveryConfirmationResponse>(
        `/shipments/${shipmentId}/delivery-confirmation`,
        { method: "GET" }
      ),

    reportException: (
      shipmentId: string,
      payload: DeliveryExceptionCreateRequest
    ) =>
      apiRequest<ShipmentResponse>(`/shipments/${shipmentId}/exceptions`, {
        method: "POST",
        body: payload,
      }),

    listExceptions: (shipmentId: string) =>
      apiRequest<DeliveryExceptionResponse[]>(
        `/shipments/${shipmentId}/exceptions`,
        { method: "GET" }
      ),

    resolveException: (
      shipmentId: string,
      exceptionId: string,
      payload: DeliveryExceptionResolveRequest
    ) =>
      apiRequest<DeliveryExceptionResponse>(
        `/shipments/${shipmentId}/exceptions/${exceptionId}/resolve`,
        { method: "POST", body: payload }
      ),

    inventoryMovements: (shipmentId: string) =>
      apiRequest<InventoryMovementResponse[]>(
        `/shipments/${shipmentId}/inventory-movements`,
        { method: "GET" }
      ),
  },

  blindDiscovery: {
    getPreferences: () =>
      apiRequest<BlindDiscoveryPreferencesResponse>(
        "/blind-discovery/preferences",
        { method: "GET" }
      ),

    updatePreferences: (payload: BlindDiscoveryPreferencesUpdateRequest) =>
      apiRequest<BlindDiscoveryPreferencesResponse>(
        "/blind-discovery/preferences",
        { method: "PATCH", body: payload }
      ),

    search: (payload: BlindSearchRequest) =>
      apiRequest<BlindSearchResponse>("/blind-discovery/search", {
        method: "POST",
        body: payload,
      }),

    createRequest: (payload: {
      anon_supplier_ref: string;
      required_quantity: number;
      delivery_requirements?: string;
    }) =>
      apiRequest<BlindRequestResponse>("/blind-discovery/requests", {
        method: "POST",
        body: payload,
      }),

    listRequests: (role?: "BUYER" | "SUPPLIER") =>
      apiRequest<BlindRequestListResponse>(
        `/blind-discovery/requests${role ? `?role=${role}` : ""}`,
        { method: "GET" }
      ),

    respondRequest: (requestId: string, action: "ACCEPT" | "REJECT") =>
      apiRequest<BlindRequestResponse>(
        `/blind-discovery/requests/${requestId}/respond`,
        { method: "POST", body: { action } }
      ),

    submitOffer: (
      requestId: string,
      payload: {
        offered_quantity: number;
        unit_price: string;
        currency?: string;
        condition: string;
        delivery_estimate: string;
        notes?: string;
      }
    ) =>
      apiRequest<BlindRequestResponse>(
        `/blind-discovery/requests/${requestId}/offers`,
        { method: "POST", body: payload }
      ),

    requestDisclosure: (requestId: string) =>
      apiRequest<BlindRequestResponse>(
        `/blind-discovery/requests/${requestId}/disclosure/request`,
        { method: "POST" }
      ),

    approveDisclosure: (requestId: string) =>
      apiRequest<BlindRequestResponse>(
        `/blind-discovery/requests/${requestId}/disclosure/approve`,
        { method: "POST" }
      ),

    rejectDisclosure: (requestId: string) =>
      apiRequest<BlindRequestResponse>(
        `/blind-discovery/requests/${requestId}/disclosure/reject`,
        { method: "POST" }
      ),

    acceptOffer: (offerId: string) =>
      apiRequest<AcceptBlindOfferResponse>(
        `/blind-discovery/offers/${offerId}/accept`,
        { method: "POST" }
      ),
  },
};
