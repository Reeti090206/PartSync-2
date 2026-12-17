import { clearStoredToken, getStoredToken } from "@/lib/auth";
import type {
  ApiErrorBody,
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
  OrganizationCreateRequest,
  OrganizationDetail,
  OrganizationPublic,
  OrganizationUpdateRequest,
  OrganizationVerifyRequest,
  OrgType,
  PaginatedResponse,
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
};
