import * as React from "react";
import { AlertCircle, AlertTriangle, CheckCircle2, Inbox, Info, Loader2, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export function Spinner({ className }: { className?: string }) {
  return (
    <Loader2
      className={cn("h-5 w-5 animate-spin text-primary", className)}
      aria-hidden="true"
    />
  );
}

export function Skeleton({ className }: { className?: string }) {
  return (
    <div
      className={cn("rounded-md bg-slate-200/70", className)}
      aria-hidden="true"
    />
  );
}

export interface LoadingStateProps {
  title?: string;
  description?: string;
  className?: string;
}

export function LoadingState({
  title = "Loading...",
  description = "Fetching data from PartSync.",
  className,
}: LoadingStateProps) {
  return (
    <div
      role="status"
      aria-live="polite"
      className={cn(
        "flex flex-col items-center justify-center rounded-lg border border-slate-200 bg-white px-6 py-12 text-center",
        className
      )}
    >
      <Spinner className="h-6 w-6" />
      <p className="mt-3 text-sm font-medium text-slate-900">{title}</p>
      {description ? (
        <p className="mt-1 text-xs text-slate-500">{description}</p>
      ) : null}
    </div>
  );
}

export interface EmptyStateProps {
  icon?: React.ReactNode;
  title: string;
  description?: string;
  action?: React.ReactNode;
  className?: string;
}

export function EmptyState({
  icon,
  title,
  description,
  action,
  className,
}: EmptyStateProps) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center rounded-lg border border-dashed border-slate-300 bg-white px-6 py-10 text-center",
        className
      )}
    >
      <div className="flex h-10 w-10 items-center justify-center rounded-full bg-slate-100 text-slate-500">
        {icon ?? <Inbox className="h-5 w-5" aria-hidden="true" />}
      </div>
      <h3 className="mt-3 text-sm font-semibold text-slate-900">{title}</h3>
      {description ? (
        <p className="mt-1 max-w-sm text-xs text-slate-500">{description}</p>
      ) : null}
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}

export interface ErrorStateProps {
  title?: string;
  message: string;
  code?: string;
  onRetry?: () => void;
  action?: React.ReactNode;
  className?: string;
}

export function ErrorState({
  title = "Something went wrong",
  message,
  code,
  onRetry,
  action,
  className,
}: ErrorStateProps) {
  return (
    <div
      role="alert"
      className={cn(
        "flex flex-col items-center justify-center rounded-lg border border-red-200 bg-red-50/70 px-6 py-8 text-center",
        className
      )}
    >
      <div className="flex h-10 w-10 items-center justify-center rounded-full bg-red-100 text-red-600">
        <AlertCircle className="h-5 w-5" aria-hidden="true" />
      </div>
      <h3 className="mt-3 text-sm font-semibold text-red-900">{title}</h3>
      <p className="mt-1 max-w-md text-xs text-red-700">{message}</p>
      {code ? (
        <p className="mt-1.5 font-mono text-[11px] text-red-600">Code: {code}</p>
      ) : null}
      {onRetry || action ? (
        <div className="mt-4 flex items-center gap-2">
          {onRetry ? (
            <Button variant="outline" size="sm" onClick={onRetry}>
              <RefreshCw className="h-3.5 w-3.5" />
              Try again
            </Button>
          ) : null}
          {action}
        </div>
      ) : null}
    </div>
  );
}

export interface AlertBannerProps {
  variant?: "info" | "warning" | "error" | "success";
  title?: string;
  children: React.ReactNode;
  className?: string;
}

const ALERT_STYLES = {
  info: {
    container: "border-blue-200 bg-blue-50 text-blue-900",
    icon: <Info className="h-4 w-4 shrink-0 text-blue-700" aria-hidden="true" />,
  },
  warning: {
    container: "border-amber-200 bg-amber-50 text-amber-900",
    icon: <AlertTriangle className="h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />,
  },
  error: {
    container: "border-red-200 bg-red-50 text-red-900",
    icon: <AlertCircle className="h-4 w-4 shrink-0 text-red-700" aria-hidden="true" />,
  },
  success: {
    container: "border-emerald-200 bg-emerald-50 text-emerald-900",
    icon: <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" />,
  },
};

export function AlertBanner({
  variant = "info",
  title,
  children,
  className,
}: AlertBannerProps) {
  const style = ALERT_STYLES[variant];
  return (
    <div
      role={variant === "error" ? "alert" : "status"}
      className={cn(
        "flex items-start gap-3 rounded-md border px-4 py-3 text-sm",
        style.container,
        className
      )}
    >
      <div className="mt-0.5">{style.icon}</div>
      <div className="flex-1 text-xs sm:text-sm leading-relaxed">
        {title ? <p className="font-semibold mb-0.5">{title}</p> : null}
        <div>{children}</div>
      </div>
    </div>
  );
}
