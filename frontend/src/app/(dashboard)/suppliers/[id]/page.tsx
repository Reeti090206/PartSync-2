"use client";

import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { ArrowLeft, MapPin, Send, ShieldCheck } from "lucide-react";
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
import { AlertBanner, ErrorState, LoadingState, Spinner } from "@/components/ui/states";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";
import { formatOrgType, getVerificationBadgeVariant } from "@/lib/auth";
import type { RequestUrgency, SupplierProfilePublic } from "@/types/api";

export default function SupplierDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const supplierId = params.id;

  const [supplier, setSupplier] = React.useState<SupplierProfilePublic | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  const [rfqOpen, setRfqOpen] = React.useState(false);
  const [partName, setPartName] = React.useState("");
  const [partNumber, setPartNumber] = React.useState("");
  const [qty, setQty] = React.useState("1");
  const [urgency, setUrgency] = React.useState<RequestUrgency>("MEDIUM");
  const [notes, setNotes] = React.useState("");
  const [submitting, setSubmitting] = React.useState(false);
  const [rfqError, setRfqError] = React.useState<string | null>(null);

  React.useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true);
      setError(null);
      try {
        const res = await api.suppliers.getProfile(supplierId);
        if (active) setSupplier(res);
      } catch (err) {
        if (active) {
          setError(err instanceof ApiError ? err.message : "Supplier profile unavailable.");
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, [supplierId]);

  async function handleSendRfq(e: React.FormEvent) {
    e.preventDefault();
    if (!supplier) return;
    if (!partName.trim()) {
      setRfqError("Part name is required.");
      return;
    }
    const qtyNum = Number.parseInt(qty, 10);
    if (!Number.isFinite(qtyNum) || qtyNum <= 0) {
      setRfqError("Quantity must be greater than 0.");
      return;
    }

    setSubmitting(true);
    setRfqError(null);
    try {
      const created = await api.rfqs.create({
        requested_part_name: partName.trim(),
        requested_part_number: partNumber.trim() || undefined,
        required_quantity: qtyNum,
        urgency,
        technical_notes: notes.trim() || undefined,
        targets: [{ supplier_organization_id: supplier.id }],
        send_immediately: true,
      });
      setRfqOpen(false);
      router.push(`/rfqs/${created.id}`);
    } catch (err) {
      setRfqError(err instanceof ApiError ? err.message : "Failed to submit RFQ.");
    } finally {
      setSubmitting(false);
    }
  }

  if (loading) return <LoadingState title="Loading supplier profile..." />;
  if (error || !supplier) return <ErrorState message={error ?? "Supplier not found."} />;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Link href="/suppliers">
            <Button variant="outline" size="sm">
              <ArrowLeft className="h-4 w-4 mr-1" /> Suppliers
            </Button>
          </Link>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl font-semibold text-slate-900">{supplier.name}</h1>
              <Badge variant={getVerificationBadgeVariant(supplier.verification_status)}>
                <ShieldCheck className="h-3 w-3 mr-1" />
                {supplier.verification_status}
              </Badge>
            </div>
            <p className="text-sm text-slate-500 mt-0.5">
              {formatOrgType(supplier.org_type)} · {supplier.city}, {supplier.state}, {supplier.country}
            </p>
          </div>
        </div>
        <Button onClick={() => setRfqOpen(true)}>
          <Send className="h-4 w-4 mr-1.5" /> Send RFQ to Supplier
        </Button>
      </div>

      <div className="grid gap-6 md:grid-cols-3">
        <Card className="md:col-span-2">
          <CardHeader>
            <CardTitle className="text-base">Public Capabilities & Profile</CardTitle>
            <CardDescription>Verified public summary excluding private warehouse address.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4 text-sm">
            <p className="text-slate-700">
              {supplier.public_description || "No public supplier description provided yet."}
            </p>
            <div className="grid sm:grid-cols-2 gap-4 pt-2 border-t border-slate-200">
              <div>
                <p className="text-xs font-medium text-slate-500 mb-1.5">Categories</p>
                <div className="flex flex-wrap gap-1.5">
                  {supplier.supplier_categories.length > 0 ? (
                    supplier.supplier_categories.map((c) => (
                      <Badge key={c} variant="secondary">
                        {c}
                      </Badge>
                    ))
                  ) : (
                    <span className="text-xs text-slate-400">None listed</span>
                  )}
                </div>
              </div>
              <div>
                <p className="text-xs font-medium text-slate-500 mb-1.5">Supported Brands / Manufacturers</p>
                <div className="flex flex-wrap gap-1.5">
                  {supplier.supported_manufacturers.length > 0 ? (
                    supplier.supported_manufacturers.map((m) => (
                      <Badge key={m} variant="outline">
                        {m}
                      </Badge>
                    ))
                  ) : (
                    <span className="text-xs text-slate-400">None listed</span>
                  )}
                </div>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Location & Verified Stock</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            <div className="flex items-start gap-2 text-slate-700">
              <MapPin className="h-4 w-4 text-slate-400 mt-0.5 shrink-0" />
              <div>
                <p className="font-medium">
                  {supplier.city}, {supplier.state}, {supplier.country}
                </p>
                {supplier.coordinates_hidden ? (
                  <p className="text-xs text-slate-500">
                    Exact coordinates masked by supplier privacy settings.
                  </p>
                ) : supplier.latitude != null && supplier.longitude != null ? (
                  <p className="text-xs text-slate-500">
                    {supplier.latitude.toFixed(4)}, {supplier.longitude.toFixed(4)}
                  </p>
                ) : null}
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2 rounded border border-slate-200 bg-slate-50 p-3 text-xs">
              <div>
                <span className="text-slate-500 block">Active Listings</span>
                <span className="font-semibold text-slate-900">
                  {supplier.statistics.active_verified_listings}
                </span>
              </div>
              <div>
                <span className="text-slate-500 block">Total Free Units</span>
                <span className="font-semibold text-slate-900">
                  {supplier.statistics.total_free_units}
                </span>
              </div>
            </div>
            {supplier.public_contact_email || supplier.public_contact_phone ? (
              <div className="pt-2 border-t border-slate-200 text-xs space-y-1">
                <p className="font-medium text-slate-600">Public Sales Contact</p>
                {supplier.public_contact_email ? <p>{supplier.public_contact_email}</p> : null}
                {supplier.public_contact_phone ? <p>{supplier.public_contact_phone}</p> : null}
              </div>
            ) : null}
          </CardContent>
        </Card>
      </div>

      <Dialog open={rfqOpen} onOpenChange={setRfqOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Send RFQ to {supplier.name}</DialogTitle>
            <DialogDescription>Request availability and formal commercial pricing.</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleSendRfq} className="space-y-4">
            {rfqError ? <AlertBanner variant="error">{rfqError}</AlertBanner> : null}
            <FormField id="direct-rfq-name" label="Part Description / Name" required>
              <Input
                id="direct-rfq-name"
                value={partName}
                onChange={(e) => setPartName(e.target.value)}
                placeholder="e.g. Deep Groove Ball Bearing 6205-2RS"
              />
            </FormField>
            <div className="grid grid-cols-3 gap-3">
              <FormField id="direct-rfq-pn" label="Part Number">
                <Input
                  id="direct-rfq-pn"
                  value={partNumber}
                  onChange={(e) => setPartNumber(e.target.value)}
                  placeholder="6205-2RS"
                />
              </FormField>
              <FormField id="direct-rfq-qty" label="Quantity" required>
                <Input
                  id="direct-rfq-qty"
                  type="number"
                  min={1}
                  value={qty}
                  onChange={(e) => setQty(e.target.value)}
                />
              </FormField>
              <FormField id="direct-rfq-urgency" label="Urgency" required>
                <Select
                  id="direct-rfq-urgency"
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
            <FormField id="direct-rfq-notes" label="Notes">
              <Textarea
                id="direct-rfq-notes"
                rows={3}
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
              />
            </FormField>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setRfqOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={submitting}>
                {submitting ? <Spinner className="h-4 w-4 mr-2" /> : null}
                Send RFQ
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
