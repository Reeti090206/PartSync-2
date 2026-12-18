"use client";

import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { ArrowLeft, CheckCircle2, FileCheck2, Send, ShoppingCart, XCircle } from "lucide-react";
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
import { Select } from "@/components/ui/select";
import { AlertBanner, ErrorState, LoadingState, Spinner } from "@/components/ui/states";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";
import type {
  PartCondition,
  QuotationResponse,
  QuoteComparisonResponse,
  RFQResponse,
} from "@/types/api";

export default function RFQDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const { user } = useAuth();
  const rfqId = params.id;

  const [rfq, setRfq] = React.useState<RFQResponse | null>(null);
  const [comparison, setComparison] = React.useState<QuoteComparisonResponse | null>(null);
  const [myQuotations, setMyQuotations] = React.useState<QuotationResponse[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [actionMsg, setActionMsg] = React.useState<string | null>(null);
  const [actionError, setActionError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  // Supplier Quotation Form state
  const [unitPrice, setUnitPrice] = React.useState("");
  const [currency, setCurrency] = React.useState("INR");
  const [offeredQty, setOfferedQty] = React.useState("");
  const [leadDays, setLeadDays] = React.useState("2");
  const [condition, setCondition] = React.useState<PartCondition>("NEW");
  const [warranty, setWarranty] = React.useState("");
  const [quoteNotes, setQuoteNotes] = React.useState("");
  const [validDays, setValidDays] = React.useState("7");

  const isBuyer = rfq?.buyer_organization_id === user?.organization_id;

  const loadAll = React.useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const rfqData = await api.rfqs.get(rfqId);
      setRfq(rfqData);
      setOfferedQty((prev) => prev || String(rfqData.required_quantity));

      if (rfqData.buyer_organization_id === user?.organization_id) {
        const cmp = await api.rfqs.compare(rfqId);
        setComparison(cmp);
        setMyQuotations([]);
      } else {
        const qs = await api.rfqs.listQuotations(rfqId);
        setMyQuotations(qs);
        setComparison(null);
        if (qs[0]) {
          setUnitPrice(String(qs[0].unit_price));
          setCurrency(qs[0].currency);
          setOfferedQty(String(qs[0].offered_quantity));
          setLeadDays(String(qs[0].lead_time_days));
          setCondition(qs[0].condition);
          setWarranty(qs[0].warranty_terms ?? "");
          setQuoteNotes(qs[0].notes ?? "");
        }
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load RFQ workspace.");
    } finally {
      setLoading(false);
    }
  }, [rfqId, user?.organization_id]);

  React.useEffect(() => {
    if (user) {
      void loadAll();
    }
  }, [user, loadAll]);

  async function runBuyerAction(fn: () => Promise<unknown>, successMessage: string) {
    setBusy(true);
    setActionError(null);
    setActionMsg(null);
    try {
      await fn();
      setActionMsg(successMessage);
      await loadAll();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSelectQuotation(quotationId: string) {
    setBusy(true);
    setActionError(null);
    setActionMsg(null);
    try {
      await api.rfqs.selectQuotation(rfqId, {
        quotation_id: quotationId,
        engineering_validation_confirmed: true,
      });
      setActionMsg("Winning quotation selected and RFQ closed.");
      await loadAll();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Selection failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCreatePO(quotationId: string) {
    setBusy(true);
    setActionError(null);
    try {
      const po = await api.purchaseOrders.create({
        quotation_id: quotationId,
        submit_immediately: true,
      });
      router.push(`/orders/${po.id}`);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Unable to issue Purchase Order.");
      setBusy(false);
    }
  }

  async function handleSubmitQuote(e: React.FormEvent) {
    e.preventDefault();
    const price = Number.parseFloat(unitPrice);
    const qty = Number.parseInt(offeredQty, 10);
    const lead = Number.parseInt(leadDays, 10);
    const days = Number.parseInt(validDays, 10) || 7;
    if (!Number.isFinite(price) || price <= 0) {
      setActionError("Unit price must be greater than zero.");
      return;
    }
    if (!Number.isFinite(qty) || qty <= 0) {
      setActionError("Offered quantity must be greater than zero.");
      return;
    }

    const validUntil = new Date(Date.now() + days * 24 * 60 * 60 * 1000).toISOString();
    setBusy(true);
    setActionError(null);
    setActionMsg(null);
    try {
      const existing = myQuotations[0];
      if (existing) {
        await api.quotations.revise(existing.id, {
          unit_price: price,
          currency: currency.trim().toUpperCase(),
          offered_quantity: qty,
          lead_time_days: Math.max(0, lead || 0),
          condition,
          warranty_terms: warranty.trim() || undefined,
          notes: quoteNotes.trim() || undefined,
          valid_until: validUntil,
        });
        setActionMsg("Quotation revised; previous version preserved in history.");
      } else {
        await api.rfqs.submitQuotation(rfqId, {
          unit_price: price,
          currency: currency.trim().toUpperCase(),
          offered_quantity: qty,
          lead_time_days: Math.max(0, lead || 0),
          condition,
          warranty_terms: warranty.trim() || undefined,
          notes: quoteNotes.trim() || undefined,
          valid_until: validUntil,
        });
        setActionMsg("Quotation submitted successfully.");
      }
      await loadAll();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Failed to submit quotation.");
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <LoadingState title="Loading RFQ details..." />;
  if (error || !rfq) return <ErrorState message={error ?? "RFQ not found."} onRetry={() => void loadAll()} />;

  const existingQuote = myQuotations[0];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Link href="/rfqs">
            <Button variant="outline" size="sm">
              <ArrowLeft className="h-4 w-4 mr-1" /> RFQs
            </Button>
          </Link>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl font-semibold text-slate-900">{rfq.rfq_number}</h1>
              <Badge variant="info">{rfq.status}</Badge>
              <Badge variant="outline">{rfq.urgency}</Badge>
            </div>
            <p className="text-sm text-slate-500 mt-0.5">
              {rfq.requested_part_name}
              {rfq.requested_part_number ? ` (PN: ${rfq.requested_part_number})` : ""} · Qty: {rfq.required_quantity} {rfq.unit}
            </p>
          </div>
        </div>

        {isBuyer ? (
          <div className="flex flex-wrap items-center gap-2">
            {rfq.status === "DRAFT" ? (
              <Button
                disabled={busy}
                onClick={() => void runBuyerAction(() => api.rfqs.send(rfq.id), "RFQ sent to targeted suppliers.")}
              >
                <Send className="h-4 w-4 mr-1.5" /> Send RFQ
              </Button>
            ) : null}
            {rfq.status === "SENT" || rfq.status === "RESPONSES_RECEIVED" ? (
              <>
                <Button
                  variant="outline"
                  disabled={busy}
                  onClick={() => void runBuyerAction(() => api.rfqs.close(rfq.id), "RFQ closed.")}
                >
                  Close RFQ
                </Button>
                <Button
                  variant="outline"
                  disabled={busy}
                  onClick={() => void runBuyerAction(() => api.rfqs.cancel(rfq.id), "RFQ cancelled.")}
                >
                  Cancel RFQ
                </Button>
              </>
            ) : null}
          </div>
        ) : existingQuote === undefined && (rfq.status === "SENT" || rfq.status === "RESPONSES_RECEIVED") ? (
          <Button
            variant="outline"
            disabled={busy}
            onClick={() => void runBuyerAction(() => api.rfqs.decline(rfq.id, "Declined by supplier"), "RFQ declined.")}
          >
            <XCircle className="h-4 w-4 mr-1.5" /> Decline RFQ
          </Button>
        ) : null}
      </div>

      {actionError ? <AlertBanner variant="error">{actionError}</AlertBanner> : null}
      {actionMsg ? <AlertBanner variant="success">{actionMsg}</AlertBanner> : null}

      {/* Summary & Targets */}
      <div className="grid gap-6 md:grid-cols-3">
        <Card className="md:col-span-2">
          <CardHeader>
            <CardTitle className="text-base">Request Details</CardTitle>
            <CardDescription>Buyer: {rfq.buyer_organization_name}</CardDescription>
          </CardHeader>
          <CardContent className="grid sm:grid-cols-3 gap-4 text-xs">
            <div>
              <span className="text-slate-500 block">Required Quantity</span>
              <span className="font-semibold text-slate-900">
                {rfq.required_quantity} {rfq.unit}
              </span>
            </div>
            <div>
              <span className="text-slate-500 block">Delivery Location</span>
              <span className="font-semibold text-slate-900">
                {[rfq.delivery_city, rfq.delivery_state, rfq.delivery_country].filter(Boolean).join(", ") || "—"}
              </span>
            </div>
            <div>
              <span className="text-slate-500 block">Manufacturer</span>
              <span className="font-semibold text-slate-900">{rfq.requested_manufacturer || "Any verified"}</span>
            </div>
            {rfq.technical_notes ? (
              <div className="sm:col-span-3 pt-2 border-t border-slate-200">
                <span className="text-slate-500 block mb-0.5">Technical Notes</span>
                <p className="text-slate-800">{rfq.technical_notes}</p>
              </div>
            ) : null}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Supplier Status</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-xs">
            {rfq.targets.map((t) => (
              <div key={t.id} className="flex items-center justify-between rounded border border-slate-200 px-2.5 py-2">
                <div>
                  <p className="font-medium text-slate-900">{t.supplier_name}</p>
                  <p className="text-slate-500">{t.supplier_city ?? ""}</p>
                </div>
                <Badge variant={t.target_status === "QUOTED" ? "success" : t.target_status === "DECLINED" ? "destructive" : "outline"}>
                  {t.target_status}
                </Badge>
              </div>
            ))}
          </CardContent>
        </Card>
      </div>

      {/* Buyer Side-by-Side Comparison */}
      {isBuyer && comparison ? (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Supplier Quotation Comparison</CardTitle>
            <CardDescription>{comparison.recommendation_summary}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {comparison.currency_mismatch && comparison.currency_note ? (
              <AlertBanner variant="warning" title="Mixed Currencies">
                {comparison.currency_note}
              </AlertBanner>
            ) : null}

            {comparison.items.length === 0 ? (
              <p className="text-sm text-slate-500">No supplier quotations submitted yet.</p>
            ) : (
              <div className="grid gap-4 md:grid-cols-2">
                {comparison.items.map((item) => {
                  const q = item.quotation;
                  const isRecommended = comparison.recommended_quotation_id === q.id;
                  const isAccepted = q.status === "ACCEPTED";
                  return (
                    <div
                      key={q.id}
                      className={`rounded-md border p-4 space-y-3 ${
                        isAccepted
                          ? "border-emerald-300 bg-emerald-50/40"
                          : isRecommended
                          ? "border-blue-300 bg-blue-50/30"
                          : "border-slate-200 bg-white"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-semibold text-sm text-slate-900">{q.supplier_name}</span>
                            <Badge variant="outline">v{q.current_version}</Badge>
                            {isRecommended ? <Badge variant="info">Recommended</Badge> : null}
                            {isAccepted ? <Badge variant="success">ACCEPTED</Badge> : <Badge variant="secondary">{q.status}</Badge>}
                          </div>
                          <p className="text-xs text-slate-500 mt-0.5">{q.quotation_number}</p>
                        </div>
                        <Badge variant={item.is_incompatible ? "destructive" : item.is_compatible_exact ? "success" : "warning"}>
                          {q.compatibility_classification}
                        </Badge>
                      </div>

                      <div className="grid grid-cols-3 gap-2 rounded bg-slate-50 border border-slate-200 p-2.5 text-xs">
                        <div>
                          <span className="text-slate-500 block">Unit Price</span>
                          <span className="font-semibold">{q.currency} {q.unit_price}</span>
                        </div>
                        <div>
                          <span className="text-slate-500 block">Total ({q.offered_quantity})</span>
                          <span className="font-semibold">{q.currency} {q.total_price}</span>
                        </div>
                        <div>
                          <span className="text-slate-500 block">Lead Time</span>
                          <span className="font-semibold">{q.lead_time_days} day(s)</span>
                        </div>
                      </div>

                      {item.warnings.map((w) => (
                        <p key={w} className="text-xs text-red-700 font-medium">
                          ! {w}
                        </p>
                      ))}

                      <div className="flex flex-wrap justify-end gap-2 pt-1">
                        {rfq.selected_quotation_id === null && item.is_eligible_for_selection && q.status === "PENDING" ? (
                          <Button size="sm" disabled={busy} onClick={() => void handleSelectQuotation(q.id)}>
                            <CheckCircle2 className="h-3.5 w-3.5 mr-1" /> Select Quotation
                          </Button>
                        ) : null}
                        {(q.status === "ACCEPTED" || (q.status === "PENDING" && rfq.selected_quotation_id === null && item.is_eligible_for_selection)) ? (
                          <Button size="sm" variant="outline" disabled={busy} onClick={() => void handleCreatePO(q.id)}>
                            <ShoppingCart className="h-3.5 w-3.5 mr-1" /> Issue Purchase Order
                          </Button>
                        ) : null}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </CardContent>
        </Card>
      ) : null}

      {/* Supplier Quotation Submission / Revision Workspace */}
      {!isBuyer ? (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">
              {existingQuote
                ? `Manage Quotation ${existingQuote.quotation_number} (v${existingQuote.current_version})`
                : "Submit Supplier Quotation"}
            </CardTitle>
            <CardDescription>
              Revising a pending quotation appends an immutable version snapshot.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {existingQuote ? (
              <div className="rounded border border-slate-200 bg-slate-50 p-3 text-xs space-y-1">
                <div className="flex items-center justify-between">
                  <span className="font-semibold">Status: {existingQuote.status}</span>
                  {existingQuote.status === "PENDING" ? (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busy}
                      onClick={() =>
                        void runBuyerAction(
                          () => api.quotations.withdraw(existingQuote.id),
                          "Quotation withdrawn."
                        )
                      }
                    >
                      Withdraw Quote
                    </Button>
                  ) : null}
                </div>
                <p className="text-slate-600">
                  Version History:{" "}
                  {existingQuote.versions
                    .map((v) => `v${v.version_number}: ${v.currency} ${v.unit_price} x ${v.offered_quantity} (${v.lead_time_days}d)`)
                    .join(" | ")}
                </p>
              </div>
            ) : null}

            {(!existingQuote || existingQuote.status === "PENDING") &&
            (rfq.status === "SENT" || rfq.status === "RESPONSES_RECEIVED") ? (
              <form onSubmit={handleSubmitQuote} className="grid gap-3 md:grid-cols-3">
                <FormField id="q-price" label="Unit Price" required>
                  <Input
                    id="q-price"
                    type="number"
                    step="0.01"
                    min="0.01"
                    value={unitPrice}
                    onChange={(e) => setUnitPrice(e.target.value)}
                  />
                </FormField>
                <FormField id="q-cur" label="Currency" required>
                  <Input
                    id="q-cur"
                    maxLength={3}
                    value={currency}
                    onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                  />
                </FormField>
                <FormField id="q-qty" label="Offered Quantity" required>
                  <Input
                    id="q-qty"
                    type="number"
                    min={1}
                    value={offeredQty}
                    onChange={(e) => setOfferedQty(e.target.value)}
                  />
                </FormField>
                <FormField id="q-lead" label="Lead Time (days)" required>
                  <Input
                    id="q-lead"
                    type="number"
                    min={0}
                    value={leadDays}
                    onChange={(e) => setLeadDays(e.target.value)}
                  />
                </FormField>
                <FormField id="q-cond" label="Condition" required>
                  <Select
                    id="q-cond"
                    value={condition}
                    onChange={(e) => setCondition(e.target.value as PartCondition)}
                    options={[
                      { value: "NEW", label: "NEW" },
                      { value: "SURPLUS_UNUSED", label: "SURPLUS_UNUSED" },
                      { value: "REFURBISHED", label: "REFURBISHED" },
                      { value: "USED_TESTED", label: "USED_TESTED" },
                    ]}
                  />
                </FormField>
                <FormField id="q-valid" label="Valid For (days)" required>
                  <Input
                    id="q-valid"
                    type="number"
                    min={1}
                    value={validDays}
                    onChange={(e) => setValidDays(e.target.value)}
                  />
                </FormField>
                <div className="md:col-span-3">
                  <FormField id="q-warranty" label="Warranty Terms">
                    <Input
                      id="q-warranty"
                      value={warranty}
                      onChange={(e) => setWarranty(e.target.value)}
                      placeholder="e.g. 12 months OEM replacement warranty"
                    />
                  </FormField>
                </div>
                <div className="md:col-span-3">
                  <FormField id="q-notes" label="Notes">
                    <Textarea
                      id="q-notes"
                      rows={2}
                      value={quoteNotes}
                      onChange={(e) => setQuoteNotes(e.target.value)}
                    />
                  </FormField>
                </div>
                <div className="md:col-span-3 flex justify-end">
                  <Button type="submit" disabled={busy}>
                    {busy ? <Spinner className="h-4 w-4 mr-2" /> : <FileCheck2 className="h-4 w-4 mr-1.5" />}
                    {existingQuote ? "Submit Revision" : "Submit Quotation"}
                  </Button>
                </div>
              </form>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      {/* Immutable Audit Events */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base">RFQ Audit Timeline</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-xs">
          {rfq.events.map((ev) => (
            <div key={ev.id} className="flex items-start justify-between gap-4 border-b border-slate-100 pb-2 last:border-0">
              <div>
                <span className="font-semibold text-slate-900">{ev.event_type}</span>
                <p className="text-slate-600">{ev.summary}</p>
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
