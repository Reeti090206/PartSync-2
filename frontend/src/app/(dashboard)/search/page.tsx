"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  MapPin,
  Search,
  Send,
  ShieldCheck,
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
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";
import type {
  CompatibilityClassification,
  RequestUrgency,
  StockDiscoveryOffer,
  StockDiscoveryResponse,
} from "@/types/api";

function compatVariant(
  compat: CompatibilityClassification
): "success" | "warning" | "info" | "destructive" {
  if (compat === "EXACT") return "success";
  if (compat === "POTENTIAL_ALTERNATIVE") return "warning";
  if (compat === "INCOMPATIBLE") return "destructive";
  return "info";
}

export default function PartsSearchWorkspacePage() {
  const router = useRouter();
  const { user } = useAuth();

  const [query, setQuery] = React.useState("6205-2RS");
  const [manufacturer, setManufacturer] = React.useState("");
  const [minQuantity, setMinQuantity] = React.useState("1");
  const [radiusKm, setRadiusKm] = React.useState("");
  const [sortBy, setSortBy] = React.useState<
    "recommended" | "distance" | "price" | "quantity" | "relevance"
  >("recommended");
  const [exactOnly, setExactOnly] = React.useState(false);
  const [deduplicate, setDeduplicate] = React.useState(false);

  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [result, setResult] = React.useState<StockDiscoveryResponse | null>(null);
  const [expandedOfferId, setExpandedOfferId] = React.useState<string | null>(null);

  // Quick RFQ Dialog state
  const [rfqOffer, setRfqOffer] = React.useState<StockDiscoveryOffer | null>(null);
  const [rfqQty, setRfqQty] = React.useState("1");
  const [rfqUrgency, setRfqUrgency] = React.useState<RequestUrgency>("HIGH");
  const [rfqNotes, setRfqNotes] = React.useState("");
  const [rfqSubmitting, setRfqSubmitting] = React.useState(false);
  const [rfqError, setRfqError] = React.useState<string | null>(null);

  const runSearch = React.useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qtyNum = Math.max(1, Number.parseInt(minQuantity || "1", 10) || 1);
      const radNum = radiusKm.trim() ? Number.parseFloat(radiusKm) : undefined;
      const res = await api.suppliers.stockDiscovery({
        query: query.trim() || undefined,
        manufacturer: manufacturer.trim() || undefined,
        min_quantity: qtyNum,
        radius_km: radNum && Number.isFinite(radNum) && radNum > 0 ? radNum : undefined,
        use_my_location: true,
        exact_only: exactOnly,
        exclude_incompatible: false,
        deduplicate_by_supplier: deduplicate,
        sort_by: sortBy,
        page: 1,
        page_size: 40,
      });
      setResult(res);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Failed to query verified supplier stock discovery."
      );
    } finally {
      setLoading(false);
    }
  }, [deduplicate, exactOnly, manufacturer, minQuantity, query, radiusKm, sortBy]);

  React.useEffect(() => {
    if (user) {
      void runSearch();
    }
  }, [user, runSearch]);

  function openRfqDialog(offer: StockDiscoveryOffer) {
    setRfqOffer(offer);
    setRfqQty(String(Math.min(offer.free_quantity, Math.max(1, Number.parseInt(minQuantity || "1", 10) || 1))));
    setRfqUrgency("HIGH");
    setRfqNotes(
      offer.requires_engineering_validation
        ? `Confirm engineering specs for ${offer.part.canonical_part_number} (${offer.compatibility_classification}).`
        : ""
    );
    setRfqError(null);
  }

  async function handleCreateRfq(e: React.FormEvent) {
    e.preventDefault();
    if (!rfqOffer) return;
    const qty = Number.parseInt(rfqQty, 10);
    if (!Number.isFinite(qty) || qty <= 0) {
      setRfqError("Required quantity must be a positive integer.");
      return;
    }

    setRfqSubmitting(true);
    setRfqError(null);
    try {
      const created = await api.rfqs.create({
        part_id: rfqOffer.part.id,
        requested_part_number: rfqOffer.part.canonical_part_number,
        requested_part_name: rfqOffer.part.name,
        requested_manufacturer: rfqOffer.part.manufacturer ?? undefined,
        required_quantity: qty,
        unit: rfqOffer.unit,
        urgency: rfqUrgency,
        technical_notes: rfqNotes.trim() || undefined,
        targets: [
          {
            supplier_organization_id: rfqOffer.supplier.id,
            source_inventory_id: rfqOffer.inventory_id,
          },
        ],
        send_immediately: true,
      });
      setRfqOffer(null);
      router.push(`/rfqs/${created.id}`);
    } catch (err) {
      setRfqError(
        err instanceof ApiError ? err.message : "Failed to create RFQ."
      );
    } finally {
      setRfqSubmitting(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">
            Parts & Verified Supplier Stock Search
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            Discover exact canonical parts and potential engineering-validated alternatives across verified nearby organizations.
          </p>
        </div>
        <Link href="/rfqs">
          <Button variant="outline">View RFQs & Quotes</Button>
        </Link>
      </div>

      <Card>
        <CardContent className="pt-6">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void runSearch();
            }}
            className="grid gap-3 md:grid-cols-6"
          >
            <div className="md:col-span-2">
              <FormField id="search-query" label="Part Number or Keyword">
                <Input
                  id="search-query"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="e.g. 6205-2RS, SKF ball bearing"
                />
              </FormField>
            </div>
            <div>
              <FormField id="search-mfg" label="Manufacturer">
                <Input
                  id="search-mfg"
                  value={manufacturer}
                  onChange={(e) => setManufacturer(e.target.value)}
                  placeholder="SKF, FAG, NSK..."
                />
              </FormField>
            </div>
            <div>
              <FormField id="search-qty" label="Min Free Qty">
                <Input
                  id="search-qty"
                  type="number"
                  min={1}
                  value={minQuantity}
                  onChange={(e) => setMinQuantity(e.target.value)}
                />
              </FormField>
            </div>
            <div>
              <FormField id="search-radius" label="Radius (km)">
                <Select
                  id="search-radius"
                  value={radiusKm}
                  onChange={(e) => setRadiusKm(e.target.value)}
                  options={[
                    { value: "", label: "All distances" },
                    { value: "25", label: "Within 25 km" },
                    { value: "50", label: "Within 50 km" },
                    { value: "100", label: "Within 100 km" },
                    { value: "250", label: "Within 250 km" },
                    { value: "600", label: "Within 600 km" },
                  ]}
                />
              </FormField>
            </div>
            <div>
              <FormField id="search-sort" label="Sort / Rank By">
                <Select
                  id="search-sort"
                  value={sortBy}
                  onChange={(e) =>
                    setSortBy(
                      e.target.value as
                        | "recommended"
                        | "distance"
                        | "price"
                        | "quantity"
                        | "relevance"
                    )
                  }
                  options={[
                    { value: "recommended", label: "Explainable Rank" },
                    { value: "distance", label: "Nearest Distance" },
                    { value: "quantity", label: "Highest Free Stock" },
                    { value: "price", label: "Lowest Unit Price" },
                    { value: "relevance", label: "Part Relevance" },
                  ]}
                />
              </FormField>
            </div>

            <div className="md:col-span-6 flex flex-wrap items-center justify-between gap-3 pt-1">
              <div className="flex flex-wrap items-center gap-4 text-xs text-slate-700">
                <label className="inline-flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={exactOnly}
                    onChange={(e) => setExactOnly(e.target.checked)}
                    className="h-4 w-4 rounded border-slate-300"
                  />
                  Exact canonical & alias matches only
                </label>
                <label className="inline-flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={deduplicate}
                    onChange={(e) => setDeduplicate(e.target.checked)}
                    className="h-4 w-4 rounded border-slate-300"
                  />
                  One best listing per supplier
                </label>
              </div>
              <Button type="submit" disabled={loading}>
                {loading ? <Spinner className="h-4 w-4 mr-2" /> : <Search className="h-4 w-4 mr-2" />}
                Search Verified Stock
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      {error ? (
        <ErrorState message={error} onRetry={() => void runSearch()} />
      ) : loading && !result ? (
        <LoadingState title="Searching verified supplier inventory..." />
      ) : result && result.items.length === 0 ? (
        <EmptyState
          title="No verified supplier stock matched"
          description="Try broadening your radius, lowering min free quantity, or unchecking exact-only."
        />
      ) : result ? (
        <div className="space-y-4">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>
              Showing {result.items.length} of {result.total} verified supplier stock listing(s)
            </span>
            {result.exact_match_found ? (
              <span className="inline-flex items-center gap-1 text-emerald-700 font-medium">
                <CheckCircle2 className="h-3.5 w-3.5" /> Exact canonical match present
              </span>
            ) : null}
          </div>

          {result.items.map((offer) => {
            const isExpanded = expandedOfferId === offer.inventory_id;
            const rank = offer.ranking_explanation;
            return (
              <Card key={offer.inventory_id}>
                <CardHeader className="pb-3">
                  <div className="flex flex-col lg:flex-row lg:items-start lg:justify-between gap-3">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <CardTitle className="text-base font-semibold">
                          {offer.part.canonical_part_number} — {offer.part.name}
                        </CardTitle>
                        <Badge variant={compatVariant(offer.compatibility_classification)}>
                          {offer.compatibility_classification}
                        </Badge>
                        <Badge variant="outline">{offer.match_tier}</Badge>
                        {offer.is_fuzzy_match ? (
                          <Badge variant="warning">Fuzzy Match</Badge>
                        ) : null}
                        {offer.supplier.is_synthetic || offer.part.is_synthetic ? (
                          <Badge variant="outline">Synthetic Demo</Badge>
                        ) : null}
                      </div>
                      <CardDescription>
                        <Link
                          href={`/suppliers/${offer.supplier.id}`}
                          className="font-medium text-blue-700 hover:underline"
                        >
                          {offer.supplier.name}
                        </Link>
                        {" · "}
                        {offer.location_label}
                        {offer.part.manufacturer ? ` · Mfg: ${offer.part.manufacturer}` : ""}
                      </CardDescription>
                    </div>

                    <div className="flex flex-wrap items-center gap-2 shrink-0">
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() =>
                          setExpandedOfferId(isExpanded ? null : offer.inventory_id)
                        }
                      >
                        {isExpanded ? (
                          <ChevronUp className="h-3.5 w-3.5 mr-1" />
                        ) : (
                          <ChevronDown className="h-3.5 w-3.5 mr-1" />
                        )}
                        Rank Breakdown ({rank ? rank.final_score.toFixed(2) : "—"})
                      </Button>
                      <Button
                        size="sm"
                        disabled={offer.compatibility_classification === "INCOMPATIBLE"}
                        onClick={() => openRfqDialog(offer)}
                      >
                        <Send className="h-3.5 w-3.5 mr-1.5" />
                        Request Quote
                      </Button>
                    </div>
                  </div>
                </CardHeader>

                <CardContent className="space-y-3">
                  <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 rounded-md border border-slate-200 bg-slate-50 p-3 text-xs">
                    <div>
                      <span className="text-slate-500 block">Free Available Stock</span>
                      <span className="font-semibold text-slate-900">
                        {offer.free_quantity} {offer.unit}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-500 block">Unit Price</span>
                      <span className="font-semibold text-slate-900">
                        {offer.unit_price != null
                          ? `${offer.currency ?? ""} ${offer.unit_price}`
                          : "On Request"}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-500 block">Condition</span>
                      <span className="font-semibold text-slate-900">{offer.condition}</span>
                    </div>
                    <div>
                      <span className="text-slate-500 block">Distance</span>
                      <span className="font-semibold text-slate-900 inline-flex items-center gap-1">
                        <MapPin className="h-3 w-3 text-slate-400" />
                        {offer.distance_km != null ? `${offer.distance_km} km` : "City-level"}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-500 block">Freshness</span>
                      <span className="font-semibold text-slate-900">
                        {offer.freshness_status}
                      </span>
                    </div>
                  </div>

                  {offer.requires_engineering_validation ||
                  offer.compatibility_classification !== "EXACT" ? (
                    <AlertBanner
                      variant={
                        offer.compatibility_classification === "INCOMPATIBLE"
                          ? "error"
                          : "warning"
                      }
                      title="Compatibility Advisory"
                    >
                      {offer.compatibility_note}
                    </AlertBanner>
                  ) : null}

                  {isExpanded && rank ? (
                    <div className="rounded-md border border-slate-200 bg-white p-3 space-y-2 text-xs">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-semibold text-slate-900 inline-flex items-center gap-1.5">
                          <ShieldCheck className="h-4 w-4 text-blue-700" />
                          Explainable Supplier Ranking (Score: {rank.final_score.toFixed(3)})
                        </span>
                        <span className="text-[11px] text-slate-500">{rank.score_note}</span>
                      </div>
                      <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-2">
                        {rank.signals.map((s) => (
                          <div
                            key={s.signal}
                            className="rounded border border-slate-200 bg-slate-50 px-2.5 py-2"
                          >
                            <div className="flex items-center justify-between font-medium text-slate-800">
                              <span>{s.signal.replaceAll("_", " ")}</span>
                              <span>+{s.contribution.toFixed(3)}</span>
                            </div>
                            <p className="text-[11px] text-slate-500 mt-0.5">{s.detail}</p>
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : null}
                </CardContent>
              </Card>
            );
          })}
        </div>
      ) : null}

      <Dialog open={Boolean(rfqOffer)} onOpenChange={(open) => !open && setRfqOffer(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Request Quotation from {rfqOffer?.supplier.name}</DialogTitle>
            <DialogDescription>
              Part: {rfqOffer?.part.canonical_part_number} — {rfqOffer?.part.name}. Sending an RFQ does not deduct or lock supplier inventory.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleCreateRfq} className="space-y-4">
            {rfqError ? <AlertBanner variant="error">{rfqError}</AlertBanner> : null}
            {rfqOffer?.requires_engineering_validation ? (
              <div className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-800">
                <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
                <span>{rfqOffer.compatibility_note}</span>
              </div>
            ) : null}
            <div className="grid grid-cols-2 gap-3">
              <FormField id="rfq-qty" label="Required Quantity" required>
                <Input
                  id="rfq-qty"
                  type="number"
                  min={1}
                  value={rfqQty}
                  onChange={(e) => setRfqQty(e.target.value)}
                />
              </FormField>
              <FormField id="rfq-urgency" label="Urgency" required>
                <Select
                  id="rfq-urgency"
                  value={rfqUrgency}
                  onChange={(e) => setRfqUrgency(e.target.value as RequestUrgency)}
                  options={[
                    { value: "LOW", label: "LOW" },
                    { value: "MEDIUM", label: "MEDIUM" },
                    { value: "HIGH", label: "HIGH" },
                    { value: "CRITICAL", label: "CRITICAL" },
                  ]}
                />
              </FormField>
            </div>
            <FormField id="rfq-notes" label="Technical Notes">
              <Textarea
                id="rfq-notes"
                rows={3}
                value={rfqNotes}
                onChange={(e) => setRfqNotes(e.target.value)}
                placeholder="Specify seal type, tolerances, required certification, or delivery timeline."
              />
            </FormField>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setRfqOffer(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={rfqSubmitting}>
                {rfqSubmitting ? <Spinner className="h-4 w-4 mr-2" /> : null}
                Send RFQ
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
