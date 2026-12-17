"use client";

import * as React from "react";
import { CheckCircle2, Edit3, Play, RefreshCw, XCircle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Select } from "@/components/ui/select";
import {
  AlertBanner,
  EmptyState,
  ErrorState,
  LoadingState,
  Spinner,
} from "@/components/ui/states";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { RowReviewDialog } from "@/components/imports/row-review-dialog";
import { api, ApiError } from "@/lib/api";
import type {
  ImportJobSummary,
  ImportPreviewResponse,
  ImportRowPreview,
  ImportRowValidationStatus,
} from "@/types/api";

function getValidationBadge(status: ImportRowValidationStatus) {
  switch (status) {
    case "VALID":
      return "success" as const;
    case "WARNING":
      return "warning" as const;
    case "MANUAL_REVIEW":
      return "info" as const;
    case "DUPLICATE":
    case "INVALID":
      return "destructive" as const;
    default:
      return "secondary" as const;
  }
}

export interface ImportPreviewWorkspaceProps {
  importId: string;
  orgVerified: boolean;
  onJobUpdated: (job: ImportJobSummary) => void;
}

export function ImportPreviewWorkspace({
  importId,
  orgVerified,
  onJobUpdated,
}: ImportPreviewWorkspaceProps) {
  const [preview, setPreview] = React.useState<ImportPreviewResponse | null>(null);
  const [statusFilter, setStatusFilter] = React.useState<string>("ALL");
  const [page, setPage] = React.useState(1);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  const [reviewingRow, setReviewingRow] = React.useState<ImportRowPreview | null>(null);
  const [actionBusy, setActionBusy] = React.useState(false);
  const [actionError, setActionError] = React.useState<string | null>(null);
  const [confirmExecuteOpen, setConfirmExecuteOpen] = React.useState(false);
  const [idempotencyKey] = React.useState(() =>
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `import-${Date.now()}`
  );

  const loadPreview = React.useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.imports.preview(importId, {
        validation_status:
          statusFilter === "ALL"
            ? undefined
            : (statusFilter as ImportRowValidationStatus),
        page,
        page_size: 25,
      });
      setPreview(data);
      onJobUpdated(data.job);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to load import preview."
      );
    } finally {
      setLoading(false);
    }
  }, [importId, statusFilter, page, onJobUpdated]);

  React.useEffect(() => {
    void loadPreview();
  }, [loadPreview]);

  async function handleApprove() {
    setActionError(null);
    setActionBusy(true);
    try {
      const updated = await api.imports.approve(importId);
      onJobUpdated(updated);
      await loadPreview();
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.message : "Failed to approve import."
      );
    } finally {
      setActionBusy(false);
    }
  }

  async function handleExecute() {
    setActionError(null);
    setActionBusy(true);
    try {
      const updated = await api.imports.execute(importId, {
        idempotency_key: idempotencyKey,
      });
      setConfirmExecuteOpen(false);
      onJobUpdated(updated);
      await loadPreview();
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.message : "Import execution failed."
      );
    } finally {
      setActionBusy(false);
    }
  }

  async function handleCancel() {
    setActionError(null);
    setActionBusy(true);
    try {
      const updated = await api.imports.cancel(importId);
      onJobUpdated(updated);
      await loadPreview();
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.message : "Failed to cancel import."
      );
    } finally {
      setActionBusy(false);
    }
  }

  if (loading && !preview) {
    return (
      <LoadingState
        title="Loading import preview"
        description="Fetching normalized rows, canonical matches, and expected inventory changes."
      />
    );
  }

  if (error || !preview) {
    return (
      <ErrorState
        title="Unable to load preview"
        message={error ?? "Unknown preview error."}
        onRetry={() => void loadPreview()}
      />
    );
  }

  const { job, expected_changes } = preview;
  const isTerminal =
    job.workflow_status === "COMPLETED" ||
    job.workflow_status === "COMPLETED_WITH_ERRORS" ||
    job.workflow_status === "FAILED" ||
    job.workflow_status === "CANCELLED";
  const isApproved = job.workflow_status === "APPROVED";
  const totalPages = Math.max(1, Math.ceil(preview.total / preview.page_size));

  return (
    <div className="space-y-4">
      {actionError ? (
        <AlertBanner variant="error" title="Import action failed">
          {actionError}
        </AlertBanner>
      ) : null}

      {!orgVerified ? (
        <AlertBanner variant="warning" title="Organization verification required before execution">
          Your organization is not yet VERIFIED. You can upload, map, and preview files now,
          but live network inventory updates require Network Admin verification.
        </AlertBanner>
      ) : null}

      {job.workflow_status === "COMPLETED" || job.workflow_status === "COMPLETED_WITH_ERRORS" ? (
        <AlertBanner
          variant={job.failed_rows > 0 ? "warning" : "success"}
          title={
            job.workflow_status === "COMPLETED"
              ? "Inventory import completed cleanly"
              : "Import completed with isolated row errors"
          }
        >
          Imported {job.imported_rows} row(s), created {job.new_parts_created} new canonical
          part(s), skipped {job.skipped_rows} row(s), and isolated {job.failed_rows} failed row(s).
        </AlertBanner>
      ) : null}

      {/* Summary & Expected Changes Cards */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-slate-500">Total Rows</p>
            <p className="mt-1 text-xl font-semibold text-slate-900">{job.total_rows}</p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-slate-500">Expected Inserts</p>
            <p className="mt-1 text-xl font-semibold text-emerald-700">
              {expected_changes.expected_inserts}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-slate-500">Expected Updates</p>
            <p className="mt-1 text-xl font-semibold text-blue-700">
              {expected_changes.expected_updates}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-slate-500">Needs Review</p>
            <p className="mt-1 text-xl font-semibold text-amber-700">
              {expected_changes.blocking_review_count}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-slate-500">New Parts</p>
            <p className="mt-1 text-xl font-semibold text-slate-900">
              {expected_changes.new_parts_to_create}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-slate-500">Errors / Skipped</p>
            <p className="mt-1 text-xl font-semibold text-red-700">
              {expected_changes.expected_errors} / {expected_changes.expected_skips}
            </p>
          </CardContent>
        </Card>
      </div>

      {/* Preview Table Card */}
      <Card>
        <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle>Staging Preview &amp; Manual Review</CardTitle>
            <CardDescription>
              Workflow status: <span className="font-semibold text-slate-900">{job.workflow_status}</span>.
              Fuzzy matches and unmatched rows must be confirmed or skipped before approval.
            </CardDescription>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="w-48">
              <Select
                aria-label="Filter rows by validation status"
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setPage(1);
                }}
                options={[
                  { value: "ALL", label: "All Row Statuses" },
                  { value: "MANUAL_REVIEW", label: "Needs Manual Review" },
                  { value: "VALID", label: "Valid Only" },
                  { value: "WARNING", label: "Warnings Only" },
                  { value: "INVALID", label: "Invalid Only" },
                  { value: "DUPLICATE", label: "Duplicates Only" },
                ]}
              />
            </div>

            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void loadPreview()}
              disabled={loading || actionBusy}
            >
              <RefreshCw className="h-4 w-4" />
              Refresh
            </Button>
          </div>
        </CardHeader>

        <CardContent className="space-y-4">
          {preview.items.length === 0 ? (
            <EmptyState
              title="No rows match this filter"
              description="Clear the status filter or adjust column mapping to view staged rows."
            />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>#</TableHead>
                  <TableHead>Uploaded Part &amp; Name</TableHead>
                  <TableHead>Normalized</TableHead>
                  <TableHead>Qty / Price</TableHead>
                  <TableHead>Validation</TableHead>
                  <TableHead>Canonical Match</TableHead>
                  <TableHead>Action / Exec</TableHead>
                  <TableHead className="text-right">Review</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {preview.items.map((row) => (
                  <TableRow key={row.id}>
                    <TableCell className="font-mono text-xs text-slate-500">
                      {row.row_number}
                    </TableCell>
                    <TableCell>
                      <p className="font-medium text-slate-900">
                        {row.raw_part_number || <span className="text-red-600">Missing PN</span>}
                      </p>
                      <p className="text-xs text-slate-500 max-w-xs truncate">
                        {row.raw_name || "No name"}
                      </p>
                    </TableCell>
                    <TableCell>
                      <p className="font-mono text-xs text-slate-800">
                        {row.normalized_part_number ?? "—"}
                      </p>
                      <p className="text-[11px] text-slate-500">
                        {row.normalized_manufacturer ?? "No OEM"}
                      </p>
                    </TableCell>
                    <TableCell>
                      <p className="text-xs font-medium text-slate-900">
                        {row.normalized_quantity ?? row.raw_quantity ?? "—"}{" "}
                        {row.normalized_unit ?? row.raw_unit ?? ""}
                      </p>
                      <p className="text-[11px] text-slate-500">
                        {row.unit_price !== null && row.unit_price !== undefined
                          ? `${row.currency} ${row.unit_price}`
                          : "No price"}
                      </p>
                      {row.existing_reserved_quantity ? (
                        <p className="text-[10px] text-amber-700">
                          Reserved: {row.existing_reserved_quantity}
                        </p>
                      ) : null}
                    </TableCell>
                    <TableCell>
                      <Badge variant={getValidationBadge(row.validation_status)}>
                        {row.validation_status}
                      </Badge>
                      {row.errors.length > 0 ? (
                        <p className="text-[11px] text-red-700 mt-1 max-w-[200px]">
                          {row.errors[0].message}
                        </p>
                      ) : row.warnings.length > 0 ? (
                        <p className="text-[11px] text-amber-700 mt-1 max-w-[200px]">
                          {row.warnings[0].message}
                        </p>
                      ) : null}
                    </TableCell>
                    <TableCell>
                      <Badge
                        variant={
                          row.matched_part_id
                            ? "success"
                            : row.create_new_part_approved
                              ? "info"
                              : "warning"
                        }
                      >
                        {row.match_status}
                      </Badge>
                      {row.match_candidates.length > 0 && !row.matched_part_id ? (
                        <p className="text-[11px] text-slate-500 mt-1">
                          {row.match_candidates.length} candidate(s)
                        </p>
                      ) : null}
                    </TableCell>
                    <TableCell>
                      <Badge variant="outline">{row.action}</Badge>
                      {isTerminal ? (
                        <p className="text-[11px] text-slate-500 mt-1">
                          {row.execution_status}
                        </p>
                      ) : null}
                    </TableCell>
                    <TableCell className="text-right">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => setReviewingRow(row)}
                      >
                        <Edit3 className="h-3.5 w-3.5" />
                        {isTerminal ? "Inspect" : "Review"}
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}

          {/* Pagination */}
          <div className="flex flex-col gap-3 border-t border-slate-200 pt-4 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-xs text-slate-500">
              Page {page} of {totalPages} ({preview.total} staged rows)
            </p>
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={page <= 1 || loading}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                Previous
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={page >= totalPages || loading}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              >
                Next
              </Button>
            </div>
          </div>

          {/* Workflow Confirmation Action Bar */}
          {!isTerminal ? (
            <div className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-200 pt-4">
              <Button
                type="button"
                variant="outline"
                disabled={actionBusy}
                onClick={handleCancel}
              >
                <XCircle className="h-4 w-4" />
                Cancel Import
              </Button>
              <Button
                type="button"
                variant={isApproved ? "outline" : "default"}
                disabled={actionBusy || !expected_changes.ready_to_approve}
                onClick={handleApprove}
              >
                <CheckCircle2 className="h-4 w-4" />
                {isApproved ? "Approved" : "Approve Import"}
              </Button>
              <Button
                type="button"
                disabled={actionBusy || !isApproved || !orgVerified}
                onClick={() => setConfirmExecuteOpen(true)}
              >
                {actionBusy ? (
                  <>
                    <Spinner className="h-4 w-4 text-white" />
                    Processing...
                  </>
                ) : (
                  <>
                    <Play className="h-4 w-4" />
                    Execute Stock Import
                  </>
                )}
              </Button>
            </div>
          ) : null}
        </CardContent>
      </Card>

      <RowReviewDialog
        importId={importId}
        row={reviewingRow}
        locked={isTerminal}
        onClose={() => setReviewingRow(null)}
        onSaved={() => void loadPreview()}
      />

      <Dialog open={confirmExecuteOpen} onOpenChange={setConfirmExecuteOpen}>
        <DialogContent onClose={() => setConfirmExecuteOpen(false)}>
          <DialogHeader>
            <DialogTitle>Confirm Inventory Execution</DialogTitle>
            <DialogDescription>
              This commits {expected_changes.expected_inserts} insert(s) and{" "}
              {expected_changes.expected_updates} update(s) into live verified organization
              stock ({expected_changes.new_parts_to_create} new canonical part(s)). Existing active
              reservations are protected.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={actionBusy}
              onClick={() => setConfirmExecuteOpen(false)}
            >
              Back to Preview
            </Button>
            <Button type="button" disabled={actionBusy} onClick={handleExecute}>
              {actionBusy ? "Executing..." : "Confirm & Commit Stock"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
