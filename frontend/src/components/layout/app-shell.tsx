"use client";

import * as React from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Bell,
  Building2,
  ChevronDown,
  LayoutDashboard,
  LogOut,
  Menu,
  ShieldCheck,
  X,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { EmptyState } from "@/components/ui/states";
import {
  formatOrgType,
  formatUserRole,
  getVerificationBadgeVariant,
} from "@/lib/auth";
import { getNavigationItems, type NavItem } from "@/lib/navigation";
import { cn } from "@/lib/utils";
import type { UserProfile } from "@/types/api";

function getInitials(name: string | undefined): string {
  if (!name) return "PS";
  const parts = name.trim().split(/\s+/);
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

function SidebarNav({
  items,
  pathname,
  onNavigate,
}: {
  items: NavItem[];
  pathname: string;
  onNavigate?: () => void;
}) {
  const sections: Array<NavItem["section"]> = [
    "Overview",
    "Operations",
    "Governance",
  ];

  return (
    <nav className="flex-1 overflow-y-auto px-3 py-4 space-y-5" aria-label="Main navigation">
      {sections.map((section) => {
        const sectionItems = items.filter((item) => item.section === section);
        if (sectionItems.length === 0) return null;

        return (
          <div key={section}>
            <p className="px-3 mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              {section}
            </p>
            <div className="space-y-1">
              {sectionItems.map((item) => {
                const Icon = item.icon;
                const active =
                  pathname === item.href ||
                  (item.href !== "/dashboard" && pathname.startsWith(`${item.href}/`));

                if (item.disabled) {
                  return (
                    <div
                      key={item.href}
                      title="Scheduled for upcoming phases"
                      className="flex items-center justify-between rounded-md px-3 py-2 text-sm text-slate-400 cursor-not-allowed select-none"
                    >
                      <span className="flex items-center gap-2.5 truncate">
                        <Icon className="h-4 w-4 shrink-0" />
                        <span className="truncate">{item.label}</span>
                      </span>
                      <span className="ml-2 shrink-0 rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">
                        {item.badgeText ?? "Soon"}
                      </span>
                    </div>
                  );
                }

                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={onNavigate}
                    className={cn(
                      "flex items-center justify-between rounded-md px-3 py-2 text-sm font-medium transition-colors",
                      active
                        ? "bg-primary text-primary-foreground"
                        : "text-slate-700 hover:bg-slate-100 hover:text-slate-900"
                    )}
                  >
                    <span className="flex items-center gap-2.5 truncate">
                      <Icon className="h-4 w-4 shrink-0" />
                      <span className="truncate">{item.label}</span>
                    </span>
                  </Link>
                );
              })}
            </div>
          </div>
        );
      })}
    </nav>
  );
}

export interface AppShellProps {
  children: React.ReactNode;
  user?: UserProfile | null;
  onLogout?: () => void;
}

