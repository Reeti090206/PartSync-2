import { Badge } from "@/components/ui/badge";
import type {
  DeliveryExceptionStatus,
  FulfilmentStatus,
  ShipmentStatus,
} from "@/types/api";

export function shipmentStatusVariant(
  status: ShipmentStatus
): "default" | "info" | "success" | "warning" | "destructive" | "outline" | "secondary" {
  switch (status) {
    case "DELIVERED":
      return "success";
    case "DISPATCHED":
    case "PICKED_UP":
    case "IN_TRANSIT":
    case "OUT_FOR_DELIVERY":
      return "info";
    case "DELAYED":
    case "READY_FOR_DISPATCH":
      return "warning";
    case "DELIVERY_FAILED":
    case "LOST":
    case "CANCELLED":
    case "RETURNED":
      return "destructive";
    case "CREATED":
    default:
      return "secondary";
  }
}

export function ShipmentStatusBadge({ status }: { status: ShipmentStatus }) {
  return (
    <Badge variant={shipmentStatusVariant(status)}>
      {status.replace(/_/g, " ")}
    </Badge>
  );
}

export function FulfilmentStatusBadge({ status }: { status: FulfilmentStatus }) {
  const variant: "default" | "info" | "success" | "warning" | "destructive" | "outline" | "secondary" =
    status === "FULFILLED"
      ? "success"
      : status === "CANCELLED"
        ? "destructive"
        : status === "UNFULFILLED"
          ? "secondary"
          : "info";
  return <Badge variant={variant}>{status.replace(/_/g, " ")}</Badge>;
}

export function ExceptionStatusBadge({ status }: { status: DeliveryExceptionStatus }) {
  const variant: "default" | "info" | "success" | "warning" | "destructive" | "outline" | "secondary" =
    status === "RESOLVED" || status === "CLOSED"
      ? "success"
      : status === "UNDER_REVIEW"
        ? "info"
        : status === "ESCALATED"
          ? "destructive"
          : "warning";
  return <Badge variant={variant}>{status.replace(/_/g, " ")}</Badge>;
}

export function ExceptionSeverityBadge({ severity }: { severity: string }) {
  const variant: "default" | "info" | "success" | "warning" | "destructive" | "outline" | "secondary" =
    severity === "CRITICAL" || severity === "HIGH"
      ? "destructive"
      : severity === "MEDIUM"
        ? "warning"
        : "secondary";
  return <Badge variant={variant}>{severity}</Badge>;
}
