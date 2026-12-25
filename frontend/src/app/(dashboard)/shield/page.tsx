"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  ArrowRight,
  Building2,
  CheckCircle2,
  EyeOff,
  Inbox,
  Lock,
  Mail,
  MapPin,
  Phone,
  Send,
  Shield,
  ShieldCheck,
  XCircle,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { ApiError, api } from "@/lib/api";
import type {
  ShieldBuyerMatchResponse,
  ShieldIntroductionStatus,
  ShieldRequestResponse,
  ShieldRevealedContact,
  ShieldSupplierRequestResponse,
  ShieldUrgency,
} from "@/types/api";

function getStatusBadge(status: ShieldIntroductionStatus) {
  switch (status) {
    case "DISCOVERED":
      return <Badge variant="secondary">Anonymous Match</Badge>;
    case "INTRO_REQUESTED":
      return <Badge variant="warning">Intro Requested</Badge>;
    case "SUPPLIER_ACCEPTED":
      return <Badge variant="info">Supplier Accepted — Consent Pending</Badge>;
    case "SUPPLIER_REJECTED":
      return <Badge variant="destructive">Supplier Rejected</Badge>;
    case "MUTUALLY_APPROVED":
      return <Badge variant="success">Mutually Approved</Badge>;
    case "DECLINED":
      return <Badge variant="destructive">Disclosure Declined</Badge>;
  }
}

function getMatchTypeLabel(matchType: ShieldBuyerMatchResponse["match_type"]) {
  switch (matchType) {
    case "EXACT_PART_NUMBER":
      return "Exact Part #";
    case "NORMALIZED_PART_NUMBER":
      return "Normalized Part #";
    case "PART_NAME_MATCH":
      return "Part Name Match";
    case "POTENTIAL_ALTERNATIVE":
      return "Potential Alternative";
  }
}

function RevealedContactBox({
  contact,
  roleLabel,
}: {
  contact: ShieldRevealedContact;
  roleLabel: string;
}) {
  return (
    <div className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50/70 p-3 text-sm">
      <div className="mb-2 flex items-center justify-between">
        <div className="flex items-center gap-2 font-semibold text-emerald-900">
          <ShieldCheck className="h-4 w-4 text-emerald-600" />
          <span>Mutual Consent Complete — {roleLabel}</span>
        </div>
        <Link
          href="/rfqs"
          className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700 hover:underline"
        >
          Proceed to Procurement
          <ArrowRight className="h-3.5 w-3.5" />
        </Link>
      </div>
      <div className="grid gap-1.5 text-xs text-slate-700 sm:grid-cols-2">
        <div className="flex items-center gap-1.5">
          <Building2 className="h-3.5 w-3.5 text-emerald-700" />
          <span className="font-medium text-slate-900">
            {contact.organization_name}
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          <Mail className="h-3.5 w-3.5 text-emerald-700" />
          <span>{contact.contact_email}</span>
        </div>
        <div className="flex items-center gap-1.5">
          <MapPin className="h-3.5 w-3.5 text-emerald-700" />
          <span>
            {contact.address}, {contact.city}, {contact.state}
          </span>
        </div>
        {contact.contact_phone && (
          <div className="flex items-center gap-1.5">
            <Phone className="h-3.5 w-3.5 text-emerald-700" />
            <span>{contact.contact_phone}</span>
          </div>
        )}
      </div>
    </div>
  );
}

