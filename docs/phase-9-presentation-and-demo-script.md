# PartSync — Hackathon Presentation Outline & Live Demo Script

**Phase:** 9.8 — Presentation Preparation  
**Scenario:** Nagpur Industrial Corridor (`6205-2RS` Bearing Shortage)

---

## Part A: Presentation Outline (9 Slides / Talking Points)

1. **The Industrial Spare-Parts Discovery Problem**
   - Unplanned machine downtime costs factories heavily when a critical bearing, seal, or motor fails and local storerooms are out of stock.
   - Meanwhile, nearby factories, dealers, and repair shops often hold the exact spare part unused in their warehouses.

2. **Why Existing Procurement Workflows Fail**
   - Inventory lives in disconnected Excel/CSV spreadsheets with inconsistent naming (`SKF-6205-2RS` vs `6205-2RS1` vs `Rubber Sealed Bearing 25x52x15mm`).
   - Buyers rely on manual phone calls and WhatsApp messages, with no visibility into nearby stock, freshness, or safe technical compatibility.

3. **The PartSync Solution**
   - A shared B2B **Industrial Spare Parts Intelligence Network** connecting Factories, Suppliers/Dealers, Repair Shops, and Network Admins.
   - Normalizes messy spreadsheets into canonical parts, evaluates compatibility responsibly, surfaces nearby stock via PostGIS, and executes RFQ → Quote → PO → Stock Reservation.

4. **System Architecture**
   - **Frontend:** Next.js 15 + TypeScript + Tailwind CSS + shadcn/ui.
   - **Backend:** FastAPI modular monolith (Auth/RBAC, Imports/Normalization, Hybrid Search, Compatibility, Geospatial, Procurement Network, Logistics, Notifications).
   - **Database:** PostgreSQL 17 + **PostGIS** (`Geography(POINT, 4326)`) + **Full-Text Search** + **`pg_trgm`**.

5. **Search & Compatibility Intelligence**
   - Multi-tier hybrid search: exact canonical part number → registered aliases → PostgreSQL FTS → `pg_trgm` fuzzy matching.
   - Deterministic compatibility classification (`EXACT`, `POTENTIAL_ALTERNATIVE`, `RELATED`, `INCOMPATIBLE`) with explainable ranking signals.
   - **Safety guard:** Potential alternatives (e.g., `6205-ZZ` metal-shielded vs `6205-2RS` rubber-sealed) are explicitly flagged `requires_engineering_validation=True` and never auto-marked interchangeable.

6. **Nearby Inventory Network (PostGIS)**
   - Distance calculation using PostGIS `ST_Distance` and `ST_DWithin` radius filtering.
   - Ranks nearby verified organizations by match tier, compatibility, free stock, distance, freshness, and price.

7. **End-to-End Procurement & Atomic Stock Reservation**
   - Search → Urgent RFQ → Supplier Quotations → Side-by-side Quote Comparison → Winning Quote Selection → Purchase Order → Shipment Allocation.
   - Row-level locking (`SELECT ... FOR UPDATE`) prevents concurrent over-reservation.

8. **Live Demo (Nagpur `6205-2RS` Walkthrough)**
   - See Part B below.

9. **Business Value & Future Scope**
   - **Value:** Cuts emergency procurement lead time from days to minutes, monetizes idle surplus MRO inventory, and prevents costly wrong-part orders.
   - **Future Scope:** Live Leaflet interactive map & Recharts analytics dashboards, ERP/SAP connectors, and automated courier webhook tracking.

---

## Part B: Live Demo Script (3–5 Minutes)

### Pre-Demo Reset (30 seconds before presenting)
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python scripts/seed_nagpur_demo.py
```
Ensure backend (`uvicorn app.main:app --port 8000`) and frontend (`npm run dev`) are running.

### Step-by-Step Walkthrough
1. **Login as Factory Alpha (MIHAN, Nagpur)**
   - Open `http://localhost:3000/login`.
   - Sign in as `buyer@alpha-mihan.demo.partsync.example.com` / `DemoPass!2026`.
   - Point out the **Factory Workspace** dashboard and verified status.
2. **Search for `6205-2RS` (`/search`)**
   - Enter `6205-2RS`, set radius `25 km`, click Search.
   - Show the **2 EXACT matches** despite different original spreadsheet names:
     - **Factory Beta (Hingna MIDC):** `3` free units, `~8.34 km`, ₹410.00.
     - **Industrial Supplies (Butibori):** `8` free units, `~13.65 km`, ₹425.00.
   - Point out **`6205-ZZ`** appearing as `RELATED` / potential alternative with the **Compatibility Advisory** banner (*requires engineering validation—never auto-claimed interchangeable*).
3. **Inspect Nearby Network (`/suppliers`)**
   - Open **Verified Suppliers**, select `Within 25 km`, and show Hingna (`~8.34 km`) and Butibori (`~13.65 km`) with `Synthetic Demo` labels.
4. **Create / Inspect RFQ & Supplier Offer (`/rfqs`)**
   - Open the seeded urgent RFQ (`4` units of `6205-2RS`), showing Factory Beta's quote (`3` units @ ₹410.00).
   - *(Optional live switch)* Log in as `sales@butibori-supplies.demo.partsync.example.com` in an incognito window, open **Incoming RFQs & Quotes**, and submit a quote for `4` units @ ₹425.00.
5. **Compare, Accept & Reserve Stock**
   - Back as Factory Alpha on `/rfqs/[id]`, compare both offers, select Industrial Supplies' 4-unit quote, and create the Purchase Order (`/orders`).
   - Acknowledge & allocate shipment (`/shipments`), then re-run search for `6205-2RS` to show Industrial Supplies' free stock updated from `8` → `4` units in real time.
