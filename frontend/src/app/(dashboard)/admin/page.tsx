"use client";

import * as React from "react";
import { RefreshCw, ShieldCheck } from "lucide-react";
import { AuthGuard } from "@/components/auth/auth-guard";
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
import { FormField } from "@/components/ui/form-field";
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
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";
import { formatOrgType, getVerificationBadgeVariant } from "@/lib/auth";
import type {
  OrganizationDetail,
  VerificationLogItem,
  VerificationStatus,
} from "@/types/api";

function AdminConsoleContent() {
  const [orgs, setOrgs] = React.useState<OrganizationDetail[]>([]);
  const [statusFilter, setStatusFilter] = React.useState<string>("ALL");
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  const [selectedOrg, setSelectedOrg] = React.useState<OrganizationDetail | null>(
    null
  );
  const [newStatus, setNewStatus] = React.useState<
    "VERIFIED" | "REJECTED" | "SUSPENDED"
  >("VERIFIED");
  const [reason, setReason] = React.useState("");
  const [verifyError, setVerifyError] = React.useState<string | null>(null);
  const [verifying, setVerifying] = React.useState(false);

  const [logsOrg, setLogsOrg] = React.useState<OrganizationDetail | null>(null);
  const [logs, setLogs] = React.useState<VerificationLogItem[]>([]);
  const [logsLoading, setLogsLoading] = React.useState(false);

  const loadOrganizations = React.useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.organizations.list({
        verification_status:
          statusFilter === "ALL"
            ? undefined
            : (statusFilter as VerificationStatus),
        page: 1,
        page_size: 50,
      });
      setOrgs(res.items as OrganizationDetail[]);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Failed to load organizations directory."
      );
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  React.useEffect(() => {
    void loadOrganizations();
  }, [loadOrganizations]);

  function openVerifyDialog(org: OrganizationDetail) {
    setSelectedOrg(org);
    setNewStatus(
      org.verification_status === "VERIFIED" ? "SUSPENDED" : "VERIFIED"
    );
    setReason("");
    setVerifyError(null);
  }

  async function handleVerifySubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedOrg) return;

    setVerifyError(null);
    setVerifying(true);
    try {
      await api.organizations.verify(selectedOrg.id, {
        new_status: newStatus,
        reason: reason.trim() || null,
      });
      setSelectedOrg(null);
      await loadOrganizations();
    } catch (err) {
      setVerifyError(
        err instanceof ApiError ? err.message : "Failed to update status."
      );
    } finally {
      setVerifying(false);
    }
  }

  async function openLogsDialog(org: OrganizationDetail) {
    setLogsOrg(org);
    setLogsLoading(true);
    setLogs([]);
    try {
      const data = await api.organizations.listVerificationLogs(org.id);
      setLogs(data);
    } catch {
      setLogs([]);
    } finally {
      setLogsLoading(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            Network Admin Console
          </h1>
          <p className="text-sm text-slate-600 mt-1">
            Review organization registrations, manage verification statuses, and
            inspect audit trails.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Select
            aria-label="Filter by verification status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="w-44"
            options={[
              { value: "ALL", label: "All Statuses" },
              { value: "PENDING", label: "Pending" },
              { value: "VERIFIED", label: "Verified" },
              { value: "REJECTED", label: "Rejected" },
              { value: "SUSPENDED", label: "Suspended" },
            ]}
          />
          <Button
            variant="outline"
            size="sm"
            onClick={() => void loadOrganizations()}
            disabled={loading}
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </Button>
        </div>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Organizations Directory</CardTitle>
          <CardDescription>
            Showing {orgs.length} organization{orgs.length === 1 ? "" : "s"}
          </CardDescription>
        </CardHeader>
        <CardContent>
          {loading ? (
            <LoadingState title="Loading organizations" />
          ) : error ? (
            <ErrorState
              title="Failed to load directory"
              message={error}
              onRetry={() => void loadOrganizations()}
            />
          ) : orgs.length === 0 ? (
            <EmptyState
              icon={<ShieldCheck className="h-5 w-5" />}
              title="No organizations found"
              description="No organizations match the selected verification status filter."
            />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Organization</TableHead>
                  <TableHead>Type</TableHead>
                  <TableHead>Location</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {orgs.map((org) => (
                  <TableRow key={org.id}>
                    <TableCell>
                      <div className="font-medium text-slate-900">
                        {org.name}
                      </div>
                      <div className="text-xs text-slate-500">
                        {org.contact_email}
                      </div>
                    </TableCell>
                    <TableCell>
                      <Badge variant="info">{formatOrgType(org.org_type)}</Badge>
                    </TableCell>
                    <TableCell className="text-slate-600">
                      {org.city}, {org.state}
                    </TableCell>
                    <TableCell>
                      <Badge
                        variant={getVerificationBadgeVariant(
                          org.verification_status
                        )}
                      >
                        {org.verification_status}
                      </Badge>
                    </TableCell>
                    <TableCell>
                      <div className="flex items-center gap-2">
                        {org.org_type !== "ADMIN" ? (
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => openVerifyDialog(org)}
                          >
                            Update Status
                          </Button>
                        ) : null}
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => void openLogsDialog(org)}
                        >
                          Logs
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Dialog
        open={Boolean(selectedOrg)}
        onOpenChange={(open) => {
          if (!open) setSelectedOrg(null);
        }}
      >
        <DialogContent onClose={() => setSelectedOrg(null)}>
          <DialogHeader>
            <DialogTitle>Update Verification Status</DialogTitle>
            <DialogDescription>
              Change verification status for{" "}
              <strong>{selectedOrg?.name}</strong>.
            </DialogDescription>
          </DialogHeader>

          <form onSubmit={handleVerifySubmit} className="mt-4 space-y-4">
            {verifyError ? (
              <AlertBanner variant="error">{verifyError}</AlertBanner>
            ) : null}

            <FormField id="verify-status" label="New Status" required>
              <Select
                id="verify-status"
                value={newStatus}
                onChange={(e) =>
                  setNewStatus(
                    e.target.value as "VERIFIED" | "REJECTED" | "SUSPENDED"
                  )
                }
                options={[
                  { value: "VERIFIED", label: "VERIFIED" },
                  { value: "REJECTED", label: "REJECTED" },
                  { value: "SUSPENDED", label: "SUSPENDED" },
                ]}
              />
            </FormField>

            <FormField id="verify-reason" label="Audit Reason">
              <Textarea
                id="verify-reason"
                rows={3}
                placeholder="Reason for verification decision..."
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </FormField>

            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setSelectedOrg(null)}
                disabled={verifying}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={verifying}>
                {verifying ? (
                  <>
                    <Spinner className="h-4 w-4 text-white" />
                    Updating...
                  </>
                ) : (
                  "Confirm Status Change"
                )}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog
        open={Boolean(logsOrg)}
        onOpenChange={(open) => {
          if (!open) setLogsOrg(null);
        }}
      >
        <DialogContent onClose={() => setLogsOrg(null)}>
          <DialogHeader>
            <DialogTitle>Verification Audit Logs</DialogTitle>
            <DialogDescription>
              History for <strong>{logsOrg?.name}</strong>
            </DialogDescription>
          </DialogHeader>

          <div className="mt-4">
            {logsLoading ? (
              <LoadingState title="Loading audit logs" />
            ) : logs.length === 0 ? (
              <EmptyState
                title="No verification logs"
                description="No status changes have been recorded for this organization yet."
              />
            ) : (
              <div className="max-h-72 overflow-y-auto space-y-2">
                {logs.map((log) => (
                  <div
                    key={log.id}
                    className="rounded-md border border-slate-200 bg-slate-50 p-3 text-xs"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-medium text-slate-900">
                        {log.previous_status} &rarr; {log.new_status}
                      </span>
                      <span className="text-slate-500">
                        {new Date(log.created_at).toLocaleString()}
                      </span>
                    </div>
                    {log.reason ? (
                      <p className="mt-1 text-slate-600">{log.reason}</p>
                    ) : null}
                  </div>
                ))}
              </div>
            )}
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

export default function AdminPage() {
  return (
    <AuthGuard allowedRoles={["NETWORK_ADMIN"]}>
      <AdminConsoleContent />
    </AuthGuard>
  );
}
