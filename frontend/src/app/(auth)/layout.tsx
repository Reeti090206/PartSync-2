import Link from "next/link";
import { GuestGuard } from "@/components/auth/auth-guard";

export default function AuthLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <GuestGuard>
      <div className="min-h-screen flex flex-col bg-slate-50 text-slate-900">
        <header className="h-14 border-b border-slate-200 bg-white px-6 flex items-center justify-between">
          <Link href="/login" className="flex items-center gap-2">
            <span className="flex h-7 w-7 items-center justify-center rounded-md bg-primary text-xs font-bold text-white">
              PS
            </span>
            <span className="text-base font-semibold tracking-tight text-slate-900">
              PartSync
            </span>
          </Link>
          <span className="text-xs text-slate-500 hidden sm:inline">
            Industrial Spare Parts Intelligence Network
          </span>
        </header>

        <main className="flex-1 flex items-center justify-center px-4 py-10">
          {children}
        </main>
      </div>
    </GuestGuard>
  );
}
