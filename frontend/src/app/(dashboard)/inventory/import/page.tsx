"use client";

import * as React from "react";
import Link from "next/link";
import { Building2 } from "lucide-react";
import { AuthGuard } from "@/components/auth/auth-guard";
import { useAuth } from "@/components/auth/auth-provider";
import { ColumnMappingPanel } from "@/components/imports/column-mapping-panel";
import { ImportHistoryPanel } from "@/components/imports/import-history-panel";
import { ImportPreviewWorkspace } from "@/components/imports/import-preview-workspace";
import { ImportUploadCard } from "@/components/imports/import-upload-card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { AlertBanner } from "@/components/ui/states";
import type { ImportJobSummary } from "@/types/api";

function InventoryImportContent() {
  const { user } = useAuth();
  const [activeJob, setActiveJob] = React.useState<ImportJobSummary | null>(null);
  const [historyRefresh, setHistoryRefresh] = React.useState(0);

  const org = user?.organization;
  const orgVerified = org?.verification_status === "VERIFIED";

  const handleJobUpdated = React.useCallback((updated: ImportJobSummary) => {
    setActiveJob((prev) => {
      if (
        prev &&
        prev.id === updated.id &&
        prev.workflow_status === updated.workflow_status &&
        prev.imported_rows === updated.imported_rows &&
        prev.manual_review_rows === updated.manual_review_rows &&
        prev.approved_at === updated.approved_at
      ) {
        return prev;
      }
      setHistoryRefresh((n) => n + 1);
      return updated;
    });
  }, []);

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            Inventory Import &amp; Normalization
          </h1>
          <p className="text-sm text-slate-600 mt-1">
            Upload CSV or Excel spare-parts catalogs, verify column mappings and canonical matches,
            and safely onboard stock into {org?.name ?? "your organization"}.
          </p>
        </div>

        <div className="flex items-center gap-2">
          {org ? (
            <Badge variant={orgVerified ? "success" : "warning"}>
              Org: {org.verification_status}
            </Badge>
          ) : null}
          <Link href="/organization">
            <Button variant="outline" size="sm">
              <Building2 className="h-4 w-4" />
              Organization
            </Button>
          </Link>
        </div>
      </div>

      {org?.is_synthetic ? (
        <AlertBanner variant="info" title="Demo Mode">
          Demo Mode: Your organization is flagged as synthetic demo data.
        </AlertBanner>
      ) : null}

      <ImportUploadCard
        orgIsSynthetic={org?.is_synthetic ?? false}
        onUploaded={(job) => {
          setActiveJob(job);
          setHistoryRefresh((n) => n + 1);
        }}
      />

      {activeJob ? (
        <div className="space-y-6">
          <ColumnMappingPanel
            job={activeJob}
            onMapped={(mapped) => {
              setActiveJob(mapped);
              setHistoryRefresh((n) => n + 1);
            }}
          />
          <ImportPreviewWorkspace
            importId={activeJob.id}
            orgVerified={orgVerified}
            onJobUpdated={handleJobUpdated}
          />
        </div>
      ) : null}

      <ImportHistoryPanel
        refreshTrigger={historyRefresh}
        selectedJobId={activeJob?.id ?? null}
        onSelectJob={(job) => setActiveJob(job)}
      />
    </div>
  );
}

export default function InventoryImportPage() {
  return (
    <AuthGuard allowedOrgTypes={["FACTORY", "SUPPLIER", "REPAIR_SHOP"]}>
      <InventoryImportContent />
    </AuthGuard>
  );
}
