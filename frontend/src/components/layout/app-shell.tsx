"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Boxes,
  ClipboardList,
  LayoutDashboard,
  Search,
  ShieldCheck,
  Truck,
} from "lucide-react";
import { cn } from "@/lib/utils";

const NAV_ITEMS = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/search", label: "Parts Search", icon: Search, disabled: true },
  { href: "/inventory", label: "Inventory", icon: Boxes, disabled: true },
  { href: "/requests", label: "Requests", icon: ClipboardList, disabled: true },
  { href: "/reservations", label: "Reservations", icon: Truck, disabled: true },
  { href: "/admin", label: "Network Admin", icon: ShieldCheck, disabled: true },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();

  return (
    <div className="min-h-screen flex bg-slate-50 text-slate-900">
      <aside className="w-60 shrink-0 border-r border-slate-200 bg-white flex flex-col">
        <div className="h-14 px-5 flex items-center border-b border-slate-200">
          <span className="text-base font-semibold tracking-tight text-slate-900">
            PartSync
          </span>
          <span className="ml-2 rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-600">
            v0.1
          </span>
        </div>

        <nav className="flex-1 p-3 space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = pathname === item.href;
            if (item.disabled) {
              return (
                <div
                  key={item.href}
                  title="Available in upcoming phases"
                  className="flex items-center justify-between rounded-md px-3 py-2 text-sm text-slate-400 cursor-not-allowed"
                >
                  <span className="flex items-center gap-2.5">
                    <Icon className="h-4 w-4" />
                    {item.label}
                  </span>
                  <span className="text-[10px] uppercase tracking-wider">Soon</span>
                </div>
              );
            }
            return (
              <Link
                key={item.href}
                href={item.href}
                className={cn(
                  "flex items-center gap-2.5 rounded-md px-3 py-2 text-sm font-medium transition-colors",
                  active
                    ? "bg-slate-900 text-white"
                    : "text-slate-700 hover:bg-slate-100"
                )}
              >
                <Icon className="h-4 w-4" />
                {item.label}
              </Link>
            );
          })}
        </nav>

        <div className="p-4 border-t border-slate-200 text-xs text-slate-500">
          Industrial Spare Parts Intelligence Network
        </div>
      </aside>

      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-14 border-b border-slate-200 bg-white px-6 flex items-center justify-between">
          <div className="text-sm font-medium text-slate-600">
            Phase 1 — Platform Foundation
          </div>
          <div className="text-xs text-slate-500">
            Modular Monolith (FastAPI + Next.js + PostgreSQL)
          </div>
        </header>

        <main className="flex-1 p-6">{children}</main>
      </div>
    </div>
  );
}
