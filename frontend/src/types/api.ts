export interface HealthResponse {
  status: "ok" | "degraded";
  database: "connected" | "disconnected";
  postgis: boolean;
  detail?: string;
}
