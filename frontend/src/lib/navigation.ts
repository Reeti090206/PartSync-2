import type { LucideIcon } from "lucide-react";
import {
  Boxes,
  Building2,
  ClipboardList,
  FileSpreadsheet,
  LayoutDashboard,
  Search,
  ShieldCheck,
  Truck,
} from "lucide-react";
import type { OrgType, UserProfile } from "@/types/api";

export interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
  section: "Overview" | "Operations" | "Governance";
  disabled?: boolean;
  badgeText?: string;
}

export function getNavigationItems(user: UserProfile | null): NavItem[] {
  if (!user) return [];

  const isNetworkAdmin = user.role === "NETWORK_ADMIN";
  const orgType: OrgType | undefined = user.organization?.org_type;

  const items: NavItem[] = [
    {
      href: "/dashboard",
      label: "Dashboard",
      icon: LayoutDashboard,
      section: "Overview",
    },
  ];

  if (!isNetworkAdmin && orgType !== "ADMIN") {
    if (orgType === "FACTORY") {
      items.push(
        {
          href: "/search",
          label: "Parts Search",
          icon: Search,
          section: "Operations",
          disabled: true,
          badgeText: "Phase 4+",
        },
        {
          href: "/requests",
          label: "Part Requests",
          icon: ClipboardList,
          section: "Operations",
          disabled: true,
          badgeText: "Phase 4+",
        },
        {
          href: "/inventory",
          label: "My Inventory",
          icon: Boxes,
          section: "Operations",
          disabled: true,
          badgeText: "Phase 4+",
        },
        {
          href: "/inventory/import",
          label: "Import Stock",
          icon: FileSpreadsheet,
          section: "Operations",
          disabled: true,
          badgeText: "Phase 4+",
        },
        {
          href: "/reservations",
          label: "Reservations",
          icon: Truck,
          section: "Operations",
          disabled: true,
          badgeText: "Phase 4+",
        }
      );
    } else {
      // Supplier / Dealer or Repair Shop
      items.push(
        {
          href: "/inventory",
          label: "My Inventory",
          icon: Boxes,
          section: "Operations",
          disabled: true,
          badgeText: "Phase 4+",
        },
        {
          href: "/inventory/import",
          label: "Import Stock",
          icon: FileSpreadsheet,
          section: "Operations",
          disabled: true,
          badgeText: "Phase 4+",
        },
        {
          href: "/requests",
          label: "Incoming Requests",
          icon: ClipboardList,
          section: "Operations",
          disabled: true,
          badgeText: "Phase 4+",
        },
        {
          href: "/reservations",
          label: "Reservations",
          icon: Truck,
          section: "Operations",
          disabled: true,
          badgeText: "Phase 4+",
        },
        {
          href: "/search",
          label: "Parts Search",
          icon: Search,
          section: "Operations",
          disabled: true,
          badgeText: "Phase 4+",
        }
      );
    }
  }

  items.push({
    href: "/organization",
    label: "Organization Profile",
    icon: Building2,
    section: "Governance",
  });

  if (isNetworkAdmin) {
    items.push({
      href: "/admin",
      label: "Network Admin",
      icon: ShieldCheck,
      section: "Governance",
    });
  }

  return items;
}
