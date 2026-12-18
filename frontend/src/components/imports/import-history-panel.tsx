"use client";

import * as React from "react";
import { Eye, RefreshCw } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import type { ImportJobSummary, ImportWorkflowStatus } from "@/types/api";

function getWorkflowBadge(status: ImportWorkflowStatus) {
  switch (status) {
    case "COMPLETED":
      return "success" as const;
    case "COMPLETED_WITH_ERRORS":
    case "PREVIEW_READY":
    case "APPROVED":
      return "warning" as const;
    case "FAILED":
    case "CANCELLED":
      return "destructive" as const;
    default:
      return "info" as const;
  }
}

export interface ImportHistoryPanelProps {
  refreshTrigger: number;
  selectedJobId: string | null;
  onSelectJob: (job: ImportJobSummary) => void;
}

export function ImportHistoryPanel({
  refreshTrigger,
  selectedJobId,
  onSelectJob,
}: ImportHistoryPanelProps) {
  const [jobs, setJobs] = React.useState<ImportJobSummary[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  const loadHistory = React.useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.imports.list({ page: 1, page_size: 20 });
      setJobs(res.items);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Failed to load inventory import history."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void loadHistory();
  }, [loadHistory, refreshTrigger]);

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <div>
          <CardTitle>Import History &amp; Audit Reports</CardTitle>
          <CardDescription>
            Organization-scoped spreadsheet uploads, statuses, and execution counts.
          </CardDescription>
        </div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => void loadHistory()}
          disabled={loading}
        >
          <RefreshCw className="h-4 w-4" />
          Refresh
        </Button>
      </CardHeader>

      <CardContent>
        {loading && jobs.length === 0 ? (
          <LoadingState title="Loading import jobs..." description="" />
        ) : error ? (
          <ErrorState
            title="Could not fetch import history"
            message={error}
            onRetry={() => void loadHistory()}
          />
        ) : jobs.length === 0 ? (
          <EmptyState
            title="No inventory imports yet"
            description="Upload your first CSV or Excel spreadsheet above to inspect normalized mappings and preview stock updates."
          />
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>File</TableHead>
                <TableHead>Workflow Status</TableHead>
                <TableHead>Rows (Imported / Failed)</TableHead>
                <TableHead>New Parts</TableHead>
                <TableHead>Uploaded</TableHead>
                <TableHead className="text-right">Action</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {jobs.map((job) => (
                <TableRow
                  key={job.id}
                  data-state={selectedJobId === job.id ? "selected" : undefined}
                >
                  <TableCell>
                    <p className="font-medium text-slate-900">{job.file_name}</p>
                    <p className="text-[11px] text-slate-500">
                      {job.file_type} &bull; {(job.file_size_bytes / 1024).toFixed(1)} KB
                    </p>
                  </TableCell>
                  <TableCell>
                    <Badge variant={getWorkflowBadge(job.workflow_status)}>
                      {job.workflow_status}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-xs text-slate-700">
                    Total {job.total_rows} &bull; Imported {job.imported_rows} &bull; Failed{" "}
                    {job.failed_rows}
                  </TableCell>
                  <TableCell className="text-xs text-slate-700">
                    {job.new_parts_created}
                  </TableCell>
                  <TableCell className="text-xs text-slate-500">
                    {new Date(job.created_at).toLocaleString()}
                  </TableCell>
                  <TableCell className="text-right">
                    <Button
                      type="button"
                      size="sm"
                      variant={selectedJobId === job.id ? "default" : "outline"}
                      onClick={() => onSelectJob(job)}
                    >
                      <Eye className="h-3.5 w-3.5" />
                      {selectedJobId === job.id ? "Viewing" : "Inspect"}
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}
