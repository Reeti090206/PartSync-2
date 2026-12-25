import type { LucideIcon } from "lucide-react";
import {
  Building2,
  ClipboardList,
  EyeOff,
  Factory,
  FileSpreadsheet,
  LayoutDashboard,
  PackageCheck,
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
          label: "Parts & Stock Search",
          icon: Search,
          section: "Operations",
        },
        {
          href: "/blind-discovery",
          label: "Blind Discovery",
          icon: EyeOff,
          section: "Operations",
        },
        {
          href: "/suppliers",
          label: "Verified Suppliers",
          icon: Factory,
          section: "Operations",
        },
        {
          href: "/rfqs",
          label: "RFQs & Quotations",
          icon: ClipboardList,
          section: "Operations",
        },
        {
          href: "/orders",
          label: "Purchase Orders",
          icon: PackageCheck,
          section: "Operations",
        },
        {
          href: "/shipments",
          label: "Incoming Shipments",
          icon: Truck,
          section: "Operations",
        },
        {
          href: "/inventory/import",
          label: "Import Stock",
          icon: FileSpreadsheet,
          section: "Operations",
        }
      );
    } else {
      // Supplier / Dealer or Repair Shop
      items.push(
        {
          href: "/rfqs",
          label: "Incoming RFQs & Quotes",
          icon: ClipboardList,
          section: "Operations",
        },
        {
          href: "/orders",
          label: "Fulfillment Orders",
          icon: PackageCheck,
          section: "Operations",
        },
        {
          href: "/shipments",
          label: "Shipments & Dispatch",
          icon: Truck,
          section: "Operations",
        },
        {
          href: "/inventory/import",
          label: "Import Stock",
          icon: FileSpreadsheet,
          section: "Operations",
        },
        {
          href: "/search",
          label: "Network Stock Search",
          icon: Search,
          section: "Operations",
        },
        {
          href: "/blind-discovery",
          label: "Blind Discovery",
          icon: EyeOff,
          section: "Operations",
        },
        {
          href: "/suppliers",
          label: "Supplier Directory",
          icon: Factory,
          section: "Operations",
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
