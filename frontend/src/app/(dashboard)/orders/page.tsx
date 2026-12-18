"use client";

import * as React from "react";
import Link from "next/link";
import { PackageCheck } from "lucide-react";
import { useAuth } from "@/components/auth/auth-provider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import type { PurchaseOrderListResponse, PurchaseOrderStatus } from "@/types/api";

function poBadgeVariant(
  status: PurchaseOrderStatus
): "info" | "success" | "warning" | "destructive" | "secondary" {
  if (status === "COMPLETED" || status === "DELIVERED") return "success";
  if (status === "CANCELLED" || status === "REJECTED") return "destructive";
  if (status === "DRAFT") return "warning";
  return "info";
}

export default function PurchaseOrdersPage() {
  const { user } = useAuth();
  const [roleView, setRoleView] = React.useState<"all" | "buyer" | "supplier">("all");
  const [statusFilter, setStatusFilter] = React.useState("");
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [data, setData] = React.useState<PurchaseOrderListResponse | null>(null);

  const loadOrders = React.useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.purchaseOrders.list({
        role_view: roleView,
        status: (statusFilter || undefined) as PurchaseOrderStatus | undefined,
        page: 1,
        page_size: 40,
      });
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load purchase orders.");
    } finally {
      setLoading(false);
    }
  }, [roleView, statusFilter]);

  React.useEffect(() => {
    void loadOrders();
  }, [loadOrders]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Purchase Orders</h1>
          <p className="text-sm text-slate-500 mt-1">
            Track formal buyer orders, supplier fulfillment updates, shipping references, and delivery completion.
          </p>
        </div>
        <Link href="/rfqs">
          <Button variant="outline">Back to RFQs & Quotes</Button>
        </Link>
      </div>

      <Card>
        <CardContent className="pt-6 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            {(["all", "buyer", "supplier"] as const).map((rv) => (
              <Button
                key={rv}
                size="sm"
                variant={roleView === rv ? "default" : "outline"}
                onClick={() => setRoleView(rv)}
              >
                {rv === "all" ? "All Orders" : rv === "buyer" ? "Buyer Orders" : "Supplier Fulfillment"}
              </Button>
            ))}
          </div>
          <div className="w-52">
            <Select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              options={[
                { value: "", label: "All Statuses" },
                { value: "DRAFT", label: "DRAFT" },
                { value: "SUBMITTED", label: "SUBMITTED" },
                { value: "ACKNOWLEDGED", label: "ACKNOWLEDGED" },
                { value: "PROCESSING", label: "PROCESSING" },
                { value: "SHIPPED", label: "SHIPPED" },
                { value: "DELIVERED", label: "DELIVERED" },
                { value: "COMPLETED", label: "COMPLETED" },
                { value: "CANCELLED", label: "CANCELLED" },
                { value: "REJECTED", label: "REJECTED" },
              ]}
            />
          </div>
        </CardContent>
      </Card>

      {error ? (
        <ErrorState message={error} onRetry={() => void loadOrders()} />
      ) : loading && !data ? (
        <LoadingState title="Loading purchase orders..." />
      ) : data && data.items.length === 0 ? (
        <EmptyState
          title="No purchase orders yet"
          description="Select a winning quotation in an RFQ to issue your first Purchase Order."
        />
      ) : data ? (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>PO #</TableHead>
              <TableHead>Part</TableHead>
              <TableHead>Counterparty</TableHead>
              <TableHead>Qty</TableHead>
              <TableHead>Total</TableHead>
              <TableHead>Status</TableHead>
              <TableHead className="text-right">Action</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.items.map((po) => {
              const isBuyer = po.buyer_organization_id === user?.organization_id;
              return (
                <TableRow key={po.id}>
                  <TableCell className="font-mono text-xs font-medium">{po.order_number}</TableCell>
                  <TableCell>
                    <p className="font-medium text-slate-900">{po.part_name_snapshot}</p>
                    {po.part_number_snapshot ? (
                      <p className="text-xs text-slate-500">PN: {po.part_number_snapshot}</p>
                    ) : null}
                  </TableCell>
                  <TableCell className="text-xs">
                    <Badge variant="outline" className="mr-1.5">
                      {isBuyer ? "To Supplier" : "From Buyer"}
                    </Badge>
                    {isBuyer ? po.supplier_organization_name : po.buyer_organization_name}
                  </TableCell>
                  <TableCell>
                    {po.quantity} {po.unit}
                  </TableCell>
                  <TableCell className="font-medium">
                    {po.currency} {po.total_amount}
                  </TableCell>
                  <TableCell>
                    <Badge variant={poBadgeVariant(po.status)}>{po.status}</Badge>
                  </TableCell>
                  <TableCell className="text-right">
                    <Link href={`/orders/${po.id}`}>
                      <Button variant="outline" size="sm">
                        <PackageCheck className="h-3.5 w-3.5 mr-1" /> Track
                      </Button>
                    </Link>
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      ) : null}
    </div>
  );
}
