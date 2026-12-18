"use client";

import * as React from "react";
import { Download, FileSpreadsheet, Upload } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { FormField } from "@/components/ui/form-field";
import { Select } from "@/components/ui/select";
import { AlertBanner, Spinner } from "@/components/ui/states";
import { api, ApiError } from "@/lib/api";
import type { ImportJobSummary, ImportQuantityMode } from "@/types/api";

const MAX_BYTES = 10 * 1024 * 1024;

export interface ImportUploadCardProps {
  orgIsSynthetic?: boolean;
  onUploaded: (job: ImportJobSummary) => void;
}

export function ImportUploadCard({
  orgIsSynthetic = false,
  onUploaded,
}: ImportUploadCardProps) {
  const inputRef = React.useRef<HTMLInputElement | null>(null);
  const [selectedFile, setSelectedFile] = React.useState<File | null>(null);
  const [quantityMode, setQuantityMode] = React.useState<ImportQuantityMode>("REPLACE");
  const [dragActive, setDragActive] = React.useState(false);
  const [uploading, setUploading] = React.useState(false);
  const [downloadingTemplate, setDownloadingTemplate] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  function handleSelectFile(file: File | null) {
    setError(null);
    if (!file) {
      setSelectedFile(null);
      return;
    }
    const lower = file.name.toLowerCase();
    if (!lower.endsWith(".csv") && !lower.endsWith(".xlsx")) {
      setError("Unsupported file format. Please choose a .csv or .xlsx spreadsheet.");
      setSelectedFile(null);
      return;
    }
    if (file.size === 0) {
      setError("The selected file is empty (0 bytes).");
      setSelectedFile(null);
      return;
    }
    if (file.size > MAX_BYTES) {
      setError("File exceeds the 10 MB upload limit. Split into smaller batches.");
      setSelectedFile(null);
      return;
    }
    setSelectedFile(file);
  }

  async function handleUpload() {
    if (!selectedFile) {
      setError("Please select a CSV or XLSX file first.");
      return;
    }
    setUploading(true);
    setError(null);
    try {
      const job = await api.imports.upload(selectedFile, {
        quantity_mode: quantityMode,
        is_synthetic: orgIsSynthetic,
      });
      setSelectedFile(null);
      if (inputRef.current) inputRef.current.value = "";
      onUploaded(job);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Failed to upload inventory spreadsheet."
      );
    } finally {
      setUploading(false);
    }
  }

  async function handleDownloadTemplate() {
    setDownloadingTemplate(true);
    setError(null);
    try {
      const blob = await api.imports.downloadTemplate();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "partsync_inventory_template.csv";
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Unable to download sample CSV template."
      );
    } finally {
      setDownloadingTemplate(false);
    }
  }

  return (
    <Card>
      <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <CardTitle>Upload Supplier Inventory Spreadsheet</CardTitle>
          <CardDescription>
            Stage a CSV or Excel (.xlsx) stock file (up to 10 MB, 5,000 rows). Production inventory is
            not modified until you preview, review, and approve.
          </CardDescription>
        </div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={handleDownloadTemplate}
          disabled={downloadingTemplate}
        >
          <Download className="h-4 w-4" />
          {downloadingTemplate ? "Downloading..." : "Sample CSV Template"}
        </Button>
      </CardHeader>

      <CardContent className="space-y-4">
        {error ? (
          <AlertBanner variant="error" title="Upload error">
            {error}
          </AlertBanner>
        ) : null}

        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragActive(true);
          }}
          onDragLeave={() => setDragActive(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragActive(false);
            const dropped = e.dataTransfer.files?.[0] ?? null;
            handleSelectFile(dropped);
          }}
          className={`flex flex-col items-center justify-center rounded-md border-2 border-dashed px-6 py-8 text-center transition-colors ${
            dragActive
              ? "border-primary bg-blue-50/40"
              : "border-slate-300 bg-slate-50/60"
          }`}
        >
          <FileSpreadsheet className="h-8 w-8 text-slate-500" />
          <p className="mt-2 text-sm font-medium text-slate-900">
            {selectedFile
              ? `${selectedFile.name} (${(selectedFile.size / 1024).toFixed(1)} KB)`
              : "Drag and drop your .csv or .xlsx inventory sheet here"}
          </p>
          <p className="mt-1 text-xs text-slate-500">
            Supports UTF-8 / Windows-1252 CSV and Excel (.xlsx) workbooks with automatic header detection.
          </p>

          <input
            ref={inputRef}
            type="file"
            accept=".csv,.xlsx"
            aria-label="Choose inventory spreadsheet"
            className="hidden"
            onChange={(e) => handleSelectFile(e.target.files?.[0] ?? null)}
          />
          <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => inputRef.current?.click()}
              disabled={uploading}
            >
              Browse File
            </Button>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 sm:items-end">
          <FormField
            id="import-qty-mode"
            label="Quantity Update Mode"
            hint="Choose how uploaded quantities apply when a part+condition already exists in your stock."
          >
            <Select
              id="import-qty-mode"
              value={quantityMode}
              onChange={(e) => setQuantityMode(e.target.value as ImportQuantityMode)}
              disabled={uploading}
              options={[
                {
                  value: "REPLACE",
                  label: "Replace Available Qty (Catalog Snapshot — Safe Reserved Check)",
                },
                {
                  value: "INCREMENT",
                  label: "Add to Existing Available Qty (Restock Batch)",
                },
              ]}
            />
          </FormField>

          <div className="flex sm:justify-end">
            <Button
              type="button"
              onClick={handleUpload}
              disabled={!selectedFile || uploading}
              className="w-full sm:w-auto"
            >
              {uploading ? (
                <>
                  <Spinner className="h-4 w-4 text-white" />
                  Parsing &amp; Staging...
                </>
              ) : (
                <>
                  <Upload className="h-4 w-4" />
                  Upload &amp; Parse File
                </>
              )}
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
