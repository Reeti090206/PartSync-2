"use client";

import * as React from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  ClipboardCheck,
  MapPin,
  Package,
  Truck,
} from "lucide-react";
import { useAuth } from "@/components/auth/auth-provider";
import {
  ExceptionSeverityBadge,
  ExceptionStatusBadge,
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
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import {
  AlertBanner,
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
import type {
  DeliveryExceptionStatus,
  DeliveryExceptionType,
  InventoryMovementResponse,
  PurchaseOrderFulfilmentResponse,
  ShipmentResponse,
  ShipmentStatus,
} from "@/types/api";

const SUPPLIER_ALLOWED_TRANSITIONS: Record<ShipmentStatus, ShipmentStatus[]> = {
  CREATED: ["READY_FOR_DISPATCH", "DISPATCHED", "CANCELLED"],
  READY_FOR_DISPATCH: ["DISPATCHED", "CANCELLED"],
  DISPATCHED: ["PICKED_UP", "IN_TRANSIT", "DELAYED", "CANCELLED", "LOST"],
  PICKED_UP: ["IN_TRANSIT", "OUT_FOR_DELIVERY", "DELAYED", "CANCELLED", "LOST"],
  IN_TRANSIT: ["OUT_FOR_DELIVERY", "DELIVERED", "DELAYED", "DELIVERY_FAILED", "LOST", "RETURNED"],
  OUT_FOR_DELIVERY: ["DELIVERED", "DELAYED", "DELIVERY_FAILED", "RETURNED", "LOST"],
  DELAYED: ["IN_TRANSIT", "OUT_FOR_DELIVERY", "DELIVERED", "DELIVERY_FAILED", "RETURNED", "LOST"],
  DELIVERY_FAILED: ["OUT_FOR_DELIVERY", "IN_TRANSIT", "DELIVERED", "RETURNED", "LOST", "CANCELLED"],
  DELIVERED: [],
  CANCELLED: [],
  LOST: [],
  RETURNED: [],
};

const POD_ELIGIBLE_STATUSES = new Set<ShipmentStatus>([
  "IN_TRANSIT",
  "OUT_FOR_DELIVERY",
  "DELAYED",
  "DELIVERY_FAILED",
  "DELIVERED",
]);

const STANDARD_MILESTONE_FLOW = [
  "CREATED",
  "DISPATCHED",
  "PICKED_UP",
  "IN_TRANSIT",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
] as const;

export default function ShipmentDetailPage() {
  const params = useParams<{ id: string }>();
  const shipmentId = params.id;
  const { user } = useAuth();

  const [shipment, setShipment] = React.useState<ShipmentResponse | null>(null);
  const [poFulfilment, setPoFulfilment] = React.useState<PurchaseOrderFulfilmentResponse | null>(null);
  const [movements, setMovements] = React.useState<InventoryMovementResponse[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  const [busy, setBusy] = React.useState(false);
  const [actionMsg, setActionMsg] = React.useState<string | null>(null);
  const [actionError, setActionError] = React.useState<string | null>(null);

  // Supplier action inputs
  const [targetStatus, setTargetStatus] = React.useState<string>("");
  const [statusLocation, setStatusLocation] = React.useState("");
  const [statusNotes, setStatusNotes] = React.useState("");
  const [carrierRefInput, setCarrierRefInput] = React.useState("");
  const [confirmPhysicalReturn, setConfirmPhysicalReturn] = React.useState(false);

  // Tracking checkpoint inputs
  const [trackDesc, setTrackDesc] = React.useState("");
  const [trackLocation, setTrackLocation] = React.useState("");

  // POD inputs (Buyer)
  const [recipientName, setRecipientName] = React.useState("");
  const [proofRef, setProofRef] = React.useState("");
  const [podNotes, setPodNotes] = React.useState("");
  const [verifiedCondition, setVerifiedCondition] = React.useState(true);

  // Exception inputs
  const [excType, setExcType] = React.useState<DeliveryExceptionType>("DELAYED");
  const [excSeverity, setExcSeverity] = React.useState<"LOW" | "MEDIUM" | "HIGH" | "CRITICAL">("MEDIUM");
  const [excDescription, setExcDescription] = React.useState("");
  const [excUpdateStatus, setExcUpdateStatus] = React.useState(true);

  // Resolve exception notes per ID
  const [resolveNotesById, setResolveNotesById] = React.useState<Record<string, string>>({});

  const loadData = React.useCallback(async () => {
    if (!user) return;
    setLoading(true);
    setError(null);
    try {
      const sData = await api.logistics.getShipment(shipmentId);
      setShipment(sData);
      setCarrierRefInput(sData.carrier_tracking_number ?? "");

      const nextOptions = SUPPLIER_ALLOWED_TRANSITIONS[sData.status] ?? [];
      setTargetStatus(nextOptions[0] ?? "");

      const poProm = api.logistics.poFulfilment(sData.purchase_order_id).catch(() => null);
      const isSupOrAdmin =
        user.role === "NETWORK_ADMIN" ||
        user.organization_id === sData.supplier_organization_id;
      const movProm = isSupOrAdmin
        ? api.logistics.inventoryMovements(sData.id).catch(() => [])
        : Promise.resolve([]);

      const [poData, movData] = await Promise.all([poProm, movProm]);
      setPoFulfilment(poData);
      setMovements(movData);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load shipment details.");
    } finally {
      setLoading(false);
    }
  }, [user, shipmentId]);

  React.useEffect(() => {
    void loadData();
  }, [loadData]);

  async function runAction(fn: () => Promise<void>, successText: string) {
    setBusy(true);
    setActionMsg(null);
    setActionError(null);
    try {
      await fn();
      setActionMsg(successText);
      await loadData();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <LoadingState title="Loading shipment workspace..." />;
  if (error || !shipment) {
    return (
      <ErrorState
        message={error ?? "Shipment not found."}
        onRetry={() => void loadData()}
      />
    );
  }

  const isSupplier = shipment.supplier_organization_id === user?.organization_id;
  const isBuyer = shipment.buyer_organization_id === user?.organization_id;
  const isAdmin = user?.role === "NETWORK_ADMIN";
  const canSupplierManage = isSupplier || isAdmin;
  const canBuyerConfirmPod = (isBuyer || isAdmin) && !shipment.delivery_confirmation && POD_ELIGIBLE_STATUSES.has(shipment.status);

  const allowedTransitions = SUPPLIER_ALLOWED_TRANSITIONS[shipment.status] ?? [];
  const canPreDispatchCancelByBuyer =
    isBuyer &&
    !canSupplierManage &&
    (shipment.status === "CREATED" || shipment.status === "READY_FOR_DISPATCH");

  const recordedMilestoneCodes = new Set(shipment.milestones.map((m) => m.milestone_code));
  const totalShippedUnits = shipment.items.reduce((acc, i) => acc + i.shipped_quantity, 0);
  const totalDeliveredUnits = shipment.items.reduce((acc, i) => acc + i.delivered_quantity, 0);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <Link href="/shipments">
              <Button variant="outline" size="sm">
                <ArrowLeft className="h-4 w-4 mr-1" /> Shipments
              </Button>
            </Link>
            <h1 className="text-xl font-semibold text-slate-900">
              {shipment.shipment_number}
            </h1>
            <ShipmentStatusBadge status={shipment.status} />
          </div>
          <p className="text-xs text-slate-600">
            Order{" "}
            <Link
              href={`/orders/${shipment.purchase_order_id}`}
              className="font-medium text-primary underline-offset-2 hover:underline"
            >
              {shipment.order_number}
            </Link>{" "}
            · {shipment.supplier_organization_name} &rarr; {shipment.buyer_organization_name}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <Badge variant="outline">Tracking: {shipment.tracking_number}</Badge>
          {shipment.carrier_tracking_number ? (
            <Badge variant="info">Carrier Ref: {shipment.carrier_tracking_number}</Badge>
          ) : null}
        </div>
      </div>

      {actionMsg ? <AlertBanner variant="success">{actionMsg}</AlertBanner> : null}
      {actionError ? <AlertBanner variant="error">{actionError}</AlertBanner> : null}

      {/* Summary & Milestone Strip */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <Card className="lg:col-span-2">
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Route &amp; Milestones</CardTitle>
            <CardDescription>
              Carrier: {shipment.carrier_name || shipment.carrier_code} ·{" "}
              {shipment.origin_city || "Origin N/A"} &rarr;{" "}
              {shipment.destination_city || "Destination N/A"}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-2">
              {STANDARD_MILESTONE_FLOW.map((code) => {
                const done = recordedMilestoneCodes.has(code);
                const match = shipment.milestones.find((m) => m.milestone_code === code);
                return (
                  <div
                    key={code}
                    className={`rounded-md border p-2 text-xs ${
                      done
                        ? "border-emerald-200 bg-emerald-50/60 text-emerald-900"
                        : "border-slate-200 bg-slate-50 text-slate-400"
                    }`}
                  >
                    <div className="font-semibold truncate">{code.replace(/_/g, " ")}</div>
                    <div className="mt-1 text-[10px]">
                      {match ? new Date(match.occurred_at).toLocaleDateString() : "Pending"}
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs border-t border-slate-100 pt-3">
              <div>
                <div className="text-slate-500">Allocated / Shipped</div>
                <div className="font-semibold text-slate-900">{totalShippedUnits} units</div>
              </div>
              <div>
                <div className="text-slate-500">Confirmed Delivered</div>
                <div className="font-semibold text-slate-900">{totalDeliveredUnits} units</div>
              </div>
              <div>
                <div className="text-slate-500">Dispatched At</div>
                <div className="font-medium text-slate-800">
                  {shipment.dispatched_at
                    ? new Date(shipment.dispatched_at).toLocaleString()
                    : "Not yet dispatched"}
                </div>
              </div>
              <div>
                <div className="text-slate-500">
                  {shipment.actual_delivery_date ? "Delivered At" : "Estimated Delivery"}
                </div>
                <div className="font-medium text-slate-800">
                  {shipment.actual_delivery_date
                    ? new Date(shipment.actual_delivery_date).toLocaleString()
                    : shipment.estimated_delivery_date
                      ? new Date(shipment.estimated_delivery_date).toLocaleDateString()
                      : "TBD"}
                </div>
              </div>
            </div>

            {shipment.destination_address ? (
              <div className="flex items-start gap-2 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
                <MapPin className="h-3.5 w-3.5 mt-0.5 shrink-0 text-slate-500" />
                <span>
                  Delivery Destination: {shipment.destination_address}
                  {shipment.destination_city ? `, ${shipment.destination_city}` : ""}
                  {shipment.destination_state ? `, ${shipment.destination_state}` : ""}
                </span>
              </div>
            ) : null}
          </CardContent>
        </Card>

        {/* Proof of Delivery Card */}
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base flex items-center gap-2">
              <ClipboardCheck className="h-4 w-4 text-primary" /> Proof of Delivery
            </CardTitle>
            <CardDescription>
              Verified recipient delivery confirmation &amp; condition audit.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            {shipment.delivery_confirmation ? (
              <div className="space-y-2 rounded-md border border-emerald-200 bg-emerald-50/50 p-3 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-emerald-900">POD Verified</span>
                  <Badge variant={shipment.delivery_confirmation.verified_condition ? "success" : "warning"}>
                    {shipment.delivery_confirmation.verified_condition
                      ? "Condition OK"
                      : "Condition Flagged"}
                  </Badge>
                </div>
                <div>
                  <span className="text-slate-500">Recipient:</span>{" "}
                  <span className="font-medium text-slate-900">
                    {shipment.delivery_confirmation.recipient_name}
                  </span>
                </div>
                <div>
                  <span className="text-slate-500">Confirmed:</span>{" "}
                  {new Date(shipment.delivery_confirmation.confirmed_at).toLocaleString()}
                </div>
                {shipment.delivery_confirmation.proof_reference ? (
                  <div>
                    <span className="text-slate-500">Receipt Ref:</span>{" "}
                    <span className="font-mono">{shipment.delivery_confirmation.proof_reference}</span>
                  </div>
                ) : null}
                {shipment.delivery_confirmation.has_proof_document ? (
                  <Badge variant="outline">Document Recorded</Badge>
                ) : null}
                {shipment.delivery_confirmation.delivery_notes ? (
                  <p className="text-slate-700 pt-1">
                    {shipment.delivery_confirmation.delivery_notes}
                  </p>
                ) : null}
              </div>
            ) : canBuyerConfirmPod ? (
              <form
                className="space-y-3"
                onSubmit={(e) => {
                  e.preventDefault();
                  void runAction(async () => {
                    await api.logistics.confirmDelivery(shipment.id, {
                      recipient_name: recipientName.trim(),
                      proof_reference: proofRef.trim() || undefined,
                      delivery_notes: podNotes.trim() || undefined,
                      verified_condition: verifiedCondition,
                    });
                    setRecipientName("");
                    setProofRef("");
                    setPodNotes("");
                  }, "Proof of Delivery confirmed.");
                }}
              >
                <FormField id="pod-recipient" label="Recipient Full Name" required>
                  <Input
                    id="pod-recipient"
                    value={recipientName}
                    onChange={(e) => setRecipientName(e.target.value)}
                    placeholder="Receiving Engineer / Storekeeper"
                    required
                  />
                </FormField>
                <FormField id="pod-ref" label="Receipt / Challan Ref">
                  <Input
                    id="pod-ref"
                    value={proofRef}
                    onChange={(e) => setProofRef(e.target.value)}
                    placeholder="e.g. GRN-2026-441"
                  />
                </FormField>
                <FormField id="pod-notes" label="Inspection Notes">
                  <Input
                    id="pod-notes"
                    value={podNotes}
                    onChange={(e) => setPodNotes(e.target.value)}
                    placeholder="Packaging intact, sealed bearings verified"
                  />
                </FormField>
                <label className="flex items-center gap-2 text-xs text-slate-700">
                  <input
                    type="checkbox"
                    checked={verifiedCondition}
                    onChange={(e) => setVerifiedCondition(e.target.checked)}
                    className="h-4 w-4 rounded border-slate-300"
                  />
                  Parts received in acceptable condition
                </label>
                <Button type="submit" className="w-full" disabled={busy || !recipientName.trim()}>
                  {busy ? <Spinner className="h-3.5 w-3.5 mr-1.5" /> : <CheckCircle2 className="h-3.5 w-3.5 mr-1.5" />}
                  Confirm Delivery (POD)
                </Button>
              </form>
            ) : (
              <p className="text-xs text-slate-500">
                Proof of Delivery confirmation becomes available to the buyer once the shipment is in transit or out for delivery.
              </p>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Line Items + PO Fulfilment Progress */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Shipment Line Items</CardTitle>
            <CardDescription>Items allocated to {shipment.shipment_number}</CardDescription>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Part #</TableHead>
                  <TableHead>Part Name</TableHead>
                  <TableHead>Shipped</TableHead>
                  <TableHead>Delivered</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {shipment.items.map((item) => (
                  <TableRow key={item.id}>
                    <TableCell className="font-mono text-xs">
                      {item.part_number_snapshot || "—"}
                    </TableCell>
                    <TableCell className="text-sm font-medium text-slate-900">
                      {item.part_name_snapshot || "Part Line"}
                    </TableCell>
                    <TableCell className="text-xs">
                      {item.shipped_quantity} {item.unit}
                    </TableCell>
                    <TableCell className="text-xs">
                      {item.delivered_quantity} {item.unit}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>

        {poFulfilment ? (
          <Card>
            <CardHeader className="pb-3">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <CardTitle className="text-base">PO Fulfilment Progress</CardTitle>
                  <CardDescription>
                    Aggregated across all shipments on {poFulfilment.order_number}
                  </CardDescription>
                </div>
                <FulfilmentStatusBadge status={poFulfilment.fulfilment_status} />
              </div>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <div>
                <div className="flex justify-between mb-1">
                  <span className="text-slate-600">Delivered Progress</span>
                  <span className="font-semibold text-slate-900">
                    {poFulfilment.fulfilment_percentage}%
                  </span>
                </div>
                <div className="h-2 w-full rounded-full bg-slate-100 overflow-hidden">
                  <div
                    className="h-full bg-primary transition-all"
                    style={{ width: `${Math.min(100, poFulfilment.fulfilment_percentage)}%` }}
                  />
                </div>
              </div>

              <div className="grid grid-cols-3 gap-2 rounded-md border border-slate-200 bg-slate-50 p-2.5">
                <div>
                  <div className="text-slate-500">Ordered</div>
                  <div className="font-semibold text-slate-900">{poFulfilment.total_ordered_quantity}</div>
                </div>
                <div>
                  <div className="text-slate-500">Shipped</div>
                  <div className="font-semibold text-slate-900">{poFulfilment.total_shipped_quantity}</div>
                </div>
                <div>
                  <div className="text-slate-500">Backordered</div>
                  <div className="font-semibold text-slate-900">{poFulfilment.backordered_quantity}</div>
                </div>
              </div>

              {poFulfilment.shipments.length > 1 ? (
                <div className="space-y-1">
                  <div className="font-medium text-slate-700">Shipments on this Order:</div>
                  <div className="flex flex-wrap gap-1.5">
                    {poFulfilment.shipments.map((sib) => (
                      <Link key={sib.id} href={`/shipments/${sib.id}`}>
                        <Badge variant={sib.id === shipment.id ? "default" : "outline"}>
                          {sib.shipment_number} ({sib.status})
                        </Badge>
                      </Link>
                    ))}
                  </div>
                </div>
              ) : null}
            </CardContent>
          </Card>
        ) : null}
      </div>

      {/* Supplier Controls & Manual Carrier Checkpoints */}
      {(canSupplierManage && allowedTransitions.length > 0) || canPreDispatchCancelByBuyer ? (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base flex items-center gap-2">
                <Truck className="h-4 w-4 text-primary" /> Fulfilment &amp; Status Controls
              </CardTitle>
              <CardDescription>
                Advance shipment state or trigger stock dispatch reconciliation.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              {canSupplierManage && (shipment.status === "CREATED" || shipment.status === "READY_FOR_DISPATCH") ? (
                <div className="rounded-md border border-blue-200 bg-blue-50/50 p-3 flex flex-wrap items-center justify-between gap-3">
                  <div className="text-xs text-blue-900">
                    Ready to physically hand over stock? Dispatch deducts reserved supplier units atomically.
                  </div>
                  <Button
                    size="sm"
                    disabled={busy}
                    onClick={() =>
                      void runAction(async () => {
                        await api.logistics.dispatchShipment(shipment.id, {
                          carrier_tracking_number: carrierRefInput.trim() || undefined,
                          location_text: statusLocation.trim() || undefined,
                          notes: statusNotes.trim() || undefined,
                        });
                        setStatusNotes("");
                      }, "Shipment dispatched and inventory reconciled.")
                    }
                  >
                    <Truck className="h-3.5 w-3.5 mr-1.5" /> Dispatch Now
                  </Button>
                </div>
              ) : null}

              {canPreDispatchCancelByBuyer ? (
                <div className="flex items-center justify-between gap-3 rounded-md border border-slate-200 p-3 text-xs">
                  <span>Pre-dispatch shipment cancellation releases allocated stock cleanly.</span>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={busy}
                    onClick={() =>
                      void runAction(async () => {
                        await api.logistics.transitionStatus(shipment.id, {
                          target_status: "CANCELLED",
                          description: "Cancelled by buyer prior to dispatch",
                        });
                      }, "Shipment cancelled prior to dispatch.")
                    }
                  >
                    Cancel Shipment
                  </Button>
                </div>
              ) : null}

              {canSupplierManage && allowedTransitions.length > 0 ? (
                <form
                  className="space-y-3"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (!targetStatus) return;
                    void runAction(async () => {
                      await api.logistics.transitionStatus(shipment.id, {
                        target_status: targetStatus as ShipmentStatus,
                        location_text: statusLocation.trim() || undefined,
                        description: statusNotes.trim() || undefined,
                        carrier_tracking_number: carrierRefInput.trim() || undefined,
                        confirm_physical_return: confirmPhysicalReturn,
                        idempotency_key: `ui-st-${shipment.id}-${targetStatus}-${Date.now()}`,
                      });
                      setStatusNotes("");
                      setConfirmPhysicalReturn(false);
                    }, `Shipment updated to ${targetStatus}.`);
                  }}
                >
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <FormField id="next-status" label="Target Status">
                      <Select
                        id="next-status"
                        value={targetStatus}
                        onChange={(e) => setTargetStatus(e.target.value)}
                        options={allowedTransitions.map((st) => ({
                          value: st,
                          label: st.replace(/_/g, " "),
                        }))}
                      />
                    </FormField>
                    <FormField id="status-loc" label="Current Hub / City">
                      <Input
                        id="status-loc"
                        value={statusLocation}
                        onChange={(e) => setStatusLocation(e.target.value)}
                        placeholder="e.g. Pune Transit Hub"
                      />
                    </FormField>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <FormField id="carrier-ref-up" label="Carrier Tracking Ref">
                      <Input
                        id="carrier-ref-up"
                        value={carrierRefInput}
                        onChange={(e) => setCarrierRefInput(e.target.value)}
                        placeholder="Optional AWB / Docket #"
                      />
                    </FormField>
                    <FormField id="status-notes" label="Update Notes">
                      <Input
                        id="status-notes"
                        value={statusNotes}
                        onChange={(e) => setStatusNotes(e.target.value)}
                        placeholder="Checkpoint or handover remarks"
                      />
                    </FormField>
                  </div>

                  {(targetStatus === "RETURNED" || targetStatus === "CANCELLED") ? (
                    <label className="flex items-center gap-2 text-xs text-slate-700">
                      <input
                        type="checkbox"
                        checked={confirmPhysicalReturn}
                        onChange={(e) => setConfirmPhysicalReturn(e.target.checked)}
                        className="h-4 w-4 rounded border-slate-300"
                      />
                      Confirm physical return received into supplier inventory (restocks available quantity)
                    </label>
                  ) : null}

                  <Button type="submit" disabled={busy || !targetStatus}>
                    {busy ? <Spinner className="h-3.5 w-3.5 mr-1.5" /> : null}
                    Apply Status Update
                  </Button>
                </form>
              ) : null}
            </CardContent>
          </Card>

          {canSupplierManage ? (
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-base">Add Carrier Tracking Checkpoint</CardTitle>
                <CardDescription>
                  Append a manual transit checkpoint without altering shipment lifecycle state.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <form
                  className="space-y-3"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void runAction(async () => {
                      await api.logistics.addTrackingEvent(shipment.id, {
                        description: trackDesc.trim(),
                        location_text: trackLocation.trim() || undefined,
                        idempotency_key: `ui-ev-${shipment.id}-${Date.now()}`,
                      });
                      setTrackDesc("");
                      setTrackLocation("");
                    }, "Tracking checkpoint appended.");
                  }}
                >
                  <FormField id="trk-loc" label="Location / Facility">
                    <Input
                      id="trk-loc"
                      value={trackLocation}
                      onChange={(e) => setTrackLocation(e.target.value)}
                      placeholder="Nagpur Sorting Facility"
                    />
                  </FormField>
                  <FormField id="trk-desc" label="Checkpoint Description" required>
                    <Textarea
                      id="trk-desc"
                      value={trackDesc}
                      onChange={(e) => setTrackDesc(e.target.value)}
                      placeholder="Scanned at regional hub, cleared customs / weighbridge"
                      required
                    />
                  </FormField>
                  <Button type="submit" variant="outline" disabled={busy || trackDesc.trim().length < 3}>
                    Record Tracking Checkpoint
                  </Button>
                </form>
              </CardContent>
            </Card>
          ) : null}
        </div>
      ) : null}

      {/* Exceptions & Tracking Timeline */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-amber-600" /> Delivery Exceptions
            </CardTitle>
            <CardDescription>
              Report delays, damaged goods, short counts, or resolve open incidents.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {shipment.exceptions.length === 0 ? (
              <p className="text-xs text-slate-500">No delivery exceptions reported.</p>
            ) : (
              <div className="space-y-2.5">
                {shipment.exceptions.map((ex) => {
                  const isOpen = ex.status === "OPEN" || ex.status === "UNDER_REVIEW";
                  return (
                    <div
                      key={ex.id}
                      className="rounded-md border border-slate-200 bg-slate-50 p-3 space-y-2 text-xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5">
                          <span className="font-semibold text-slate-900">
                            {ex.exception_type.replace(/_/g, " ")}
                          </span>
                          <ExceptionSeverityBadge severity={ex.severity} />
                        </div>
                        <ExceptionStatusBadge status={ex.status} />
                      </div>
                      <p className="text-slate-700">{ex.description}</p>
                      {ex.resolution_notes ? (
                        <p className="text-emerald-800 bg-emerald-50 border border-emerald-200 rounded px-2 py-1">
                          Resolution: {ex.resolution_notes}
                        </p>
                      ) : null}
                      {isOpen ? (
                        <div className="flex items-center gap-2 pt-1">
                          <Input
                            value={resolveNotesById[ex.id] ?? ""}
                            onChange={(e) =>
                              setResolveNotesById((prev) => ({ ...prev, [ex.id]: e.target.value }))
                            }
                            placeholder="Resolution notes..."
                            className="h-8 text-xs"
                          />
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={busy || (resolveNotesById[ex.id] ?? "").trim().length < 3}
                            onClick={() =>
                              void runAction(async () => {
                                await api.logistics.resolveException(shipment.id, ex.id, {
                                  status: "RESOLVED" as DeliveryExceptionStatus,
                                  resolution_notes: (resolveNotesById[ex.id] ?? "").trim(),
                                });
                              }, "Exception marked resolved.")
                            }
                          >
                            Resolve
                          </Button>
                        </div>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            )}

            <form
              className="border-t border-slate-100 pt-3 space-y-3"
              onSubmit={(e) => {
                e.preventDefault();
                void runAction(async () => {
                  await api.logistics.reportException(shipment.id, {
                    exception_type: excType,
                    severity: excSeverity,
                    description: excDescription.trim(),
                    update_shipment_status: excUpdateStatus,
                  });
                  setExcDescription("");
                }, "Delivery exception reported.");
              }}
            >
              <p className="text-xs font-semibold text-slate-700">Report New Exception</p>
              <div className="grid grid-cols-2 gap-2">
                <Select
                  value={excType}
                  onChange={(e) => setExcType(e.target.value as DeliveryExceptionType)}
                  options={[
                    { value: "DELAYED", label: "Delayed" },
                    { value: "DAMAGED", label: "Damaged" },
                    { value: "SHORT_QUANTITY", label: "Short Quantity" },
                    { value: "WRONG_PART", label: "Wrong Part" },
                    { value: "FAILED_ATTEMPT", label: "Failed Delivery Attempt" },
                    { value: "LOST", label: "Lost" },
                    ...(canSupplierManage ? [{ value: "CANCELLED", label: "Cancelled" }] : []),
                    { value: "RETURNED", label: "Returned" },
                  ]}
                />
                <Select
                  value={excSeverity}
                  onChange={(e) =>
                    setExcSeverity(e.target.value as "LOW" | "MEDIUM" | "HIGH" | "CRITICAL")
                  }
                  options={[
                    { value: "LOW", label: "Low Severity" },
                    { value: "MEDIUM", label: "Medium Severity" },
                    { value: "HIGH", label: "High Severity" },
                    { value: "CRITICAL", label: "Critical Severity" },
                  ]}
                />
              </div>
              <Textarea
                value={excDescription}
                onChange={(e) => setExcDescription(e.target.value)}
                placeholder="Describe issue, carrier notice, or discrepancy..."
                required
              />
              <label className="flex items-center gap-2 text-xs text-slate-600">
                <input
                  type="checkbox"
                  checked={excUpdateStatus}
                  onChange={(e) => setExcUpdateStatus(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-300"
                />
                Sync shipment status when applicable
              </label>
              <Button
                type="submit"
                variant="outline"
                size="sm"
                disabled={busy || excDescription.trim().length < 5}
              >
                Submit Exception Report
              </Button>
            </form>
          </CardContent>
        </Card>

        {/* Tracking Timeline */}
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Tracking Timeline</CardTitle>
            <CardDescription>Auditable chronological tracking events</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            {shipment.tracking_events.length === 0 ? (
              <p className="text-slate-500">No tracking events recorded yet.</p>
            ) : (
              shipment.tracking_events.map((ev) => (
                <div
                  key={ev.id}
                  className="flex items-start justify-between gap-3 border-b border-slate-100 pb-2.5 last:border-0"
                >
                  <div className="space-y-0.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge variant="outline">{ev.source}</Badge>
                      <span className="font-semibold text-slate-900">{ev.event_type}</span>
                      {ev.location_text ? (
                        <span className="text-slate-500">· {ev.location_text}</span>
                      ) : null}
                    </div>
                    <p className="text-slate-700">{ev.description}</p>
                  </div>
                  <span className="text-slate-400 shrink-0">
                    {new Date(ev.event_timestamp).toLocaleString()}
                  </span>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>

      {/* Supplier-Only Inventory Fulfilment Movements Ledger */}
      {canSupplierManage ? (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base flex items-center gap-2">
              <Package className="h-4 w-4 text-primary" /> Supplier Stock Reconciliation Ledger
            </CardTitle>
            <CardDescription>
              Private inventory reservation, dispatch deduction, cancellation release, and verified return restock audit trail.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {movements.length === 0 ? (
              <p className="text-xs text-slate-500">
                No inventory movements recorded for this shipment (e.g. non-catalog PO line or no linked stock).
              </p>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Movement</TableHead>
                    <TableHead>Qty</TableHead>
                    <TableHead>Available (Before &rarr; After)</TableHead>
                    <TableHead>Reserved (Before &rarr; After)</TableHead>
                    <TableHead>Notes</TableHead>
                    <TableHead>Timestamp</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {movements.map((m) => (
                    <TableRow key={m.id}>
                      <TableCell>
                        <Badge variant="outline">{m.movement_type}</Badge>
                      </TableCell>
                      <TableCell className="text-xs font-semibold">{m.quantity}</TableCell>
                      <TableCell className="text-xs font-mono">
                        {m.before_available} &rarr; {m.after_available}
                      </TableCell>
                      <TableCell className="text-xs font-mono">
                        {m.before_reserved} &rarr; {m.after_reserved}
                      </TableCell>
                      <TableCell className="text-xs text-slate-600">{m.notes || "—"}</TableCell>
                      <TableCell className="text-xs text-slate-500">
                        {new Date(m.created_at).toLocaleString()}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
