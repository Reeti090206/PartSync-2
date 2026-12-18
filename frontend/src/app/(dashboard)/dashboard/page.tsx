"use client";

import * as React from "react";
import Link from "next/link";
import {
  Building2,
  CheckCircle2,
  FileSpreadsheet,
  RefreshCw,
  ShieldCheck,
  UserCheck,
} from "lucide-react";
import { useAuth } from "@/components/auth/auth-provider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { AlertBanner, ErrorState } from "@/components/ui/states";
import { api, ApiError } from "@/lib/api";
import {
  formatOrgType,
  formatUserRole,
  getVerificationBadgeVariant,
} from "@/lib/auth";
import type { HealthResponse, OrgType } from "@/types/api";

function getRoleSummary(orgType: OrgType | undefined, isNetworkAdmin: boolean) {
  if (isNetworkAdmin || orgType === "ADMIN") {
    return {
      heading: "Network Administrator Console",
      summary:
        "Review newly registered factories, suppliers, and repair shops, manage verification statuses, and inspect audit logs.",
      capabilities: [
        "Verify, reject, or suspend organization registrations",
        "Inspect organization verification audit logs",
        "Monitor network-wide service connectivity",
      ],
    };
  }

  switch (orgType) {
    case "FACTORY":
      return {
        heading: "Factory Workspace",
        summary:
          "Search nearby verified spare-parts inventory, compare technical compatibility, and manage RFQs, orders, and shipments.",
        capabilities: [
          "Manage facility profile and geospatial coordinates",
          "Search nearby verified spare-parts inventory with compatibility checks",
          "Create urgent RFQs, compare supplier quotes, and track deliveries",
        ],
      };
    case "SUPPLIER":
      return {
        heading: "Supplier / Dealer Workspace",
        summary:
          "Maintain verified dealer details, upload Excel/CSV stock catalogs, and fulfill factory procurement requests.",
        capabilities: [
          "Manage warehouse address, contact details, and coordinates",
          "Import and normalize Excel/CSV spare-parts catalogs",
          "Respond to factory RFQs, fulfill purchase orders, and dispatch shipments",
        ],
      };
    case "REPAIR_SHOP":
      return {
        heading: "Repair Shop Workspace",
        summary:
          "Expose tested and refurbished industrial components to nearby factories and respond to procurement requests.",
        capabilities: [
          "Maintain workshop profile and coordinates",
          "Import refurbished and used-tested spare parts via Excel/CSV",
          "Submit quotations on compatible factory part requests and manage shipments",
        ],
      };
    default:
      return {
        heading: "Organization Workspace",
        summary: "Manage your PartSync account and organization details.",
        capabilities: ["View organization profile and verification status"],
      };
  }
}

