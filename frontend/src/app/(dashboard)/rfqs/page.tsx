"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ClipboardList, Plus } from "lucide-react";
import { useAuth } from "@/components/auth/auth-provider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { AlertBanner, EmptyState, ErrorState, LoadingState, Spinner } from "@/components/ui/states";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";
import type { RFQListResponse, RFQStatus, RequestUrgency, SupplierProfilePublic } from "@/types/api";

function rfqBadgeVariant(status: RFQStatus): "info" | "success" | "warning" | "destructive" | "secondary" {
  if (status === "RESPONSES_RECEIVED") return "success";
  if (status === "SENT") return "info";
  if (status === "DRAFT") return "warning";
  if (status === "CANCELLED") return "destructive";
  return "secondary";
}

export default function RFQsPage() {
  const router = useRouter();
  const { user } = useAuth();

  const [roleView, setRoleView] = React.useState<"all" | "buyer" | "supplier">("all");
  const [statusFilter, setStatusFilter] = React.useState<string>("");
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [data, setData] = React.useState<RFQListResponse | null>(null);

  // Create Multi-Supplier RFQ Modal
  const [createOpen, setCreateOpen] = React.useState(false);
  const [suppliers, setSuppliers] = React.useState<SupplierProfilePublic[]>([]);
  const [selectedSupplierIds, setSelectedSupplierIds] = React.useState<string[]>([]);
  const [partName, setPartName] = React.useState("");
  const [partNumber, setPartNumber] = React.useState("");
  const [quantity, setQuantity] = React.useState("4");
  const [urgency, setUrgency] = React.useState<RequestUrgency>("HIGH");
  const [notes, setNotes] = React.useState("");
  const [sendNow, setSendNow] = React.useState(true);
  const [submitting, setSubmitting] = React.useState(false);
  const [formError, setFormError] = React.useState<string | null>(null);

  const loadRfqs = React.useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.rfqs.list({
        role_view: roleView,
        status: (statusFilter || undefined) as RFQStatus | undefined,
        page: 1,
        page_size: 40,
      });
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to load RFQs.");
    } finally {
      setLoading(false);
    }
  }, [roleView, statusFilter]);

  React.useEffect(() => {
    void loadRfqs();
  }, [loadRfqs]);

  async function openCreateModal() {
    setCreateOpen(true);
    setFormError(null);
    try {
      const s = await api.suppliers.discover({ page: 1, page_size: 50 });
      setSuppliers(s.items.filter((org) => org.id !== user?.organization_id));
    } catch {
      setSuppliers([]);
    }
  }

  function toggleSupplier(id: string) {
    setSelectedSupplierIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  }

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!partName.trim()) {
      setFormError("Part description / name is required.");
      return;
    }
    if (selectedSupplierIds.length === 0) {
      setFormError("Select at least one verified supplier.");
      return;
    }
    const qty = Number.parseInt(quantity, 10);
    if (!Number.isFinite(qty) || qty <= 0) {
      setFormError("Quantity must be greater than zero.");
      return;
    }

    setSubmitting(true);
    setFormError(null);
    try {
      const created = await api.rfqs.create({
        requested_part_name: partName.trim(),
        requested_part_number: partNumber.trim() || undefined,
        required_quantity: qty,
        urgency,
        technical_notes: notes.trim() || undefined,
        targets: selectedSupplierIds.map((id) => ({ supplier_organization_id: id })),
        send_immediately: sendNow,
      });
      setCreateOpen(false);
      router.push(`/rfqs/${created.id}`);
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : "Failed to create RFQ.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">RFQs & Supplier Quotations</h1>
          <p className="text-sm text-slate-500 mt-1">
            Manage outbound buyer RFQs, compare multi-supplier quotations, or respond to incoming quote requests.
          </p>
        </div>
        <Button onClick={() => void openCreateModal()}>
          <Plus className="h-4 w-4 mr-1.5" /> New Multi-Supplier RFQ
        </Button>
      </div>

      <Card>
        <CardContent className="pt-6 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            {(["all", "buyer", "supplier"] as const).map((rv) => (
              <Button
                key={rv}
                size="sm"
                variant={roleView === rv ? "default" : "outline"}
                onClick={() => setRoleView(rv)}
              >
                {rv === "all" ? "All RFQs" : rv === "buyer" ? "Buyer Outbound" : "Supplier Inbox"}
              </Button>
            ))}
          </div>
          <div className="w-48">
            <Select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              options={[
                { value: "", label: "All Statuses" },
                { value: "DRAFT", label: "DRAFT" },
                { value: "SENT", label: "SENT" },
                { value: "RESPONSES_RECEIVED", label: "RESPONSES RECEIVED" },
                { value: "CLOSED", label: "CLOSED" },
                { value: "CANCELLED", label: "CANCELLED" },
              ]}
            />
          </div>
        </CardContent>
      </Card>

      {error ? (
        <ErrorState message={error} onRetry={() => void loadRfqs()} />
      ) : loading && !data ? (
        <LoadingState title="Loading RFQs..." />
      ) : data && data.items.length === 0 ? (
        <EmptyState
          title="No RFQs found"
          description="Create an RFQ from Parts Search or click New Multi-Supplier RFQ above."
        />
      ) : data ? (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>RFQ #</TableHead>
              <TableHead>Part Requested</TableHead>
              <TableHead>Qty</TableHead>
              <TableHead>Role</TableHead>
              <TableHead>Urgency</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Suppliers</TableHead>
              <TableHead className="text-right">Action</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.items.map((rfq) => {
              const isBuyer = rfq.buyer_organization_id === user?.organization_id;
              return (
                <TableRow key={rfq.id}>
                  <TableCell className="font-mono text-xs font-medium">{rfq.rfq_number}</TableCell>
                  <TableCell>
                    <p className="font-medium text-slate-900">{rfq.requested_part_name}</p>
                    {rfq.requested_part_number ? (
                      <p className="text-xs text-slate-500">PN: {rfq.requested_part_number}</p>
                    ) : null}
                  </TableCell>
                  <TableCell>
                    {rfq.required_quantity} {rfq.unit}
                  </TableCell>
                  <TableCell>
                    <Badge variant="outline">{isBuyer ? "Buyer" : "Supplier"}</Badge>
                  </TableCell>
                  <TableCell>
                    <Badge variant={rfq.urgency === "CRITICAL" || rfq.urgency === "HIGH" ? "warning" : "secondary"}>
                      {rfq.urgency}
                    </Badge>
                  </TableCell>
                  <TableCell>
                    <Badge variant={rfqBadgeVariant(rfq.status)}>{rfq.status}</Badge>
                  </TableCell>
                  <TableCell className="text-xs text-slate-600">
                    {rfq.targets.length} target(s)
                  </TableCell>
                  <TableCell className="text-right">
                    <Link href={`/rfqs/${rfq.id}`}>
                      <Button variant="outline" size="sm">
                        <ClipboardList className="h-3.5 w-3.5 mr-1" /> Open
                      </Button>
                    </Link>
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      ) : null}

      <Dialog open={createOpen} onOpenChange={setCreateOpen}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>Create Multi-Supplier RFQ</DialogTitle>
            <DialogDescription>
              Invite verified suppliers to submit formal quotations.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleCreate} className="space-y-4">
            {formError ? <AlertBanner variant="error">{formError}</AlertBanner> : null}
            <FormField id="new-rfq-name" label="Part Description / Name" required>
              <Input
                id="new-rfq-name"
                value={partName}
                onChange={(e) => setPartName(e.target.value)}
                placeholder="e.g. Deep Groove Ball Bearing 6205-2RS"
              />
            </FormField>
            <div className="grid grid-cols-3 gap-3">
              <FormField id="new-rfq-pn" label="Part Number">
                <Input
                  id="new-rfq-pn"
                  value={partNumber}
                  onChange={(e) => setPartNumber(e.target.value)}
                  placeholder="6205-2RS"
                />
              </FormField>
              <FormField id="new-rfq-qty" label="Quantity" required>
                <Input
                  id="new-rfq-qty"
                  type="number"
                  min={1}
                  value={quantity}
                  onChange={(e) => setQuantity(e.target.value)}
                />
              </FormField>
              <FormField id="new-rfq-urgency" label="Urgency" required>
                <Select
                  id="new-rfq-urgency"
                  value={urgency}
                  onChange={(e) => setUrgency(e.target.value as RequestUrgency)}
                  options={[
                    { value: "LOW", label: "LOW" },
                    { value: "MEDIUM", label: "MEDIUM" },
                    { value: "HIGH", label: "HIGH" },
                    { value: "CRITICAL", label: "CRITICAL" },
                  ]}
                />
              </FormField>
            </div>
            <div>
              <p className="text-xs font-medium text-slate-700 mb-1.5">
                Target Verified Suppliers ({selectedSupplierIds.length} selected)
              </p>
              <div className="max-h-36 overflow-y-auto rounded-md border border-slate-200 divide-y divide-slate-100">
                {suppliers.length === 0 ? (
                  <p className="p-3 text-xs text-slate-500">No external verified suppliers loaded.</p>
                ) : (
                  suppliers.map((s) => (
                    <label
                      key={s.id}
                      className="flex items-center justify-between px-3 py-2 text-xs hover:bg-slate-50 cursor-pointer"
                    >
                      <span className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={selectedSupplierIds.includes(s.id)}
                          onChange={() => toggleSupplier(s.id)}
                        />
                        <span className="font-medium text-slate-900">{s.name}</span>
                      </span>
                      <span className="text-slate-500">{s.city}</span>
                    </label>
                  ))
                )}
              </div>
            </div>
            <FormField id="new-rfq-notes" label="Technical Notes">
              <Textarea
                id="new-rfq-notes"
                rows={2}
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
              />
            </FormField>
            <label className="inline-flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={sendNow}
                onChange={(e) => setSendNow(e.target.checked)}
              />
              Send immediately to selected suppliers (uncheck to save as Draft)
            </label>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setCreateOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={submitting}>
                {submitting ? <Spinner className="h-4 w-4 mr-2" /> : null}
                {sendNow ? "Create & Send RFQ" : "Save Draft"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
