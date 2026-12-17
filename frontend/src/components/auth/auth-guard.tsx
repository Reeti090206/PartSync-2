"use client";

import * as React from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useAuth } from "@/components/auth/auth-provider";
import { Button } from "@/components/ui/button";
import { ErrorState, LoadingState } from "@/components/ui/states";
import type { OrgType, UserRole } from "@/types/api";

export interface AuthGuardProps {
  children: React.ReactNode;
  allowedRoles?: UserRole[];
  allowedOrgTypes?: OrgType[];
}

export function AuthGuard({
  children,
  allowedRoles,
  allowedOrgTypes,
}: AuthGuardProps) {
  const router = useRouter();
  const pathname = usePathname();
  const { user, isInitialized, isAuthenticated } = useAuth();

  React.useEffect(() => {
    if (!isInitialized) return;
    if (!isAuthenticated) {
      const nextParam =
        pathname && pathname !== "/" ? `?next=${encodeURIComponent(pathname)}` : "";
      router.replace(`/login${nextParam}`);
    }
  }, [isInitialized, isAuthenticated, pathname, router]);

  if (!isInitialized) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 p-6">
        <LoadingState
          title="Verifying session"
          description="Validating your PartSync authentication token..."
          className="w-full max-w-sm"
        />
      </div>
    );
  }

  if (!isAuthenticated || !user) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 p-6">
        <LoadingState
          title="Redirecting to sign in"
          description="Authentication is required to access this workspace."
          className="w-full max-w-sm"
        />
      </div>
    );
  }

  if (allowedRoles && !allowedRoles.includes(user.role)) {
    return (
      <ErrorState
        title="Access restricted"
        message="Your current account role does not have permission to view this page."
        code="INSUFFICIENT_PERMISSIONS"
        action={
          <Link href="/dashboard">
            <Button variant="outline" size="sm">
              Return to Dashboard
            </Button>
          </Link>
        }
      />
    );
  }

  if (
    allowedOrgTypes &&
    (!user.organization || !allowedOrgTypes.includes(user.organization.org_type))
  ) {
    return (
      <ErrorState
        title="Organization access restricted"
        message="This section is not available for your organization type."
        code="ORG_TYPE_RESTRICTED"
        action={
          <Link href="/dashboard">
            <Button variant="outline" size="sm">
              Return to Dashboard
            </Button>
          </Link>
        }
      />
    );
  }

  return <>{children}</>;
}

export function GuestGuard({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const { isInitialized, isAuthenticated } = useAuth();

  React.useEffect(() => {
    if (isInitialized && isAuthenticated) {
      router.replace("/dashboard");
    }
  }, [isInitialized, isAuthenticated, router]);

  if (!isInitialized) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 p-6">
        <LoadingState
          title="Loading PartSync"
          description="Checking existing session..."
          className="w-full max-w-sm"
        />
      </div>
    );
  }

  if (isAuthenticated) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 p-6">
        <LoadingState
          title="Already signed in"
          description="Redirecting to your dashboard..."
          className="w-full max-w-sm"
        />
      </div>
    );
  }

  return <>{children}</>;
}