export function AppShell({ children, user = null, onLogout }: AppShellProps) {
  const pathname = usePathname();
  const router = useRouter();
  const [mobileOpen, setMobileOpen] = React.useState(false);

  const navItems = React.useMemo(() => {
    if (!user) {
      return [
        {
          href: "/dashboard",
          label: "Dashboard",
          icon: LayoutDashboard,
          section: "Overview" as const,
        },
      ];
    }
    return getNavigationItems(user);
  }, [user]);

  React.useEffect(() => {
    setMobileOpen(false);
  }, [pathname]);

  React.useEffect(() => {
    if (!mobileOpen) return;
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setMobileOpen(false);
      }
    };
    document.addEventListener("keydown", handleEscape);
    return () => document.removeEventListener("keydown", handleEscape);
  }, [mobileOpen]);

  const org = user?.organization;
  const orgTypeLabel = formatOrgType(org?.org_type);
  const roleLabel = formatUserRole(user?.role);

  return (
    <div className="min-h-screen flex bg-slate-50 text-slate-900">
      {/* Desktop Sidebar */}
      <aside className="hidden md:flex md:w-64 md:shrink-0 md:flex-col border-r border-slate-200 bg-white">
        <div className="h-14 px-5 flex items-center justify-between border-b border-slate-200">
          <Link href="/dashboard" className="flex items-center gap-2">
            <span className="flex h-7 w-7 items-center justify-center rounded-md bg-primary text-xs font-bold text-white">
              PS
            </span>
            <span className="text-base font-semibold tracking-tight text-slate-900">
              PartSync
            </span>
          </Link>
          <Badge variant="info" className="text-[10px]">
            Network
          </Badge>
        </div>

        <SidebarNav items={navItems} pathname={pathname} />

        <div className="p-4 border-t border-slate-200 bg-slate-50/70">
          <p className="text-xs font-medium text-slate-700 truncate">
            {org?.name ?? "PartSync Network"}
          </p>
          <p className="text-[11px] text-slate-500 mt-0.5">
            {orgTypeLabel} &bull; {roleLabel}
          </p>
        </div>
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen ? (
        <div className="fixed inset-0 z-50 flex md:hidden" role="dialog" aria-modal="true">
          <div
            className="fixed inset-0 bg-slate-900/45"
            onClick={() => setMobileOpen(false)}
            aria-hidden="true"
          />
          <aside className="relative z-10 flex w-72 max-w-[85vw] flex-col border-r border-slate-200 bg-white shadow-xl">
            <div className="h-14 px-4 flex items-center justify-between border-b border-slate-200">
              <Link
                href="/dashboard"
                onClick={() => setMobileOpen(false)}
                className="flex items-center gap-2"
              >
                <span className="flex h-7 w-7 items-center justify-center rounded-md bg-primary text-xs font-bold text-white">
                  PS
                </span>
                <span className="text-base font-semibold tracking-tight text-slate-900">
                  PartSync
                </span>
              </Link>
              <Button
                variant="ghost"
                size="icon"
                onClick={() => setMobileOpen(false)}
                aria-label="Close navigation menu"
              >
                <X className="h-4 w-4" />
              </Button>
            </div>

            <SidebarNav
              items={navItems}
              pathname={pathname}
              onNavigate={() => setMobileOpen(false)}
            />

            <div className="p-4 border-t border-slate-200 bg-slate-50">
              <p className="text-xs font-medium text-slate-700 truncate">
                {org?.name ?? "PartSync Network"}
              </p>
              <p className="text-[11px] text-slate-500 mt-0.5">
                {orgTypeLabel} &bull; {roleLabel}
              </p>
            </div>
          </aside>
        </div>
      ) : null}

      {/* Main Column */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="sticky top-0 z-30 h-14 border-b border-slate-200 bg-white px-4 sm:px-6 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <Button
              variant="outline"
              size="icon"
              className="md:hidden shrink-0"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation menu"
            >
              <Menu className="h-4 w-4" />
            </Button>

            <div className="flex items-center gap-2 min-w-0">
              <span className="text-sm font-semibold text-slate-900 truncate">
                {org?.name ?? "PartSync Workspace"}
              </span>
              {org ? (
                <>
                  <Badge variant="outline" className="hidden sm:inline-flex">
                    {orgTypeLabel}
                  </Badge>
                  <Badge variant={getVerificationBadgeVariant(org.verification_status)}>
                    {org.verification_status}
                  </Badge>
                </>
              ) : null}
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {/* Notification Placeholder */}
            <DropdownMenu>
              <DropdownMenuTrigger
                aria-label="Notifications"
                className="relative flex h-9 w-9 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-600 hover:bg-slate-50 hover:text-slate-900"
              >
                <Bell className="h-4 w-4" />
              </DropdownMenuTrigger>
              <DropdownMenuContent align="right" className="w-80 p-3">
                <div className="flex items-center justify-between pb-2 mb-2 border-b border-slate-200">
                  <span className="text-xs font-semibold text-slate-900">
                    Notifications
                  </span>
                  <Badge variant="secondary">Placeholder</Badge>
                </div>
                <EmptyState
                  title="No notifications yet"
                  description="Procurement requests, supplier offers, and verification alerts will appear here in upcoming phases."
                  className="border-0 py-6 px-2"
                />
              </DropdownMenuContent>
            </DropdownMenu>

            {/* User Profile Menu */}
            <DropdownMenu>
              <DropdownMenuTrigger className="flex items-center gap-2.5 rounded-md border border-slate-200 bg-white px-2.5 py-1.5 hover:bg-slate-50">
                <span className="flex h-6 w-6 items-center justify-center rounded bg-slate-900 text-[11px] font-semibold text-white">
                  {getInitials(user?.full_name)}
                </span>
                <span className="hidden sm:flex flex-col items-start text-left leading-tight">
                  <span className="text-xs font-medium text-slate-900 max-w-[140px] truncate">
                    {user?.full_name ?? "Account"}
                  </span>
                  <span className="text-[10px] text-slate-500">
                    {roleLabel}
                  </span>
                </span>
                <ChevronDown className="h-3.5 w-3.5 text-slate-500" />
              </DropdownMenuTrigger>

              <DropdownMenuContent align="right" className="w-64">
                <DropdownMenuLabel>
                  <p className="text-xs font-semibold text-slate-900 truncate">
                    {user?.full_name}
                  </p>
                  <p className="text-[11px] text-slate-500 truncate mt-0.5">
                    {user?.email}
                  </p>
                  <div className="mt-2 flex flex-wrap items-center gap-1.5">
                    <Badge variant="info">{orgTypeLabel}</Badge>
                    <Badge variant="outline">{roleLabel}</Badge>
                  </div>
                </DropdownMenuLabel>

                <DropdownMenuSeparator />

                <DropdownMenuItem onClick={() => router.push("/dashboard")}>
                  <LayoutDashboard className="h-4 w-4 text-slate-500" />
                  Dashboard
                </DropdownMenuItem>
                <DropdownMenuItem onClick={() => router.push("/organization")}>
                  <Building2 className="h-4 w-4 text-slate-500" />
                  Organization Profile
                </DropdownMenuItem>
                {user?.role === "NETWORK_ADMIN" ? (
                  <DropdownMenuItem onClick={() => router.push("/admin")}>
                    <ShieldCheck className="h-4 w-4 text-slate-500" />
                    Network Admin Console
                  </DropdownMenuItem>
                ) : null}

                <DropdownMenuSeparator />

                <DropdownMenuItem destructive onClick={() => onLogout?.()}>
                  <LogOut className="h-4 w-4" />
                  Sign out
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-6">
          <div className="mx-auto w-full max-w-6xl">{children}</div>
        </main>
      </div>
    </div>
  );
}
