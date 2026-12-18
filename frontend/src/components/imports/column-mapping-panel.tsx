"use client";

import * as React from "react";
import { Save } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { AlertBanner, Spinner } from "@/components/ui/states";
import { api, ApiError } from "@/lib/api";
import type { ImportJobSummary, ImportQuantityMode } from "@/types/api";

const FIELD_DEFINITIONS: Array<{
  key: string;
  label: string;
  required: boolean;
}> = [
  { key: "part_number", label: "Part Number / SKU", required: true },
  { key: "name", label: "Product Name / Title", required: true },
  { key: "quantity", label: "Available Quantity", required: true },
  { key: "manufacturer", label: "Manufacturer / Brand", required: false },
  { key: "category", label: "Category", required: false },
  { key: "description", label: "Extended Description / Specs", required: false },
  { key: "unit", label: "Unit of Measure (UOM)", required: false },
  { key: "unit_price", label: "Unit Price", required: false },
  { key: "currency", label: "Currency", required: false },
  { key: "condition", label: "Condition", required: false },
  { key: "warehouse_location", label: "Warehouse / Bin Location", required: false },
];

export interface ColumnMappingPanelProps {
  job: ImportJobSummary;
  onMapped: (updatedJob: ImportJobSummary) => void;
}

export function ColumnMappingPanel({ job, onMapped }: ColumnMappingPanelProps) {
  const [mapping, setMapping] = React.useState<Record<string, string>>(
    job.column_mapping
  );
  const [quantityMode, setQuantityMode] = React.useState<ImportQuantityMode>(
    job.quantity_mode
  );
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    setMapping(job.column_mapping);
    setQuantityMode(job.quantity_mode);
    setError(null);
  }, [job]);

  const isLocked =
    job.workflow_status === "EXECUTING" ||
    job.workflow_status === "COMPLETED" ||
    job.workflow_status === "COMPLETED_WITH_ERRORS" ||
    job.workflow_status === "CANCELLED";

  const scores = job.mapping_confidence?.scores ?? {};
  const uncertainFields = new Set(job.mapping_confidence?.uncertain_fields ?? []);
  const missingRequired = FIELD_DEFINITIONS.filter(
    (f) => f.required && !mapping[f.key]
  ).map((f) => f.label);

  // Detect duplicate header assignment cleanly
  const headerCounts = new Map<string, number>();
  for (const val of Object.values(mapping)) {
    if (val) {
      headerCounts.set(val, (headerCounts.get(val) ?? 0) + 1);
    }
  }
  const hasDuplicates = Array.from(headerCounts.values()).some((c) => c > 1);

  async function handleApplyMapping() {
    setError(null);
    if (missingRequired.length > 0) {
      setError(`Please map required columns: ${missingRequired.join(", ")}.`);
      return;
    }
    if (hasDuplicates) {
      setError("Each spreadsheet column can only be mapped to one PartSync field.");
      return;
    }

    setSaving(true);
    try {
      const updated = await api.imports.updateMapping(job.id, {
        column_mapping: mapping,
        quantity_mode: quantityMode,
      });
      onMapped(updated);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to save column mapping."
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card>
      <CardHeader className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <CardTitle>Column Mapping ({job.file_name})</CardTitle>
          <CardDescription>
            Verify detected columns or adjust mappings manually before generating preview results.
            Detected {job.detected_headers.length} header(s) across {job.total_rows} row(s).
          </CardDescription>
        </div>
        <div className="flex items-center gap-2">
          <Badge variant="outline">{job.file_type}</Badge>
          <Badge
            variant={
              missingRequired.length > 0
                ? "warning"
                : uncertainFields.size > 0
                  ? "info"
                  : "success"
            }
          >
            {missingRequired.length > 0
              ? `${missingRequired.length} Required Missing`
              : uncertainFields.size > 0
                ? `${uncertainFields.size} Uncertain`
                : "Columns Mapped"}
          </Badge>
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        {error ? (
          <AlertBanner variant="error" title="Mapping validation failed">
            {error}
          </AlertBanner>
        ) : null}

        {missingRequired.length > 0 ? (
          <AlertBanner variant="warning" title="Required fields need mapping">
            Map {missingRequired.join(", ")} and click &ldquo;Apply Mapping &amp; Validate&rdquo; to
            continue to preview.
          </AlertBanner>
        ) : null}

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
          {FIELD_DEFINITIONS.map((field) => {
            const currentHeader = mapping[field.key] ?? "";
            const conf = scores[field.key];
            const isUncertain = uncertainFields.has(field.key);
            const isDup = Boolean(
              currentHeader && (headerCounts.get(currentHeader) ?? 0) > 1
            );

            return (
              <div
                key={field.key}
                className="rounded-md border border-slate-200 bg-slate-50/40 p-3 space-y-1.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <label
                    htmlFor={`map-${field.key}`}
                    className="text-xs font-semibold text-slate-800"
                  >
                    {field.label}
                    {field.required ? <span className="text-red-600 ml-0.5">*</span> : null}
                  </label>
                  {isDup ? (
                    <Badge variant="destructive" className="text-[10px]">
                      Duplicate
                    </Badge>
                  ) : currentHeader && conf !== undefined ? (
                    <Badge
                      variant={isUncertain ? "warning" : "success"}
                      className="text-[10px]"
                    >
                      {isUncertain ? "Review" : `${Math.round(conf * 100)}%`}
                    </Badge>
                  ) : null}
                </div>
                <Select
                  id={`map-${field.key}`}
                  value={currentHeader}
                  disabled={isLocked || saving}
                  aria-invalid={isDup || (field.required && !currentHeader)}
                  onChange={(e) => {
                    const nextVal = e.target.value;
                    setMapping((prev) => {
                      const copy = { ...prev };
                      if (!nextVal) {
                        delete copy[field.key];
                      } else {
                        copy[field.key] = nextVal;
                      }
                      return copy;
                    });
                  }}
                >
                  <option value="">-- Not Mapped --</option>
                  {job.detected_headers.map((hdr) => (
                    <option key={hdr} value={hdr}>
                      {hdr}
                    </option>
                  ))}
                </Select>
              </div>
            );
          })}
        </div>

        <div className="flex flex-col gap-3 border-t border-slate-200 pt-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="w-full sm:w-72">
            <Select
              aria-label="Quantity update mode"
              value={quantityMode}
              disabled={isLocked || saving}
              onChange={(e) => setQuantityMode(e.target.value as ImportQuantityMode)}
              options={[
                { value: "REPLACE", label: "Mode: Replace Available Stock" },
                { value: "INCREMENT", label: "Mode: Add to Existing Stock" },
              ]}
            />
          </div>

          {!isLocked ? (
            <Button
              type="button"
              onClick={handleApplyMapping}
              disabled={saving}
            >
              {saving ? (
                <>
                  <Spinner className="h-4 w-4 text-white" />
                  Normalizing &amp; Matching...
                </>
              ) : (
                <>
                  <Save className="h-4 w-4" />
                  Apply Mapping &amp; Validate
                </>
              )}
            </Button>
          ) : null}
        </div>
      </CardContent>
    </Card>
  );
}
