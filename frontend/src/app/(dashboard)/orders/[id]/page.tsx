"use client";

import * as React from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, CheckCircle2, Truck } from "lucide-react";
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
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { AlertBanner, ErrorState, LoadingState, Spinner } from "@/components/ui/states";
import { api, ApiError } from "@/lib/api";
import type {
  ProcurementEventResponse,
  PurchaseOrderResponse,
  PurchaseOrderStatus,
} from "@/types/api";

export default function PurchaseOrderDetailPage() {
  const params = useParams<{ id: string }>();
  const { user } = useAuth();
  const poId = params.id;

  const [po, setPo] = React.useState<PurchaseOrderResponse | null>(null);
  const [timeline, setTimeline] = React.useState<ProcurementEventResponse[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [msg, setMsg] = React.useState<string | null>(null);
  const [actionError, setActionError] = React.useState<string | null>(null);

  const [carrier, setCarrier] = React.useState("");
  const [trackingRef, setTrackingRef] = React.useState("");
  const [note, setNote] = React.useState("");

  const loadOrder = React.useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [poData, tlData] = await Promise.all([
        api.purchaseOrders.get(poId),
        api.purchaseOrders.timeline(poId),
      ]);
      setPo(poData);
      setTimeline(tlData);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load purchase order.");
    } finally {
      setLoading(false);
    }
  }, [poId]);

  React.useEffect(() => {
    if (user) void loadOrder();
  }, [user, loadOrder]);

  async function doTransition(target: PurchaseOrderStatus) {
    setBusy(true);
    setActionError(null);
    setMsg(null);
    try {
      await api.purchaseOrders.transition(poId, {
        target_status: target,
        reason: note.trim() || undefined,
        carrier_name: target === "SHIPPED" ? carrier.trim() || undefined : undefined,
        shipping_reference: target === "SHIPPED" ? trackingRef.trim() || undefined : undefined,
      });
      setMsg(`Order transitioned to ${target}.`);
      setNote("");
      await loadOrder();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Transition rejected.");
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <LoadingState title="Loading purchase order..." />;
  if (error || !po) return <ErrorState message={error ?? "Purchase order not found."} onRetry={() => void loadOrder()} />;

  const isBuyer = po.buyer_organization_id === user?.organization_id;
  const isSupplier = po.supplier_organization_id === user?.organization_id;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Link href="/orders">
            <Button variant="outline" size="sm">
              <ArrowLeft className="h-4 w-4 mr-1" /> Orders
            </Button>
          </Link>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl font-semibold text-slate-900">{po.order_number}</h1>
              <Badge variant="info">{po.status}</Badge>
            </div>
            <p className="text-sm text-slate-500 mt-0.5">
              {po.part_name_snapshot} · Buyer: {po.buyer_organization_name} · Supplier: {po.supplier_organization_name}
            </p>
          </div>
        </div>
        {po.rfq_id ? (
          <Link href={`/rfqs/${po.rfq_id}`}>
            <Button variant="outline" size="sm">View Source RFQ</Button>
          </Link>
        ) : null}
      </div>

      {actionError ? <AlertBanner variant="error">{actionError}</AlertBanner> : null}
      {msg ? <AlertBanner variant="success">{msg}</AlertBanner> : null}

      <div className="grid gap-6 md:grid-cols-3">
        <Card className="md:col-span-2">
          <CardHeader>
            <CardTitle className="text-base">Commercial & Delivery Summary</CardTitle>
            <CardDescription>B2B Procurement Order (direct invoice settlement outside platform)</CardDescription>
          </CardHeader>
          <CardContent className="grid sm:grid-cols-4 gap-4 text-xs">
            <div>
              <span className="text-slate-500 block">Quantity</span>
              <span className="font-semibold text-slate-900">{po.quantity} {po.unit}</span>
            </div>
            <div>
              <span className="text-slate-500 block">Unit Price</span>
              <span className="font-semibold text-slate-900">{po.currency} {po.unit_price}</span>
            </div>
            <div>
              <span className="text-slate-500 block">Total Amount</span>
              <span className="font-semibold text-slate-900">{po.currency} {po.total_amount}</span>
            </div>
            <div>
              <span className="text-slate-500 block">Condition</span>
              <span className="font-semibold text-slate-900">{po.condition}</span>
            </div>
            <div className="sm:col-span-2 pt-2 border-t border-slate-200">
              <span className="text-slate-500 block">Delivery Destination</span>
              <span className="text-slate-800">
                {[po.delivery_address, po.delivery_city, po.delivery_state, po.delivery_country].filter(Boolean).join(", ") || "—"}
              </span>
            </div>
            <div className="sm:col-span-2 pt-2 border-t border-slate-200">
              <span className="text-slate-500 block">Carrier & Tracking</span>
              <span className="text-slate-800">
                {po.carrier_name || po.shipping_reference
                  ? `${po.carrier_name ?? "Carrier"} · Ref: ${po.shipping_reference ?? "—"}`
                  : "Not dispatched yet"}
              </span>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Workflow Actions</CardTitle>
            <CardDescription>{isBuyer ? "Buyer Controls" : isSupplier ? "Supplier Fulfillment" : "Viewer"}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <FormField id="po-action-note" label="Note / Reason (optional)">
              <Input
                id="po-action-note"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Optional note..."
              />
            </FormField>

            {isSupplier && po.status === "PROCESSING" ? (
              <div className="space-y-2 border-t border-slate-200 pt-2">
                <FormField id="po-carrier" label="Carrier">
                  <Input id="po-carrier" value={carrier} onChange={(e) => setCarrier(e.target.value)} placeholder="BlueDart / DTDC" />
                </FormField>
                <FormField id="po-tracking" label="Tracking Reference">
                  <Input id="po-tracking" value={trackingRef} onChange={(e) => setTrackingRef(e.target.value)} placeholder="AWB-123456" />
                </FormField>
              </div>
            ) : null}

            <div className="flex flex-col gap-2 pt-1">
              {isBuyer && po.status === "DRAFT" ? (
                <Button disabled={busy} onClick={() => void doTransition("SUBMITTED")}>
                  {busy ? <Spinner className="h-3.5 w-3.5 mr-1.5" /> : null} Submit Order
                </Button>
              ) : null}
              {isSupplier && po.status === "SUBMITTED" ? (
                <>
                  <Button disabled={busy} onClick={() => void doTransition("ACKNOWLEDGED")}>Acknowledge Order</Button>
                  <Button variant="outline" disabled={busy} onClick={() => void doTransition("REJECTED")}>Reject Order</Button>
                </>
              ) : null}
              {isSupplier && po.status === "ACKNOWLEDGED" ? (
                <Button disabled={busy} onClick={() => void doTransition("PROCESSING")}>Start Processing</Button>
              ) : null}
              {isSupplier && po.status === "PROCESSING" ? (
                <Button disabled={busy} onClick={() => void doTransition("SHIPPED")}>
                  <Truck className="h-3.5 w-3.5 mr-1.5" /> Mark Shipped
                </Button>
              ) : null}
              {(isBuyer || isSupplier) && po.status === "SHIPPED" ? (
                <Button disabled={busy} onClick={() => void doTransition("DELIVERED")}>Confirm Delivered</Button>
              ) : null}
              {isBuyer && po.status === "DELIVERED" ? (
                <Button disabled={busy} onClick={() => void doTransition("COMPLETED")}>
                  <CheckCircle2 className="h-3.5 w-3.5 mr-1.5" /> Complete Order
                </Button>
              ) : null}
              {isBuyer && (po.status === "DRAFT" || po.status === "SUBMITTED" || po.status === "ACKNOWLEDGED") ? (
                <Button variant="outline" disabled={busy} onClick={() => void doTransition("CANCELLED")}>
                  Cancel Order
                </Button>
              ) : null}
            </div>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Combined Procurement Audit Timeline</CardTitle>
          <CardDescription>End-to-end immutable events from RFQ outreach through Purchase Order completion</CardDescription>
        </CardHeader>
        <CardContent className="space-y-2 text-xs">
          {timeline.map((ev) => (
            <div key={ev.id} className="flex items-start justify-between gap-4 border-b border-slate-100 pb-2 last:border-0">
              <div>
                <div className="flex items-center gap-2">
                  <Badge variant="outline">{ev.entity_type}</Badge>
                  <span className="font-semibold text-slate-900">{ev.event_type}</span>
                </div>
                <p className="text-slate-600 mt-0.5">{ev.summary}</p>
              </div>
              <span className="text-slate-400 shrink-0">
                {new Date(ev.created_at).toLocaleString()}
              </span>
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  );
}
