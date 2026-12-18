"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ArrowRight,
  Package,
  Plus,
  Search,
  Truck,
} from "lucide-react";
import { useAuth } from "@/components/auth/auth-provider";
import {
  FulfilmentStatusBadge,
  ShipmentStatusBadge,
} from "@/components/logistics/status-badges";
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
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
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
import { api, ApiError } from "@/lib/api";
import type {
  CarrierAdapterInfoResponse,
  PurchaseOrderFulfilmentResponse,
  ShipmentResponse,
  ShipmentStatus,
} from "@/types/api";

const SHIPMENT_STATUS_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "", label: "All Statuses" },
  { value: "CREATED", label: "Created" },
  { value: "READY_FOR_DISPATCH", label: "Ready for Dispatch" },
  { value: "DISPATCHED", label: "Dispatched" },
  { value: "PICKED_UP", label: "Picked Up" },
  { value: "IN_TRANSIT", label: "In Transit" },
  { value: "OUT_FOR_DELIVERY", label: "Out for Delivery" },
  { value: "DELIVERED", label: "Delivered" },
  { value: "DELAYED", label: "Delayed" },
  { value: "DELIVERY_FAILED", label: "Delivery Failed" },
  { value: "RETURNED", label: "Returned" },
  { value: "CANCELLED", label: "Cancelled" },
  { value: "LOST", label: "Lost" },
];

