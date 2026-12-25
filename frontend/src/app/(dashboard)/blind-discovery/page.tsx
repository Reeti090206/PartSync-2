"use client";

import * as React from "react";
import Link from "next/link";
import { CheckCircle2, Eye, EyeOff, Search, Send, ShieldCheck } from "lucide-react";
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
  BlindRequestResponse,
  BlindSearchResultItem,
  PartCondition,
} from "@/types/api";

function disclosureVariant(
  status: BlindRequestResponse["disclosure_status"]
): "success" | "warning" | "secondary" | "destructive" {
  if (status === "DISCLOSED") return "success";
  if (status === "PENDING") return "warning";
  if (status === "REJECTED") return "destructive";
  return "secondary";
}

export default function BlindDiscoveryPage() {
  const [tab, setTab] = React.useState<"search" | "sent" | "incoming">("search");

  // Search state
  const [query, setQuery] = React.useState("6205-2RS");
  const [requiredQty, setRequiredQty] = React.useState("4");
  const [searching, setSearching] = React.useState(false);
  const [searchError, setSearchError] = React.useState<string | null>(null);
  const [searchResults, setSearchResults] = React.useState<BlindSearchResultItem[] | null>(null);

  // Requests state
  const [sentRequests, setSentRequests] = React.useState<BlindRequestResponse[]>([]);
  const [incomingRequests, setIncomingRequests] = React.useState<BlindRequestResponse[]>([]);
  const [loadingReqs, setLoadingReqs] = React.useState(false);
  const [reqError, setReqError] = React.useState<string | null>(null);
  const [bannerMsg, setBannerMsg] = React.useState<string | null>(null);
  const [busyId, setBusyId] = React.useState<string | null>(null);

  // Send request dialog
  const [reqItem, setReqItem] = React.useState<BlindSearchResultItem | null>(null);
  const [reqQty, setReqQty] = React.useState("4");
  const [deliveryReqs, setDeliveryReqs] = React.useState("Nagpur industrial delivery");
  const [submittingReq, setSubmittingReq] = React.useState(false);

  // Submit offer dialog
  const [offerReq, setOfferReq] = React.useState<BlindRequestResponse | null>(null);
  const [offerQty, setOfferQty] = React.useState("4");
  const [offerPrice, setOfferPrice] = React.useState("420.00");
  const [offerCond, setOfferCond] = React.useState<PartCondition>("NEW");
  const [offerEta, setOfferEta] = React.useState("1-2 business days");
  const [offerNotes, setOfferNotes] = React.useState("");
  const [submittingOffer, setSubmittingOffer] = React.useState(false);

  const loadRequests = React.useCallback(async () => {
    setLoadingReqs(true);
    setReqError(null);
    try {
      const [sent, incoming] = await Promise.all([
        api.blindDiscovery.listRequests("BUYER"),
        api.blindDiscovery.listRequests("SUPPLIER"),
      ]);
      setSentRequests(sent.items);
      setIncomingRequests(incoming.items);
    } catch (err) {
      setReqError(err instanceof ApiError ? err.message : "Failed to load blind requests.");
    } finally {
      setLoadingReqs(false);
    }
  }, []);

  React.useEffect(() => {
    void loadRequests();
  }, [loadRequests]);

  async function handleSearch(e: React.FormEvent) {
    e.preventDefault();
    setSearching(true);
    setSearchError(null);
    setBannerMsg(null);
    try {
      const qty = Math.max(1, Number.parseInt(requiredQty, 10) || 1);
      const res = await api.blindDiscovery.search({
        query: query.trim(),
        required_quantity: qty,
      });
      setSearchResults(res.items);
    } catch (err) {
      setSearchError(err instanceof ApiError ? err.message : "Blind search failed.");
    } finally {
      setSearching(false);
    }
  }

  async function handleCreateRequest(e: React.FormEvent) {
    e.preventDefault();
    if (!reqItem) return;
    setSubmittingReq(true);
    setReqError(null);
    try {
      await api.blindDiscovery.createRequest({
        anon_supplier_ref: reqItem.anon_supplier_ref,
        required_quantity: Math.max(1, Number.parseInt(reqQty, 10) || 1),
        delivery_requirements: deliveryReqs.trim() || undefined,
      });
      setReqItem(null);
      setBannerMsg(`Anonymous request sent to ${reqItem.anon_supplier_ref}.`);
      setTab("sent");
      await loadRequests();
    } catch (err) {
      setReqError(err instanceof ApiError ? err.message : "Failed to send blind request.");
    } finally {
      setSubmittingReq(false);
    }
  }

  async function handleSubmitOffer(e: React.FormEvent) {
    e.preventDefault();
    if (!offerReq) return;
    setSubmittingOffer(true);
    setReqError(null);
    try {
      await api.blindDiscovery.submitOffer(offerReq.id, {
        offered_quantity: Math.max(1, Number.parseInt(offerQty, 10) || 1),
        unit_price: offerPrice.trim(),
        currency: "INR",
        condition: offerCond,
        delivery_estimate: offerEta.trim(),
        notes: offerNotes.trim() || undefined,
      });
      setOfferReq(null);
      setBannerMsg(`Offer submitted anonymously for ${offerReq.request_number}.`);
      await loadRequests();
    } catch (err) {
      setReqError(err instanceof ApiError ? err.message : "Failed to submit offer.");
    } finally {
      setSubmittingOffer(false);
    }
  }

  async function runAction(id: string, fn: () => Promise<unknown>, okMsg: string) {
    setBusyId(id);
    setReqError(null);
    setBannerMsg(null);
    try {
      await fn();
      setBannerMsg(okMsg);
      await loadRequests();
    } catch (err) {
      setReqError(err instanceof ApiError ? err.message : "Action failed.");
    } finally {
      setBusyId(null);
    }
  }

  function renderDisclosureBlock(req: BlindRequestResponse) {
    const busy = busyId === req.id;
    const isBuyer = req.role === "BUYER";
    const myApproved = isBuyer ? req.buyer_disclosure_approved : req.supplier_disclosure_approved;

    return (
      <div className="rounded-md border border-slate-200 bg-slate-50 p-3 space-y-2 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            {req.disclosure_status === "DISCLOSED" ? (
              <Eye className="h-3.5 w-3.5 text-emerald-700" />
            ) : (
              <EyeOff className="h-3.5 w-3.5 text-slate-500" />
            )}
            <span className="font-medium text-slate-800">Identity Disclosure:</span>
            <Badge variant={disclosureVariant(req.disclosure_status)}>
              {req.disclosure_status}
            </Badge>
          </div>
          <span className="text-slate-500">
            Buyer: {req.buyer_disclosure_approved ? "Approved" : "Pending"} · Supplier:{" "}
            {req.supplier_disclosure_approved ? "Approved" : "Pending"}
          </span>
        </div>

        {req.disclosure_status === "DISCLOSED" && req.disclosed_partner ? (
          <div className="rounded border border-emerald-200 bg-emerald-50 p-2.5 text-emerald-950">
            <p className="font-semibold flex items-center gap-1.5">
              <ShieldCheck className="h-3.5 w-3.5" />
              {req.disclosed_partner.name} ({req.disclosed_partner.org_type})
            </p>
            <p className="text-emerald-800 mt-0.5">
              {req.disclosed_partner.city}, {req.disclosed_partner.state},{" "}
              {req.disclosed_partner.country} · {req.disclosed_partner.contact_email}
              {req.disclosed_partner.contact_phone ? ` · ${req.disclosed_partner.contact_phone}` : ""}
            </p>
          </div>
        ) : (
          <div className="flex flex-wrap gap-2">
            {req.disclosure_status === "HIDDEN" || req.disclosure_status === "REJECTED" ? (
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() =>
                  void runAction(
                    req.id,
                    () => api.blindDiscovery.requestDisclosure(req.id),
                    `Disclosure requested for ${req.request_number}. Both parties must approve.`
                  )
                }
              >
                Request Disclosure
              </Button>
            ) : null}
            {req.disclosure_status === "PENDING" && !myApproved ? (
              <Button
                size="sm"
                disabled={busy}
                onClick={() =>
                  void runAction(
                    req.id,
                    () => api.blindDiscovery.approveDisclosure(req.id),
                    `Disclosure approval recorded for ${req.request_number}.`
                  )
                }
              >
                Approve Disclosure
              </Button>
            ) : null}
            {req.disclosure_status === "PENDING" ? (
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() =>
                  void runAction(
                    req.id,
                    () => api.blindDiscovery.rejectDisclosure(req.id),
                    `Disclosure rejected for ${req.request_number}. Identities remain hidden.`
                  )
                }
              >
                Reject Disclosure
              </Button>
            ) : null}
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Blind Inventory Discovery</h1>
        <p className="text-sm text-slate-500 mt-1">
          Discover matching spare parts anonymously, exchange requests and offers, and reveal
          organization identities only with mutual two-party approval.
        </p>
      </div>

      {bannerMsg ? <AlertBanner variant="success">{bannerMsg}</AlertBanner> : null}
      {reqError ? <AlertBanner variant="error">{reqError}</AlertBanner> : null}

      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-2">
        <Button
          size="sm"
          variant={tab === "search" ? "default" : "outline"}
          onClick={() => setTab("search")}
        >
          <Search className="h-3.5 w-3.5 mr-1.5" />
          Blind Search
        </Button>
        <Button
          size="sm"
          variant={tab === "sent" ? "default" : "outline"}
          onClick={() => setTab("sent")}
        >
          Sent Requests ({sentRequests.length})
        </Button>
        <Button
          size="sm"
          variant={tab === "incoming" ? "default" : "outline"}
          onClick={() => setTab("incoming")}
        >
          Incoming Requests ({incomingRequests.length})
        </Button>
      </div>

      {tab === "search" ? (
        <div className="space-y-4">
          <Card>
            <CardContent className="pt-6">
              <form onSubmit={handleSearch} className="grid gap-3 sm:grid-cols-4">
                <FormField id="bd-query" label="Part Number or Keyword" className="sm:col-span-2">
                  <Input
                    id="bd-query"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    placeholder="6205-2RS"
                    required
                  />
                </FormField>
                <FormField id="bd-qty" label="Required Quantity">
                  <Input
                    id="bd-qty"
                    type="number"
                    min={1}
                    value={requiredQty}
                    onChange={(e) => setRequiredQty(e.target.value)}
                    required
                  />
                </FormField>
                <div className="flex items-end">
                  <Button type="submit" className="w-full" disabled={searching}>
                    {searching ? <Spinner className="h-4 w-4 mr-2 text-white" /> : null}
                    Search Anonymously
                  </Button>
                </div>
              </form>
            </CardContent>
          </Card>

          {searchError ? <ErrorState message={searchError} /> : null}
          {searchResults && searchResults.length === 0 ? (
            <EmptyState
              title="No eligible blind matches found"
              description="Ensure at least one peer organization opted into Blind Discovery in Organization Profile."
            />
          ) : null}

          {searchResults && searchResults.length > 0 ? (
            <div className="grid gap-4 md:grid-cols-2">
              {searchResults.map((item) => (
                <Card key={item.anon_supplier_ref}>
                  <CardHeader className="pb-2">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <CardTitle className="text-base">
                          {item.canonical_part_number} — {item.part_name}
                        </CardTitle>
                        <CardDescription className="mt-1">
                          Anonymous Supplier:{" "}
                          <span className="font-mono font-semibold text-slate-900">
                            {item.anon_supplier_ref}
                          </span>
                        </CardDescription>
                      </div>
                      <Badge variant={item.match_type === "EXACT" ? "success" : "warning"}>
                        {item.match_type}
                      </Badge>
                    </div>
                  </CardHeader>
                  <CardContent className="space-y-3 text-xs">
                    <div className="flex flex-wrap gap-2">
                      <Badge variant="outline">Condition: {item.condition}</Badge>
                      <Badge variant="outline">Availability: {item.availability_band}</Badge>
                      <Badge variant="outline">Distance: {item.distance_band}</Badge>
                    </div>
                    {item.requires_engineering_validation ? (
                      <AlertBanner variant="warning">
                        Potential match — engineering validation required before substitution.
                      </AlertBanner>
                    ) : null}
                    <div className="flex justify-end">
                      <Button
                        size="sm"
                        onClick={() => {
                          setReqItem(item);
                          setReqQty(requiredQty);
                        }}
                      >
                        <Send className="h-3.5 w-3.5 mr-1.5" />
                        Send Blind Request
                      </Button>
                    </div>
                  </CardContent>
                </Card>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}

      {tab === "sent" ? (
        loadingReqs ? (
          <LoadingState title="Loading sent blind requests..." />
        ) : sentRequests.length === 0 ? (
          <EmptyState
            title="No sent blind requests"
            description="Search anonymously first and send a blind request against an opaque supplier reference."
          />
        ) : (
          <div className="space-y-4">
            {sentRequests.map((req) => (
              <Card key={req.id}>
                <CardHeader className="pb-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <CardTitle className="text-base">
                        {req.request_number} · {req.requested_part_number} ({req.required_quantity} units)
                      </CardTitle>
                      <CardDescription>
                        Supplier Ref:{" "}
                        <span className="font-mono font-semibold text-slate-900">
                          {req.anon_supplier_ref}
                        </span>
                      </CardDescription>
                    </div>
                    <Badge variant={req.status === "AWARDED" ? "success" : "outline"}>
                      {req.status}
                    </Badge>
                  </div>
                </CardHeader>
                <CardContent className="space-y-3 text-xs">
                  {renderDisclosureBlock(req)}

                  {req.purchase_order_id ? (
                    <AlertBanner variant="success">
                      <span className="inline-flex items-center gap-1.5">
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        Offer accepted and stock reserved.{" "}
                        <Link
                          href={`/orders/${req.purchase_order_id}`}
                          className="underline font-semibold"
                        >
                          View Purchase Order
                        </Link>
                      </span>
                    </AlertBanner>
                  ) : null}

                  <div className="space-y-2">
                    <p className="font-semibold text-slate-800">Offers ({req.offers.length})</p>
                    {req.offers.length === 0 ? (
                      <p className="text-slate-500">Awaiting supplier offer.</p>
                    ) : (
                      req.offers.map((offer) => (
                        <div
                          key={offer.id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 p-2.5"
                        >
                          <div>
                            <p className="font-medium text-slate-900">
                              {offer.offered_quantity} units @ {offer.currency} {offer.unit_price}{" "}
                              ({offer.condition}) · ETA: {offer.delivery_estimate}
                            </p>
                            {offer.notes ? (
                              <p className="text-slate-500 mt-0.5">{offer.notes}</p>
                            ) : null}
                          </div>
                          <div className="flex items-center gap-2">
                            <Badge variant={offer.status === "ACCEPTED" ? "success" : "outline"}>
                              {offer.status}
                            </Badge>
                            {offer.status === "SUBMITTED" && req.status !== "AWARDED" ? (
                              <Button
                                size="sm"
                                disabled={busyId === offer.id}
                                onClick={() =>
                                  void runAction(
                                    offer.id,
                                    () => api.blindDiscovery.acceptOffer(offer.id),
                                    `Offer accepted! Stock reserved and Purchase Order created.`
                                  )
                                }
                              >
                                Accept Offer
                              </Button>
                            ) : null}
                          </div>
                        </div>
                      ))
                    )}
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        )
      ) : null}

      {tab === "incoming" ? (
        loadingReqs ? (
          <LoadingState title="Loading incoming blind requests..." />
        ) : incomingRequests.length === 0 ? (
          <EmptyState
            title="No incoming blind requests"
            description="Enable Blind Discovery in Organization Profile to receive anonymous requests."
          />
        ) : (
          <div className="space-y-4">
            {incomingRequests.map((req) => (
              <Card key={req.id}>
                <CardHeader className="pb-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <CardTitle className="text-base">
                        {req.request_number} · {req.requested_part_number} ({req.required_quantity} units)
                      </CardTitle>
                      <CardDescription>
                        Anonymous Buyer:{" "}
                        <span className="font-mono font-semibold text-slate-900">
                          {req.anon_buyer_ref}
                        </span>
                      </CardDescription>
                    </div>
                    <Badge variant={req.status === "AWARDED" ? "success" : "outline"}>
                      {req.status}
                    </Badge>
                  </div>
                </CardHeader>
                <CardContent className="space-y-3 text-xs">
                  <p className="text-slate-600">
                    <strong>Part:</strong> {req.requested_part_name}
                    {req.delivery_requirements
                      ? ` · Delivery: ${req.delivery_requirements}`
                      : ""}
                  </p>
                  {renderDisclosureBlock(req)}

                  <div className="flex flex-wrap gap-2">
                    {req.status === "PENDING" ? (
                      <>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={busyId === req.id}
                          onClick={() =>
                            void runAction(
                              req.id,
                              () => api.blindDiscovery.respondRequest(req.id, "ACCEPT"),
                              `Request ${req.request_number} accepted.`
                            )
                          }
                        >
                          Accept Request
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={busyId === req.id}
                          onClick={() =>
                            void runAction(
                              req.id,
                              () => api.blindDiscovery.respondRequest(req.id, "REJECT"),
                              `Request ${req.request_number} rejected.`
                            )
                          }
                        >
                          Reject Request
                        </Button>
                      </>
                    ) : null}
                    {req.status !== "REJECTED" && req.status !== "AWARDED" ? (
                      <Button
                        size="sm"
                        onClick={() => {
                          setOfferReq(req);
                          setOfferQty(String(req.required_quantity));
                        }}
                      >
                        Submit Offer
                      </Button>
                    ) : null}
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        )
      ) : null}

      <Dialog open={Boolean(reqItem)} onOpenChange={(o) => !o && setReqItem(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Send Anonymous Request</DialogTitle>
            <DialogDescription>
              Requesting {reqItem?.canonical_part_number} from{" "}
              <span className="font-mono font-semibold">{reqItem?.anon_supplier_ref}</span>. Your
              organization identity remains hidden unless both parties approve disclosure.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleCreateRequest} className="space-y-3">
            <FormField id="sr-qty" label="Required Quantity" required>
              <Input
                id="sr-qty"
                type="number"
                min={1}
                value={reqQty}
                onChange={(e) => setReqQty(e.target.value)}
              />
            </FormField>
            <FormField id="sr-del" label="Delivery Requirements">
              <Textarea
                id="sr-del"
                rows={2}
                value={deliveryReqs}
                onChange={(e) => setDeliveryReqs(e.target.value)}
              />
            </FormField>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setReqItem(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={submittingReq}>
                {submittingReq ? <Spinner className="h-4 w-4 mr-2 text-white" /> : null}
                Send Request
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog open={Boolean(offerReq)} onOpenChange={(o) => !o && setOfferReq(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Submit Anonymous Offer</DialogTitle>
            <DialogDescription>
              Responding to <span className="font-mono font-semibold">{offerReq?.anon_buyer_ref}</span>{" "}
              for {offerReq?.requested_part_number}.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleSubmitOffer} className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <FormField id="of-qty" label="Offered Quantity" required>
                <Input
                  id="of-qty"
                  type="number"
                  min={1}
                  value={offerQty}
                  onChange={(e) => setOfferQty(e.target.value)}
                />
              </FormField>
              <FormField id="of-price" label="Unit Price (INR)" required>
                <Input
                  id="of-price"
                  type="number"
                  step="0.01"
                  min="0"
                  value={offerPrice}
                  onChange={(e) => setOfferPrice(e.target.value)}
                />
              </FormField>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <FormField id="of-cond" label="Condition">
                <Select
                  id="of-cond"
                  value={offerCond}
                  onChange={(e) => setOfferCond(e.target.value as PartCondition)}
                  options={[
                    { value: "NEW", label: "New" },
                    { value: "SURPLUS_UNUSED", label: "Surplus Unused" },
                    { value: "REFURBISHED", label: "Refurbished" },
                    { value: "USED_TESTED", label: "Used Tested" },
                  ]}
                />
              </FormField>
              <FormField id="of-eta" label="Delivery Estimate" required>
                <Input
                  id="of-eta"
                  value={offerEta}
                  onChange={(e) => setOfferEta(e.target.value)}
                />
              </FormField>
            </div>
            <FormField id="of-notes" label="Notes">
              <Textarea
                id="of-notes"
                rows={2}
                value={offerNotes}
                onChange={(e) => setOfferNotes(e.target.value)}
              />
            </FormField>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setOfferReq(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={submittingOffer}>
                {submittingOffer ? <Spinner className="h-4 w-4 mr-2 text-white" /> : null}
                Submit Offer
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