export default function PartSyncShieldPage() {
  const [activeTab, setActiveTab] = useState<"buyer" | "supplier">("buyer");

  const [partNumber, setPartNumber] = useState("");
  const [partName, setPartName] = useState("");
  const [quantity, setQuantity] = useState("4");
  const [urgency, setUrgency] = useState<ShieldUrgency>("HIGH");
  const [notes, setNotes] = useState("");

  const [requests, setRequests] = useState<ShieldRequestResponse[]>([]);
  const [incoming, setIncoming] = useState<ShieldSupplierRequestResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [busyMatchId, setBusyMatchId] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [reqRes, incRes] = await Promise.all([
        api.shield.listRequests(),
        api.shield.listIncoming(),
      ]);
      setRequests(reqRes.items);
      setIncoming(incRes.items);
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? err.message
          : "Failed to load PartSync Shield data."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  async function handleCreateRequest(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setSuccessMsg(null);

    const qty = Number.parseInt(quantity, 10);
    if (!partName.trim() || Number.isNaN(qty) || qty < 1) {
      setErrorMsg("Enter a valid part name and quantity (>= 1).");
      return;
    }

    setSubmitting(true);
    try {
      const created = await api.shield.createRequest({
        part_number: partNumber.trim() || null,
        part_name: partName.trim(),
        requested_quantity: qty,
        urgency,
        notes: notes.trim() || null,
      });
      setRequests((prev) => [created, ...prev]);
      setSuccessMsg(
        created.matches.length > 0
          ? `Found ${created.matches.length} anonymous match(es). Identities and exact stock remain hidden.`
          : "Private request logged. No matching verified stock is currently available."
      );
      setPartNumber("");
      setPartName("");
      setNotes("");
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError ? err.message : "Could not submit Shield request."
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function handleRequestIntro(matchId: string) {
    setBusyMatchId(matchId);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      await api.shield.requestIntroduction(matchId);
      setSuccessMsg(
        "Anonymous introduction requested. The partner will see your part requirement without your identity."
      );
      await loadData();
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? err.message
          : "Failed to request introduction."
      );
    } finally {
      setBusyMatchId(null);
    }
  }

  async function handleBuyerConsent(matchId: string, approved: boolean) {
    setBusyMatchId(matchId);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const updated = await api.shield.submitBuyerConsent(matchId, approved);
      setSuccessMsg(
        updated.mutual_approval
          ? "Mutual consent approved! Contact details are now unlocked."
          : approved
            ? "Your identity disclosure is approved. Waiting for the partner's consent."
            : "Identity disclosure declined. Both parties remain anonymous."
      );
      await loadData();
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError ? err.message : "Failed to record buyer consent."
      );
    } finally {
      setBusyMatchId(null);
    }
  }

  async function handleSupplierRespond(matchId: string, accept: boolean) {
    setBusyMatchId(matchId);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      if (accept) {
        await api.shield.acceptIncoming(matchId);
        setSuccessMsg(
          "Introduction accepted. Approve identity disclosure when you are ready to connect."
        );
      } else {
        await api.shield.rejectIncoming(matchId);
        setSuccessMsg("Introduction rejected. Your identity remains hidden.");
      }
      await loadData();
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? err.message
          : "Failed to respond to introduction."
      );
    } finally {
      setBusyMatchId(null);
    }
  }

  async function handleSupplierConsent(matchId: string, approved: boolean) {
    setBusyMatchId(matchId);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const updated = await api.shield.submitSupplierConsent(matchId, approved);
      setSuccessMsg(
        updated.mutual_approval
          ? "Mutual consent approved! Buyer contact details are now unlocked."
          : approved
            ? "Your identity disclosure is approved. Waiting for the buyer's consent."
            : "Identity disclosure declined. Both parties remain anonymous."
      );
      await loadData();
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? err.message
          : "Failed to record supplier consent."
      );
    } finally {
      setBusyMatchId(null);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <Shield className="h-6 w-6 text-indigo-600" />
            <h1 className="text-2xl font-bold tracking-tight text-slate-900">
              PartSync Shield
            </h1>
            <Badge variant="info">Privacy-Preserving Discovery</Badge>
          </div>
          <p className="mt-1 text-sm text-slate-600">
            Discover spare parts across participating factories without exposing
            competitor identities, exact stock quantities, or precise locations.
          </p>
        </div>

        <div className="flex rounded-lg border border-slate-200 bg-white p-1">
          <button
            type="button"
            onClick={() => setActiveTab("buyer")}
            className={`rounded-md px-3 py-1.5 text-sm font-medium transition ${
              activeTab === "buyer"
                ? "bg-indigo-600 text-white"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Private Discovery ({requests.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("supplier")}
            className={`rounded-md px-3 py-1.5 text-sm font-medium transition ${
              activeTab === "supplier"
                ? "bg-indigo-600 text-white"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Incoming Requests ({incoming.length})
          </button>
        </div>
      </div>

      {/* Privacy Guarantee Banner */}
      <div className="flex items-start gap-3 rounded-lg border border-indigo-200 bg-indigo-50/70 p-3.5 text-sm text-indigo-950">
        <Lock className="mt-0.5 h-4 w-4 shrink-0 text-indigo-600" />
        <div>
          <span className="font-semibold">Zero-Leakage Protocol:</span>{" "}
          Supplier identity, exact stock counts, unit prices, and street
          addresses stay hidden on the backend. Contact details unlock{" "}
          <span className="font-semibold">only after mutual approval</span> by
          both factories.
        </div>
      </div>

      {errorMsg && (
        <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
          <XCircle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {successMsg && (
        <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{successMsg}</span>
        </div>
      )}

      {activeTab === "buyer" ? (
        <div className="grid gap-6 lg:grid-cols-12">
          {/* Submit Private Request */}
          <Card className="lg:col-span-4">
            <CardHeader>
              <CardTitle className="text-base">
                Submit Private Requirement
              </CardTitle>
              <CardDescription>
                PartSync searches verified partner stock internally and returns
                anonymous matches.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleCreateRequest} className="space-y-4">
                <div className="space-y-1.5">
                  <Label htmlFor="shield-pn">Part Number (Optional)</Label>
                  <Input
                    id="shield-pn"
                    placeholder="e.g. 6205-2RS"
                    value={partNumber}
                    onChange={(e) => setPartNumber(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="shield-name">Part Name *</Label>
                  <Input
                    id="shield-name"
                    required
                    placeholder="e.g. Deep Groove Ball Bearing 6205-2RS"
                    value={partName}
                    onChange={(e) => setPartName(e.target.value)}
                  />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1.5">
                    <Label htmlFor="shield-qty">Quantity *</Label>
                    <Input
                      id="shield-qty"
                      type="number"
                      min={1}
                      required
                      value={quantity}
                      onChange={(e) => setQuantity(e.target.value)}
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="shield-urgency">Urgency</Label>
                    <Select
                      id="shield-urgency"
                      value={urgency}
                      onChange={(e) =>
                        setUrgency(e.target.value as ShieldUrgency)
                      }
                    >
                      <option value="LOW">Low</option>
                      <option value="MEDIUM">Medium</option>
                      <option value="HIGH">High</option>
                      <option value="CRITICAL">Critical</option>
                    </Select>
                  </div>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="shield-notes">Technical Notes</Label>
                  <Textarea
                    id="shield-notes"
                    rows={2}
                    placeholder="Tolerance, seal type, or delivery window..."
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                  />
                </div>
                <Button
                  type="submit"
                  className="w-full"
                  disabled={submitting}
                >
                  <Shield className="mr-2 h-4 w-4" />
                  {submitting
                    ? "Searching Privately..."
                    : "Run Anonymous Discovery"}
                </Button>
              </form>
            </CardContent>
          </Card>

          {/* Buyer Match Results */}
          <div className="space-y-4 lg:col-span-8">
            {loading ? (
              <Card>
                <CardContent className="py-10 text-center text-sm text-slate-500">
                  Loading private discovery requests...
                </CardContent>
              </Card>
            ) : requests.length === 0 ? (
              <Card>
                <CardContent className="py-12 text-center">
                  <EyeOff className="mx-auto h-8 w-8 text-slate-400" />
                  <p className="mt-2 text-sm font-medium text-slate-900">
                    No private requests yet
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    Submit a spare-part requirement on the left to discover
                    anonymous stock matches.
                  </p>
                </CardContent>
              </Card>
            ) : (
              requests.map((req) => (
                <Card key={req.id}>
                  <CardHeader className="pb-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <CardTitle className="text-base">
                          {req.part_name}
                        </CardTitle>
                        <CardDescription>
                          {req.requested_part_number
                            ? `Part #: ${req.requested_part_number}`
                            : "Name-based search"}{" "}
                          · Qty Needed: {req.requested_quantity} · Urgency:{" "}
                          {req.urgency}
                        </CardDescription>
                      </div>
                      <Badge variant="secondary">
                        {req.matches.length} Anonymous Match(es)
                      </Badge>
                    </div>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    {req.matches.length === 0 ? (
                      <p className="rounded-md bg-slate-50 p-3 text-xs text-slate-600">
                        No verified partner currently holds matching free stock.
                      </p>
                    ) : (
                      req.matches.map((m) => (
                        <div
                          key={m.id}
                          className="rounded-lg border border-slate-200 bg-slate-50/50 p-3.5"
                        >
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <div className="space-y-1">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="font-semibold text-slate-900">
                                  {m.anonymous_label}
                                </span>
                                <Badge variant="info">
                                  {getMatchTypeLabel(m.match_type)}
                                </Badge>
                                <Badge
                                  variant={
                                    m.availability_band === "SUFFICIENT"
                                      ? "success"
                                      : "warning"
                                  }
                                >
                                  {m.availability_band === "SUFFICIENT"
                                    ? "Sufficient Stock"
                                    : "Partial Stock"}
                                </Badge>
                                {getStatusBadge(m.introduction_status)}
                              </div>
                              <p className="text-xs text-slate-600">
                                Canonical: {m.canonical_part_number} ·{" "}
                                {m.part_name} · Condition: {m.condition} ·
                                Region: {m.region_label}
                              </p>
                              <div className="flex flex-wrap items-center gap-3 pt-1 text-xs text-slate-500">
                                <span className="inline-flex items-center gap-1">
                                  <EyeOff className="h-3 w-3" />
                                  Exact qty &amp; address hidden
                                </span>
                                <span>
                                  Buyer Consent:{" "}
                                  <strong>{m.buyer_consent}</strong>
                                </span>
                                <span>
                                  Partner Consent:{" "}
                                  <strong>{m.supplier_consent}</strong>
                                </span>
                              </div>
                            </div>

                            <div className="flex flex-wrap items-center gap-2">
                              {m.introduction_status === "DISCOVERED" && (
                                <Button
                                  size="sm"
                                  disabled={busyMatchId === m.id}
                                  onClick={() => handleRequestIntro(m.id)}
                                >
                                  <Send className="mr-1.5 h-3.5 w-3.5" />
                                  Request Introduction
                                </Button>
                              )}

                              {m.introduction_status === "SUPPLIER_ACCEPTED" &&
                                m.buyer_consent === "PENDING" && (
                                  <>
                                    <Button
                                      size="sm"
                                      disabled={busyMatchId === m.id}
                                      onClick={() =>
                                        handleBuyerConsent(m.id, true)
                                      }
                                    >
                                      Approve Identity Share
                                    </Button>
                                    <Button
                                      size="sm"
                                      variant="outline"
                                      disabled={busyMatchId === m.id}
                                      onClick={() =>
                                        handleBuyerConsent(m.id, false)
                                      }
                                    >
                                      Decline
                                    </Button>
                                  </>
                                )}
                            </div>
                          </div>

                          {m.mutual_approval && m.revealed_contact && (
                            <RevealedContactBox
                              contact={m.revealed_contact}
                              roleLabel="Supplier Contact"
                            />
                          )}
                        </div>
                      ))
                    )}
                  </CardContent>
                </Card>
              ))
            )}
          </div>
        </div>
      ) : (
        /* Supplier Incoming Requests Tab */
        <div className="space-y-4">
          {loading ? (
            <Card>
              <CardContent className="py-10 text-center text-sm text-slate-500">
                Loading incoming Shield requests...
              </CardContent>
            </Card>
          ) : incoming.length === 0 ? (
            <Card>
              <CardContent className="py-12 text-center">
                <Inbox className="mx-auto h-8 w-8 text-slate-400" />
                <p className="mt-2 text-sm font-medium text-slate-900">
                  No incoming introduction requests
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  When another factory requests an introduction for one of your
                  parts, it will appear here anonymously.
                </p>
              </CardContent>
            </Card>
          ) : (
            incoming.map((item) => (
              <Card key={item.match_id}>
                <CardContent className="p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-slate-900">
                          {item.anonymous_buyer_label}
                        </span>
                        <Badge variant="info">
                          {getMatchTypeLabel(item.match_type)}
                        </Badge>
                        {getStatusBadge(item.introduction_status)}
                      </div>
                      <p className="text-sm text-slate-800">
                        Requested:{" "}
                        <strong>
                          {item.requested_part_number || "N/A"} —{" "}
                          {item.requested_part_name}
                        </strong>{" "}
                        · Qty: <strong>{item.requested_quantity}</strong> ·
                        Urgency: {item.urgency}
                      </p>
                      {item.buyer_note && (
                        <p className="text-xs text-slate-600">
                          Buyer note: &ldquo;{item.buyer_note}&rdquo;
                        </p>
                      )}
                      <div className="flex flex-wrap items-center gap-3 pt-1 text-xs text-slate-500">
                        <span className="inline-flex items-center gap-1">
                          <EyeOff className="h-3 w-3" />
                          Buyer identity hidden until mutual consent
                        </span>
                        <span>
                          Your Consent:{" "}
                          <strong>{item.supplier_consent}</strong>
                        </span>
                        <span>
                          Buyer Consent: <strong>{item.buyer_consent}</strong>
                        </span>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      {item.introduction_status === "INTRO_REQUESTED" && (
                        <>
                          <Button
                            size="sm"
                            disabled={busyMatchId === item.match_id}
                            onClick={() =>
                              handleSupplierRespond(item.match_id, true)
                            }
                          >
                            Accept Introduction
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={busyMatchId === item.match_id}
                            onClick={() =>
                              handleSupplierRespond(item.match_id, false)
                            }
                          >
                            Reject
                          </Button>
                        </>
                      )}

                      {item.introduction_status === "SUPPLIER_ACCEPTED" &&
                        item.supplier_consent === "PENDING" && (
                          <>
                            <Button
                              size="sm"
                              disabled={busyMatchId === item.match_id}
                              onClick={() =>
                                handleSupplierConsent(item.match_id, true)
                              }
                            >
                              Approve Identity Share
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={busyMatchId === item.match_id}
                              onClick={() =>
                                handleSupplierConsent(item.match_id, false)
                              }
                            >
                              Decline
                            </Button>
                          </>
                        )}
                    </div>
                  </div>

                  {item.mutual_approval && item.revealed_contact && (
                    <RevealedContactBox
                      contact={item.revealed_contact}
                      roleLabel="Buyer Contact"
                    />
                  )}
                </CardContent>
              </Card>
            ))
          )}
        </div>
      )}
    </div>
  );
}
