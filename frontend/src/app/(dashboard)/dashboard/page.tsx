"use client";

import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { fetchBackendHealth } from "@/lib/api-client";
import type { HealthResponse } from "@/types/api";

export default function DashboardPage() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);

  const checkHealth = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchBackendHealth();
      setHealth(data);
    } catch (err) {
      setHealth(null);
      setError(err instanceof Error ? err.message : "Failed to reach backend API");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void checkHealth();
  }, [checkHealth]);

  return (
    <div className="space-y-6 max-w-5xl">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
          System Status & Foundation
        </h1>
        <p className="text-sm text-slate-600 mt-1">
          Verify independent connectivity between the Next.js frontend, FastAPI
          backend, and PostgreSQL + PostGIS database.
        </p>
      </div>

      <div className="grid gap-4 md:grid-cols-3">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Frontend Shell</CardDescription>
            <CardTitle className="text-lg">Next.js + Tailwind + shadcn/ui</CardTitle>
          </CardHeader>
          <CardContent>
            <Badge variant="success">Running</Badge>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Backend API</CardDescription>
            <CardTitle className="text-lg">FastAPI Modular Monolith</CardTitle>
          </CardHeader>
          <CardContent>
            {loading ? (
              <Badge variant="outline">Checking...</Badge>
            ) : health?.status === "ok" ? (
              <Badge variant="success">Connected</Badge>
            ) : (
              <Badge variant="destructive">Unreachable</Badge>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Database Engine</CardDescription>
            <CardTitle className="text-lg">PostgreSQL + PostGIS</CardTitle>
          </CardHeader>
          <CardContent className="flex items-center gap-2">
            {loading ? (
              <Badge variant="outline">Checking...</Badge>
            ) : health?.database === "connected" ? (
              <>
                <Badge variant="success">Connected</Badge>
                <Badge variant={health.postgis ? "success" : "warning"}>
                  {health.postgis ? "PostGIS Enabled" : "PostGIS Missing"}
                </Badge>
              </>
            ) : (
              <Badge variant="destructive">Disconnected</Badge>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between space-y-0">
          <div>
            <CardTitle>Backend Health Endpoint Verification</CardTitle>
            <CardDescription className="mt-1">
              Live response from{" "}
              <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">
                GET /api/v1/health
              </code>
            </CardDescription>
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void checkHealth()}
            disabled={loading}
          >
            <RefreshCw className={`mr-2 h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Re-check
          </Button>
        </CardHeader>
        <CardContent>
          {error ? (
            <div className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700">
              {error}
            </div>
          ) : (
            <pre className="rounded-md border border-slate-200 bg-slate-50 p-4 text-xs text-slate-800 overflow-x-auto">
              {JSON.stringify(health, null, 2)}
            </pre>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
