# PartSync — UI/UX & Pages Specification

## 1. Design System & Visual Direction

- **Style:** Clean, minimal, professional industrial SaaS interface.
- **Palette:** Light neutral canvas (`#F8FAFC` / `slate-50`), crisp white cards (`#FFFFFF`) with subtle `1px` borders (`#E2E8F0` / `slate-200`), high-contrast slate typography (`#0F172A`), and restrained status accents (emerald for verified/exact match, amber for pending/potential alternative, red for critical urgency/incompatible, slate-blue primary action).
- **Strict Prohibitions:**
  - No unnecessary gradients.
  - No glassmorphism / backdrop blur effects.
  - No decorative AI-style animations, sparkles, or glowing effects.
- **Core UI Libraries:** Tailwind CSS, `shadcn/ui` (Tables, Cards, Badges, Dialogs, Tabs, Forms), `Leaflet` (interactive supplier map), `Recharts` (clean bar/area KPI charts).

---

## 2. Page Inventory & Ownership

| Route | Page Name | Owner | Primary Purpose |
|---|---|---|---|
| `/login` | Sign In | Dev 1 | Email + password login, redirects to `/dashboard`. |
| `/register` | Organization Registration | Dev 1 | Register Factory / Supplier / Repair Shop with coordinates & initial admin user. |
| `/dashboard` | Network & Org Dashboard | Dev 1 | Role-aware KPI cards, stock freshness & category breakdown (Recharts), recent activity. |
| `/search` | Spare Parts Discovery | Dev 3 | Hybrid search bar, attribute/distance filters, results table, Leaflet map, compatibility diff modal. |
| `/inventory` | My Inventory | Dev 2 | Searchable/filterable stock table, add/edit stock, freshness verification button. |
| `/inventory/import` | Excel / CSV Import | Dev 2 | Drag-and-drop `.xlsx`/`.csv` upload, column mapping preview, normalization summary & error report. |
| `/parts/[id]` | Canonical Part Detail | Dev 2 / 3 | Canonical specs, known aliases, and network-wide availability summary. |
| `/requests` | Procurement Requests | Dev 4 | Tabs for "My Requests" and "Network Open Requests", create urgent request modal. |
| `/requests/[id]` | Request & Offers Detail | Dev 4 | Compare incoming supplier offers (qty, price, distance, lead time), accept offer & reserve stock. |
| `/reservations` | Reservations & Ledger | Dev 4 | Active/completed/released reservations, complete or release actions, transaction audit log. |
| `/organization` | Organization Profile | Dev 1 | View verification status, update address, coordinates, and contact details. |
| `/admin` | Network Admin Console | Dev 1 | Pending organization verification queue, approve/reject/suspend with reason, verification logs. |

---

## 3. Key Page Specifications

### 3.1 `/search` — Spare Parts Discovery (Core Demo Flow)
- **Top Search Bar:** Input for part number or description (e.g., `6205-2RS`), category dropdown, max distance slider/select (`25 km`, `50 km`, `100 km`, `250 km`), `In Stock Only` toggle, `Include Potential Alternatives` toggle.
- **Split Workspace (Desktop):**
  - **Left/Top Results Table:** Columns for Canonical Part #, Uploaded Description, Organization (with Verified badge + Synthetic badge if `is_synthetic`), Condition, Free Qty, Unit Price, Distance (`km`), Freshness (`hours/days ago`), Compatibility Badge, and Actions (`Compare Specs`, `Request Part`).
  - **Right/Bottom Leaflet Map:** Plots the requesting organization's pin (distinct marker) and each matching supplier/factory pin with popup showing org name, free qty, unit price, and distance.
- **Compatibility Badges & Safety Rule:**
  - `EXACT_MATCH`: Emerald badge.
  - `POTENTIAL_ALTERNATIVE` (e.g., `6205-ZZ` when searching `6205-2RS`): Amber badge labeled **"Potential Alternative — Engineering Validation Required"**. Clicking `Compare Specs` opens a side-by-side attribute diff table highlighting matching (`25x52x15 mm`) vs. conflicting (`seal_type: 2RS vs ZZ`) specs.

### 3.2 `/inventory/import` — Excel / CSV Import Wizard
- **Step 1:** File upload (`.xlsx`, `.csv`) with downloadable sample template.
- **Step 2:** Detected columns preview & mapping (`part_number`, `description`, `quantity`, `unit_price`, `condition`, `warehouse_location`).
- **Step 3:** Import results card showing `Total Rows`, `Imported`, `New Canonical Parts Created`, `Failed Rows`, and an expandable row-level error table.

### 3.3 `/requests/[id]` — Offer Comparison & Stock Reservation
- **Request Summary Card:** Requested part, quantity needed vs. fulfilled progress bar, urgency badge (`CRITICAL`), `max_distance_km`.
- **Offers Comparison Table:** Lists supplier org, distance (`km`), offered qty, unit price, lead time (`hours`), alternative warning flag (if `is_alternative = true`), and **Accept & Reserve** button.
- **Confirmation Dialog:** Shows exact quantity to be reserved and total price before calling `POST /api/v1/offers/{offer_id}/accept`.

### 3.4 `/dashboard` — Role-Aware Overview
- **KPI Row:** Total SKUs, Total Units Available, Fresh Stock %, Open Requests, Active Reservations.
- **Charts (Recharts):** Simple bar chart of inventory by category and/or request fulfillment status.
- **Synthetic Data Banner:** Whenever the logged-in organization or displayed records have `is_synthetic = true`, display a subtle neutral banner: `"Demo Mode: Viewing synthetic organizations and inventory data."`