export default function DashboardPage() {
  const { user } = useAuth();
  const [health, setHealth] = React.useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = React.useState<string | null>(null);
  const [healthLoading, setHealthLoading] = React.useState(true);

  const checkHealth = React.useCallback(async () => {
    setHealthLoading(true);
    setHealthError(null);
    try {
      const data = await api.health.check();
      setHealth(data);
    } catch (err) {
      setHealth(null);
      setHealthError(
        err instanceof ApiError
          ? err.message
          : "Failed to reach backend health endpoint."
      );
    } finally {
      setHealthLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void checkHealth();
  }, [checkHealth]);

  const org = user?.organization;
  const isNetworkAdmin = user?.role === "NETWORK_ADMIN";
  const roleInfo = getRoleSummary(org?.org_type, isNetworkAdmin);

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            {roleInfo.heading}
          </h1>
          <p className="text-sm text-slate-600 mt-1">
            Signed in as <span className="font-medium text-slate-900">{user?.full_name}</span>{" "}
            ({formatUserRole(user?.role)})
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Link href="/organization">
            <Button variant="outline" size="sm">
              <Building2 className="h-4 w-4" />
              Organization Profile
            </Button>
          </Link>
          {isNetworkAdmin ? (
            <Link href="/admin">
              <Button size="sm">
                <ShieldCheck className="h-4 w-4" />
                Open Admin Console
              </Button>
            </Link>
          ) : (
            <Link href="/inventory/import">
              <Button size="sm">
                <FileSpreadsheet className="h-4 w-4" />
                Import Stock
              </Button>
            </Link>
          )}
        </div>
      </div>

      {org?.is_synthetic ? (
        <AlertBanner variant="info">
          Demo Mode: Viewing synthetic organization and profile data.
        </AlertBanner>
      ) : null}

      {org && org.verification_status === "PENDING" ? (
        <AlertBanner variant="warning" title="Verification pending">
          Your organization (<strong>{org.name}</strong>) is currently{" "}
          <strong>PENDING</strong> review. A Network Administrator must verify
          your organization before inventory listing and procurement operations are
          enabled.
        </AlertBanner>
      ) : null}

      {org &&
      (org.verification_status === "REJECTED" ||
        org.verification_status === "SUSPENDED") ? (
        <AlertBanner
          variant="error"
          title={`Organization ${org.verification_status.toLowerCase()}`}
        >
          Your organization status is{" "}
          <strong>{org.verification_status}</strong>. Please contact a Network
          Administrator for assistance.
        </AlertBanner>
      ) : null}

      <div className="grid gap-4 md:grid-cols-3">
        <Card>
          <CardHeader className="pb-3">
            <CardDescription className="flex items-center gap-1.5">
              <Building2 className="h-3.5 w-3.5 text-slate-500" />
              Organization
            </CardDescription>
            <CardTitle className="text-base truncate">
              {org?.name ?? "Organization"}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-xs text-slate-600">
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge variant="info">{formatOrgType(org?.org_type)}</Badge>
              <Badge variant={getVerificationBadgeVariant(org?.verification_status)}>
                {org?.verification_status ?? "UNKNOWN"}
              </Badge>
            </div>
            {org ? (
              <p className="text-slate-500">
                {org.city}, {org.state}, {org.country}
              </p>
            ) : null}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <CardDescription className="flex items-center gap-1.5">
              <UserCheck className="h-3.5 w-3.5 text-slate-500" />
              Account Session
            </CardDescription>
            <CardTitle className="text-base truncate">{user?.email}</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-xs text-slate-600">
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge variant="outline">{formatUserRole(user?.role)}</Badge>
              <Badge variant={user?.is_active ? "success" : "destructive"}>
                {user?.is_active ? "Active" : "Inactive"}
              </Badge>
            </div>
            <p className="text-slate-500">
              JWT session authenticated via{" "}
              <code className="rounded bg-slate-100 px-1 py-0.5 text-[11px]">
                /auth/me
              </code>
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <CardDescription>API & Database Connectivity</CardDescription>
            <CardTitle className="text-base">FastAPI + PostgreSQL</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            <div className="flex flex-wrap items-center gap-1.5">
              {healthLoading ? (
                <Badge variant="outline">Checking...</Badge>
              ) : health?.status === "ok" ? (
                <>
                  <Badge variant="success">API Connected</Badge>
                  <Badge variant={health.postgis ? "success" : "warning"}>
                    {health.postgis ? "PostGIS Enabled" : "PostGIS Missing"}
                  </Badge>
                </>
              ) : (
                <Badge variant="destructive">Unreachable</Badge>
              )}
            </div>
            <Button
              variant="outline"
              size="sm"
              onClick={() => void checkHealth()}
              disabled={healthLoading}
              className="mt-1"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${healthLoading ? "animate-spin" : ""}`}
              />
              Re-check Health
            </Button>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Role Capabilities & Workspace Status</CardTitle>
          <CardDescription>{roleInfo.summary}</CardDescription>
        </CardHeader>
        <CardContent>
          <ul className="space-y-2">
            {roleInfo.capabilities.map((cap) => (
              <li
                key={cap}
                className="flex items-start gap-2.5 text-sm text-slate-700"
              >
                <CheckCircle2 className="h-4 w-4 text-primary shrink-0 mt-0.5" />
                <span>{cap}</span>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>

      {healthError ? (
        <ErrorState
          title="Backend health check failed"
          message={healthError}
          onRetry={() => void checkHealth()}
        />
      ) : null}
    </div>
  );
}