export default function ShipmentsDashboardPage() {
  const router = useRouter();
  const { user } = useAuth();
  const orgType = user?.organization?.org_type;
  const isSupplierOrg = orgType === "SUPPLIER" || orgType === "REPAIR_SHOP";
  const defaultRoleView = orgType === "FACTORY" ? "buyer" : isSupplierOrg ? "supplier" : "all";

  const [roleView, setRoleView] = React.useState<"all" | "buyer" | "supplier">(defaultRoleView);
  const [statusFilter, setStatusFilter] = React.useState<string>("");
  const [searchText, setSearchText] = React.useState<string>("");
  const [appliedQuery, setAppliedQuery] = React.useState<string>("");
  const [page, setPage] = React.useState(1);

  const [shipments, setShipments] = React.useState<ShipmentResponse[]>([]);
  const [total, setTotal] = React.useState(0);
  const [totalPages, setTotalPages] = React.useState(1);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  const [eligiblePos, setEligiblePos] = React.useState<PurchaseOrderFulfilmentResponse[]>([]);
  const [carriers, setCarriers] = React.useState<CarrierAdapterInfoResponse[]>([]);
  const [eligibleLoading, setEligibleLoading] = React.useState(false);

  // Create shipment modal state
  const [selectedPo, setSelectedPo] = React.useState<PurchaseOrderFulfilmentResponse | null>(null);
  const [itemQuantities, setItemQuantities] = React.useState<Record<string, number>>({});
  const [carrierCode, setCarrierCode] = React.useState("INTERNAL");
  const [carrierTrackingNumber, setCarrierTrackingNumber] = React.useState("");
  const [etaDate, setEtaDate] = React.useState("");
  const [notes, setNotes] = React.useState("");
  const [dispatchImmediately, setDispatchImmediately] = React.useState(false);
  const [creating, setCreating] = React.useState(false);
  const [createError, setCreateError] = React.useState<string | null>(null);

  React.useEffect(() => {
    setRoleView(defaultRoleView);
  }, [defaultRoleView]);

  const loadShipments = React.useCallback(async () => {
    if (!user) return;
    setLoading(true);
    setError(null);
    try {
      const res = await api.logistics.listShipments({
        role_view: roleView,
        status: (statusFilter || undefined) as ShipmentStatus | undefined,
        q: appliedQuery || undefined,
        page,
        page_size: 15,
      });
      setShipments(res.items);
      setTotal(res.total);
      setTotalPages(res.total_pages);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load shipments.");
    } finally {
      setLoading(false);
    }
  }, [user, roleView, statusFilter, appliedQuery, page]);

  const loadSupplierHelpers = React.useCallback(async () => {
    if (!user) return;
    setEligibleLoading(true);
    try {
      const [poRes, carrierRes] = await Promise.all([
        api.logistics.eligiblePurchaseOrders({ page: 1, page_size: 10 }),
        api.logistics.carriers(),
      ]);
      setEligiblePos(poRes.items);
      setCarriers(carrierRes);
    } catch {
      // Non-blocking: buyers or unverified views may have empty/restricted eligible supplier POs
      setEligiblePos([]);
    } finally {
      setEligibleLoading(false);
    }
  }, [user]);

  React.useEffect(() => {
    void loadShipments();
  }, [loadShipments]);

  React.useEffect(() => {
    if (user && (isSupplierOrg || roleView === "supplier" || user.role === "NETWORK_ADMIN")) {
      void loadSupplierHelpers();
    }
  }, [user, isSupplierOrg, roleView, loadSupplierHelpers]);

  function openCreateDialog(po: PurchaseOrderFulfilmentResponse) {
    const initialQty: Record<string, number> = {};
    for (const item of po.items) {
      if (item.outstanding_quantity > 0) {
        initialQty[item.id] = item.outstanding_quantity;
      }
    }
    setSelectedPo(po);
    setItemQuantities(initialQty);
    setCarrierCode(carriers[0]?.carrier_code ?? "INTERNAL");
    setCarrierTrackingNumber("");
    setEtaDate("");
    setNotes("");
    setDispatchImmediately(false);
    setCreateError(null);
  }

  async function handleCreateShipment(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedPo) return;

    const lineInputs = selectedPo.items
      .map((item) => ({
        purchase_order_item_id: item.id,
        quantity: Number(itemQuantities[item.id] ?? 0),
      }))
      .filter((entry) => entry.quantity > 0);

    if (lineInputs.length === 0) {
      setCreateError("Specify at least 1 unit across eligible Purchase Order items.");
      return;
    }

    setCreating(true);
    setCreateError(null);
    try {
      const created = await api.logistics.createShipment({
        purchase_order_id: selectedPo.purchase_order_id,
        items: lineInputs,
        carrier_code: carrierCode,
        carrier_tracking_number: carrierTrackingNumber.trim() || undefined,
        estimated_delivery_date: etaDate ? new Date(etaDate).toISOString() : undefined,
        notes: notes.trim() || undefined,
        dispatch_immediately: dispatchImmediately,
        idempotency_key: `ui-${selectedPo.purchase_order_id}-${Date.now()}`,
      });
      setSelectedPo(null);
      await Promise.all([loadShipments(), loadSupplierHelpers()]);
      router.push(`/shipments/${created.id}`);
    } catch (err) {
      setCreateError(err instanceof ApiError ? err.message : "Unable to create shipment.");
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            {isSupplierOrg ? "Shipments & Dispatch" : "Incoming Shipments & Tracking"}
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            {isSupplierOrg
              ? "Prepare partial or full shipments against acknowledged orders, dispatch inventory safely, and publish tracking updates."
              : "Track active deliveries, review carrier milestones, confirm Proof of Delivery, and raise delivery exceptions."}
          </p>
        </div>
        <Link href="/orders">
          <Button variant="outline" size="sm">
            <Package className="h-4 w-4 mr-1.5" /> View Purchase Orders
          </Button>
        </Link>
      </div>

      {/* Supplier Section: POs Ready for Fulfilment */}
      {(isSupplierOrg || roleView === "supplier" || user?.role === "NETWORK_ADMIN") && (
        <Card>
          <CardHeader className="pb-3">
            <div className="flex items-center justify-between gap-3">
              <div>
                <CardTitle className="text-base">Orders Eligible for Fulfilment</CardTitle>
                <CardDescription>
                  Acknowledged, processing, or partially shipped Purchase Orders with unallocated balance.
                </CardDescription>
              </div>
              <Badge variant="outline">{eligiblePos.length} Ready</Badge>
            </div>
          </CardHeader>
          <CardContent>
            {eligibleLoading ? (
              <div className="flex items-center gap-2 text-xs text-slate-500 py-4">
                <Spinner className="h-4 w-4" /> Checking eligible Purchase Orders...
              </div>
            ) : eligiblePos.length === 0 ? (
              <p className="text-xs text-slate-500 py-2">
                No Purchase Orders currently await shipment allocation. Acknowledge incoming orders in{" "}
                <Link href="/orders" className="text-primary underline">
                  Fulfillment Orders
                </Link>{" "}
                first.
              </p>
            ) : (
              <div className="space-y-2">
                {eligiblePos.map((po) => (
                  <div
                    key={po.purchase_order_id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 text-sm"
                  >
                    <div className="space-y-0.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <Link
                          href={`/orders/${po.purchase_order_id}`}
                          className="font-semibold text-slate-900 hover:text-primary"
                        >
                          {po.order_number}
                        </Link>
                        <FulfilmentStatusBadge status={po.fulfilment_status} />
                        {po.is_backordered ? (
                          <Badge variant="warning">Backorder: {po.backordered_quantity}</Badge>
                        ) : null}
                      </div>
                      <p className="text-xs text-slate-600">
                        Buyer: <span className="font-medium">{po.buyer_organization_name}</span> · Ordered:{" "}
                        {po.total_ordered_quantity} · Shipped: {po.total_shipped_quantity} · Remaining:{" "}
                        <span className="font-semibold text-slate-900">
                          {po.total_outstanding_quantity}
                        </span>
                      </p>
                    </div>
                    <Button size="sm" onClick={() => openCreateDialog(po)}>
                      <Plus className="h-3.5 w-3.5 mr-1.5" /> Create Shipment
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {/* Search & Filters */}
      <Card>
        <CardHeader className="pb-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <Select
                value={roleView}
                onChange={(e) => {
                  setRoleView(e.target.value as "all" | "buyer" | "supplier");
                  setPage(1);
                }}
                options={[
                  { value: "all", label: "All Shipments" },
                  { value: "buyer", label: "Incoming (Buyer)" },
                  { value: "supplier", label: "Outgoing (Supplier)" },
                ]}
                className="w-44"
              />
              <Select
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setPage(1);
                }}
                options={SHIPMENT_STATUS_OPTIONS}
                className="w-48"
              />
            </div>

            <form
              className="flex items-center gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                setAppliedQuery(searchText.trim());
                setPage(1);
              }}
            >
              <div className="relative">
                <Search className="h-3.5 w-3.5 text-slate-400 absolute left-2.5 top-2.5" />
                <Input
                  value={searchText}
                  onChange={(e) => setSearchText(e.target.value)}
                  placeholder="Shipment #, tracking, or PO..."
                  className="pl-8 w-56"
                />
              </div>
              <Button type="submit" variant="outline" size="sm">
                Filter
              </Button>
            </form>
          </div>
        </CardHeader>

        <CardContent>
          {loading ? (
            <LoadingState title="Loading shipments..." />
          ) : error ? (
            <ErrorState message={error} onRetry={() => void loadShipments()} />
          ) : shipments.length === 0 ? (
            <EmptyState
              icon={<Truck className="h-5 w-5" />}
              title="No shipments found"
              description="Shipments created from acknowledged Purchase Orders will appear here with real-time milestones."
            />
          ) : (
            <>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Shipment #</TableHead>
                    <TableHead>Order #</TableHead>
                    <TableHead>Counterparty</TableHead>
                    <TableHead>Carrier &amp; Tracking</TableHead>
                    <TableHead>Units</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Updated</TableHead>
                    <TableHead className="text-right">Action</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {shipments.map((s) => {
                    const qtyTotal = s.items.reduce((acc, i) => acc + i.shipped_quantity, 0);
                    const isBuyer = s.buyer_organization_id === user?.organization_id;
                    const counterparty = isBuyer
                      ? s.supplier_organization_name
                      : s.buyer_organization_name;
                    return (
                      <TableRow key={s.id}>
                        <TableCell className="font-medium text-slate-900">
                          <Link href={`/shipments/${s.id}`} className="hover:text-primary">
                            {s.shipment_number}
                          </Link>
                        </TableCell>
                        <TableCell>
                          <Link
                            href={`/orders/${s.purchase_order_id}`}
                            className="text-slate-700 hover:text-primary underline-offset-2 hover:underline"
                          >
                            {s.order_number}
                          </Link>
                        </TableCell>
                        <TableCell className="text-xs text-slate-700">
                          <div>{counterparty}</div>
                          <div className="text-slate-400">
                            {isBuyer ? "Supplier" : "Buyer"}
                          </div>
                        </TableCell>
                        <TableCell className="text-xs">
                          <div className="font-medium text-slate-800">
                            {s.carrier_name || s.carrier_code}
                          </div>
                          <div className="font-mono text-[11px] text-slate-500">
                            {s.carrier_tracking_number || s.tracking_number}
                          </div>
                        </TableCell>
                        <TableCell className="text-xs font-medium">{qtyTotal} units</TableCell>
                        <TableCell>
                          <div className="flex items-center gap-1.5">
                            <ShipmentStatusBadge status={s.status} />
                            {s.exceptions.some((ex) => ex.status === "OPEN") ? (
                              <Badge variant="destructive">Exception</Badge>
                            ) : null}
                          </div>
                        </TableCell>
                        <TableCell className="text-xs text-slate-500">
                          {new Date(s.updated_at).toLocaleDateString()}
                        </TableCell>
                        <TableCell className="text-right">
                          <Link href={`/shipments/${s.id}`}>
                            <Button variant="outline" size="sm">
                              Inspect <ArrowRight className="h-3.5 w-3.5 ml-1" />
                            </Button>
                          </Link>
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>

              {totalPages > 1 ? (
                <div className="mt-4 flex items-center justify-between text-xs text-slate-600">
                  <span>
                    Showing page {page} of {totalPages} ({total} total shipments)
                  </span>
                  <div className="flex items-center gap-2">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={page <= 1}
                      onClick={() => setPage((p) => Math.max(1, p - 1))}
                    >
                      Previous
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={page >= totalPages}
                      onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                    >
                      Next
                    </Button>
                  </div>
                </div>
              ) : null}
            </>
          )}
        </CardContent>
      </Card>

      {/* Supplier Create Shipment Dialog */}
      <Dialog open={selectedPo !== null} onOpenChange={(open) => !open && setSelectedPo(null)}>
        <DialogContent className="max-w-xl" onClose={() => setSelectedPo(null)}>
          <DialogHeader>
            <DialogTitle>Create Shipment — {selectedPo?.order_number}</DialogTitle>
          </DialogHeader>
          {selectedPo ? (
            <form onSubmit={(e) => void handleCreateShipment(e)} className="mt-4 space-y-4">
              {createError ? <AlertBanner variant="error">{createError}</AlertBanner> : null}

              <div className="space-y-2 rounded-md border border-slate-200 bg-slate-50 p-3">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Allocate Line Quantities
                </p>
                {selectedPo.items.map((item) => (
                  <div key={item.id} className="flex items-center justify-between gap-3 text-sm">
                    <div className="min-w-0 flex-1">
                      <div className="font-medium text-slate-900 truncate">
                        {item.part_name_snapshot}
                      </div>
                      <div className="text-xs text-slate-500">
                        Outstanding: {item.outstanding_quantity} {item.unit} (Ordered:{" "}
                        {item.ordered_quantity})
                      </div>
                    </div>
                    <Input
                      type="number"
                      min={0}
                      max={item.outstanding_quantity}
                      value={itemQuantities[item.id] ?? 0}
                      onChange={(e) =>
                        setItemQuantities((prev) => ({
                          ...prev,
                          [item.id]: Math.max(0, Number(e.target.value || 0)),
                        }))
                      }
                      className="w-24"
                    />
                  </div>
                ))}
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <FormField id="ship-carrier" label="Carrier Adapter">
                  <Select
                    id="ship-carrier"
                    value={carrierCode}
                    onChange={(e) => setCarrierCode(e.target.value)}
                    options={
                      carriers.length > 0
                        ? carriers.map((c) => ({
                            value: c.carrier_code,
                            label: `${c.display_name} (${c.mode})`,
                          }))
                        : [
                            { value: "INTERNAL", label: "PartSync Internal" },
                            { value: "MANUAL_EXTERNAL", label: "Manual External Carrier" },
                          ]
                    }
                  />
                </FormField>

                <FormField id="ship-ref" label="Carrier Tracking # (Optional)">
                  <Input
                    id="ship-ref"
                    value={carrierTrackingNumber}
                    onChange={(e) => setCarrierTrackingNumber(e.target.value)}
                    placeholder="e.g. AWB-90210"
                  />
                </FormField>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <FormField id="ship-eta" label="Estimated Delivery Date">
                  <Input
                    id="ship-eta"
                    type="date"
                    value={etaDate}
                    onChange={(e) => setEtaDate(e.target.value)}
                  />
                </FormField>
                <FormField id="ship-notes" label="Dispatch Notes">
                  <Input
                    id="ship-notes"
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    placeholder="Dock / pallet notes"
                  />
                </FormField>
              </div>

              <label className="flex items-center gap-2 text-sm text-slate-700">
                <input
                  type="checkbox"
                  checked={dispatchImmediately}
                  onChange={(e) => setDispatchImmediately(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-300"
                />
                Dispatch immediately and deduct allocated stock on submit
              </label>

              <div className="flex justify-end gap-2 pt-2">
                <Button type="button" variant="outline" onClick={() => setSelectedPo(null)}>
                  Cancel
                </Button>
                <Button type="submit" disabled={creating}>
                  {creating ? <Spinner className="h-3.5 w-3.5 mr-1.5" /> : null}
                  {dispatchImmediately ? "Create & Dispatch" : "Create Shipment"}
                </Button>
              </div>
            </form>
          ) : null}
        </DialogContent>
      </Dialog>
    </div>
  );
}
