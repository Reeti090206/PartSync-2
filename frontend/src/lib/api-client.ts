import { api, ApiError, apiRequest, getApiBaseUrl } from "@/lib/api";
import type { HealthResponse } from "@/types/api";

export { api, ApiError, apiRequest, getApiBaseUrl };

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  return apiRequest<T>(path, {
    method: options.method,
    headers: options.headers,
    body: options.body,
  });
}

export async function fetchBackendHealth(): Promise<HealthResponse> {
  return api.health.check();
}
