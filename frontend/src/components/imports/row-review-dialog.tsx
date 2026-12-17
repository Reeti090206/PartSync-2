"use client";

import * as React from "react";
import { Check, PlusCircle, SkipForward } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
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
import { AlertBanner, Spinner } from "@/components/ui/states";
import { api, ApiError } from "@/lib/api";
import type {
  ImportRowPreview,
  ImportRowReviewRequest,
  PartCondition,
} from "@/types/api";

export interface RowReviewDialogProps {
  importId: string;
  row: ImportRowPreview | null;
  locked: boolean;
  onClose: () => void;
  onSaved: () => void;
}

export function RowReviewDialog({
  importId,
  row,
  locked,
  onClose,
  onSaved,
}: RowReviewDialogProps) {
  const [qty, setQty] = React.useState("");
  const [price, setPrice] = React.useState("");
  const [condition, setCondition] = React.useState<PartCondition>("NEW");
  const [location, setLocation] = React.useState("");
  const [newCategory, setNewCategory] = React.useState("");
  const [submitting, setSubmitting] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!row) return;
    setQty(
      row.normalized_quantity !== null && row.normalized_quantity !== undefined
        ? String(row.normalized_quantity)
        : ""
    );
    setPrice(
      row.unit_price !== null && row.unit_price !== undefined
        ? String(row.unit_price)
        : ""
    );
    setCondition(row.condition ?? "NEW");
    setLocation(row.warehouse_location ?? "");
    setNewCategory(row.proposed_part_category ?? row.category ?? "");
    setError(null);
  }, [row]);

  if (!row) return null;
  const activeRow = row;

  async function submitReview(partial: ImportRowReviewRequest) {
    setError(null);
    const parsedQty = qty.trim() !== "" ? Number(qty.trim()) : null;
    if (parsedQty !== null && (!Number.isInteger(parsedQty) || parsedQty < 0)) {
      setError("Quantity must be a non-negative whole integer.");
      return;
    }
    const parsedPrice = price.trim() !== "" ? Number(price.trim()) : null;
    if (parsedPrice !== null && (Number.isNaN(parsedPrice) || parsedPrice < 0)) {
      setError("Unit price must be a non-negative number.");
      return;
    }

    const payload: ImportRowReviewRequest = {
      ...partial,
      corrected_quantity: parsedQty ?? undefined,
      corrected_unit_price: parsedPrice ?? undefined,
      corrected_condition: condition,
      corrected_warehouse_location: location.trim() || undefined,
    };

    setSubmitting(true);
    try {
      await api.imports.reviewRow(importId, activeRow.id, payload);
      onSaved();
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save row review.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Dialog open={Boolean(row)} onOpenChange={(open) => (!open ? onClose() : undefined)}>
      <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto" onClose={onClose}>
        <DialogHeader>
          <DialogTitle>
            Row #{activeRow.row_number}: {activeRow.raw_part_number || "Missing Part #"}
          </DialogTitle>
          <DialogDescription>
            {activeRow.raw_name || "No description provided"} &bull; Status:{" "}
            {activeRow.validation_status} &bull; Match: {activeRow.match_status}
          </DialogDescription>
        </DialogHeader>

        <div className="mt-4 space-y-4">
          {error ? (
            <AlertBanner variant="error" title="Update failed">
              {error}
            </AlertBanner>
          ) : null}

          {activeRow.errors.length > 0 ? (
            <AlertBanner variant="error" title="Validation Errors">
              <ul className="list-disc pl-4 space-y-0.5">
                {activeRow.errors.map((e, idx) => (
                  <li key={idx}>{e.message}</li>
                ))}
              </ul>
            </AlertBanner>
          ) : null}

          {activeRow.warnings.length > 0 ? (
            <AlertBanner variant="warning" title="Warnings">
              <ul className="list-disc pl-4 space-y-0.5">
                {activeRow.warnings.map((w, idx) => (
                  <li key={idx}>{w.message}</li>
                ))}
              </ul>
            </AlertBanner>
          ) : null}

          {/* Field corrections */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <FormField id="rev-qty" label="Normalized Quantity">
              <Input
                id="rev-qty"
                type="number"
                min={0}
                value={qty}
                disabled={locked || submitting}
                onChange={(e) => setQty(e.target.value)}
              />
            </FormField>
            <FormField id="rev-price" label={`Unit Price (${activeRow.currency})`}>
              <Input
                id="rev-price"
                type="number"
                min={0}
                step="0.01"
                value={price}
                disabled={locked || submitting}
                onChange={(e) => setPrice(e.target.value)}
              />
            </FormField>
            <FormField id="rev-cond" label="Condition">
              <Select
                id="rev-cond"
                value={condition}
                disabled={locked || submitting}
                onChange={(e) => setCondition(e.target.value as PartCondition)}
                options={[
                  { value: "NEW", label: "NEW" },
                  { value: "REFURBISHED", label: "REFURBISHED" },
                  { value: "SURPLUS_UNUSED", label: "SURPLUS_UNUSED" },
                  { value: "USED_TESTED", label: "USED_TESTED" },
                ]}
              />
            </FormField>
            <FormField id="rev-loc" label="Warehouse / Bin">
              <Input
                id="rev-loc"
                value={location}
                disabled={locked || submitting}
                onChange={(e) => setLocation(e.target.value)}
              />
            </FormField>
          </div>

          {/* Match Explanation & Candidate Selection */}
          <div className="rounded-md border border-slate-200 bg-slate-50/70 p-3 space-y-2">
            <p className="text-xs font-semibold text-slate-800">
              Canonical Part Resolution
            </p>
            <p className="text-xs text-slate-600">
              {activeRow.match_explanation || "No match explanation available."}
            </p>

            {activeRow.match_candidates.length > 0 ? (
              <div className="space-y-2 pt-1">
                {activeRow.match_candidates.map((cand) => {
                  const selected = activeRow.matched_part_id === cand.part_id;
                  return (
                    <div
                      key={cand.part_id}
                      className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 rounded border border-slate-200 bg-white p-2.5"
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-mono text-xs font-semibold text-slate-900">
                            {cand.canonical_part_number}
                          </span>
                          <Badge variant="outline" className="text-[10px]">
                            {cand.match_type}
                          </Badge>
                          {cand.compatibility_classification ? (
                            <Badge variant="info" className="text-[10px]">
                              {cand.compatibility_classification}
                            </Badge>
                          ) : null}
                        </div>
                        <p className="text-xs text-slate-700 truncate mt-0.5">
                          {cand.name} {cand.manufacturer ? `(${cand.manufacturer})` : ""}
                        </p>
                        <p className="text-[11px] text-slate-500 mt-0.5">{cand.explanation}</p>
                      </div>
                      {!locked ? (
                        <Button
                          type="button"
                          size="sm"
                          variant={selected ? "default" : "outline"}
                          disabled={submitting}
                          onClick={() => submitReview({ matched_part_id: cand.part_id })}
                        >
                          <Check className="h-3.5 w-3.5" />
                          {selected ? "Selected" : "Use Part"}
                        </Button>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            ) : null}

            {!locked ? (
              <div className="border-t border-slate-200 pt-3 mt-2 flex flex-col sm:flex-row gap-2 sm:items-end justify-between">
                <FormField
                  id="rev-cat"
                  label="New Canonical Part Category (if creating new Part)"
                  className="flex-1"
                >
                  <Input
                    id="rev-cat"
                    placeholder="e.g., Bearings, Motors, Valves"
                    value={newCategory}
                    disabled={submitting}
                    onChange={(e) => setNewCategory(e.target.value)}
                  />
                </FormField>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={submitting}
                  onClick={() =>
                    submitReview({
                      create_new_part: true,
                      proposed_part_category: newCategory.trim() || "Uncategorized",
                    })
                  }
                >
                  <PlusCircle className="h-3.5 w-3.5" />
                  Approve New Part
                </Button>
              </div>
            ) : null}
          </div>
        </div>

        <DialogFooter>
          {!locked ? (
            <>
              <Button
                type="button"
                variant="outline"
                disabled={submitting}
                onClick={() => submitReview({ action: "SKIP" })}
              >
                <SkipForward className="h-4 w-4" />
                Skip Row
              </Button>
              <Button
                type="button"
                disabled={submitting}
                onClick={() => submitReview({})}
              >
                {submitting ? (
                  <>
                    <Spinner className="h-4 w-4 text-white" />
                    Saving...
                  </>
                ) : (
                  "Save Field Edits"
                )}
              </Button>
            </>
          ) : (
            <Button type="button" variant="outline" onClick={onClose}>
              Close
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
