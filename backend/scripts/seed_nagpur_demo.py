"""Idempotent, resettable synthetic Nagpur demo data seeder for PartSync (Phase 9).

Usage (from backend/ with .venv activated):
    python scripts/seed_nagpur_demo.py          # Reset & seed synthetic Nagpur demo data
    python scripts/seed_nagpur_demo.py --reset  # Remove synthetic demo data only
"""

from __future__ import annotations

import argparse
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from geoalchemy2.elements import WKTElement

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import app.db.models  # noqa: F401
from app.core.security import hash_password
from app.db.enums import (
    OrgType,
    PartCondition,
    QuotationStatus,
    RequestUrgency,
    RFQStatus,
    RFQTargetStatus,
    UserRole,
    VerificationStatus,
)
from app.db.session import SessionLocal
from app.modules.auth.models import User
from app.modules.inventory.models import Inventory
from app.modules.logistics.models import (
    DeliveryConfirmation,
    DeliveryException,
    InventoryFulfilmentMovement,
    Shipment,
    ShipmentItem,
    ShipmentMilestone,
    ShipmentTrackingEvent,
)
from app.modules.normalization.models import Part, PartAlias
from app.modules.organizations.models import Organization, VerificationLog
from app.modules.procurement.models import Notification
from app.modules.procurement_network.models import (
    ProcurementEvent,
    PurchaseOrder,
    PurchaseOrderItem,
    Quotation,
    QuotationVersion,
    RFQ,
    RFQTarget,
)

DEMO_EMAIL_DOMAIN = ".demo.partsync.example.com"
DEMO_PASSWORD = os.getenv("PARTSYNC_DEMO_PASSWORD", "DemoPass!2026")


def reset_demo_data() -> None:
    """Delete all synthetic demo records (organizations with is_synthetic=True and their dependents)."""
    db = SessionLocal()
    try:
        demo_org_ids = [
            row[0]
            for row in db.query(Organization.id).filter(Organization.is_synthetic.is_(True)).all()
        ]
        demo_part_ids = [
            row[0]
            for row in db.query(Part.id).filter(Part.is_synthetic.is_(True)).all()
        ]

        if demo_org_ids:
            po_ids = [
                row[0]
                for row in db.query(PurchaseOrder.id)
                .filter(
                    (PurchaseOrder.buyer_organization_id.in_(demo_org_ids))
                    | (PurchaseOrder.supplier_organization_id.in_(demo_org_ids))
                )
                .all()
            ]
            if po_ids:
                ship_ids = [
                    row[0]
                    for row in db.query(Shipment.id)
                    .filter(Shipment.purchase_order_id.in_(po_ids))
                    .all()
                ]
                po_item_ids = [
                    row[0]
                    for row in db.query(PurchaseOrderItem.id)
                    .filter(PurchaseOrderItem.purchase_order_id.in_(po_ids))
                    .all()
                ]
                if po_item_ids:
                    db.query(InventoryFulfilmentMovement).filter(
                        InventoryFulfilmentMovement.purchase_order_item_id.in_(po_item_ids)
                    ).delete(synchronize_session=False)
                if ship_ids:
                    db.query(DeliveryException).filter(DeliveryException.shipment_id.in_(ship_ids)).delete(synchronize_session=False)
                    db.query(DeliveryConfirmation).filter(DeliveryConfirmation.shipment_id.in_(ship_ids)).delete(synchronize_session=False)
                    db.query(ShipmentTrackingEvent).filter(ShipmentTrackingEvent.shipment_id.in_(ship_ids)).delete(synchronize_session=False)
                    db.query(ShipmentMilestone).filter(ShipmentMilestone.shipment_id.in_(ship_ids)).delete(synchronize_session=False)
                    db.query(ShipmentItem).filter(ShipmentItem.shipment_id.in_(ship_ids)).delete(synchronize_session=False)
                    db.query(Shipment).filter(Shipment.id.in_(ship_ids)).delete(synchronize_session=False)
                db.query(ProcurementEvent).filter(ProcurementEvent.entity_id.in_(po_ids)).delete(synchronize_session=False)
                db.query(PurchaseOrderItem).filter(PurchaseOrderItem.purchase_order_id.in_(po_ids)).delete(synchronize_session=False)
                db.query(PurchaseOrder).filter(PurchaseOrder.id.in_(po_ids)).delete(synchronize_session=False)

            rfq_ids = [
                row[0]
                for row in db.query(RFQ.id)
                .filter(RFQ.buyer_organization_id.in_(demo_org_ids))
                .all()
            ]
            if rfq_ids:
                q_ids = [
                    row[0]
                    for row in db.query(Quotation.id)
                    .filter(Quotation.rfq_id.in_(rfq_ids))
                    .all()
                ]
                if q_ids:
                    db.query(ProcurementEvent).filter(ProcurementEvent.entity_id.in_(q_ids)).delete(synchronize_session=False)
                    db.query(QuotationVersion).filter(QuotationVersion.quotation_id.in_(q_ids)).delete(synchronize_session=False)
                    db.query(Quotation).filter(Quotation.id.in_(q_ids)).delete(synchronize_session=False)
                db.query(ProcurementEvent).filter(ProcurementEvent.entity_id.in_(rfq_ids)).delete(synchronize_session=False)
                db.query(RFQTarget).filter(RFQTarget.rfq_id.in_(rfq_ids)).delete(synchronize_session=False)
                db.query(RFQ).filter(RFQ.id.in_(rfq_ids)).delete(synchronize_session=False)

            db.query(Notification).filter(Notification.organization_id.in_(demo_org_ids)).delete(synchronize_session=False)
            db.query(VerificationLog).filter(VerificationLog.organization_id.in_(demo_org_ids)).delete(synchronize_session=False)
            db.query(Inventory).filter(Inventory.organization_id.in_(demo_org_ids)).delete(synchronize_session=False)
            db.query(User).filter(User.organization_id.in_(demo_org_ids)).delete(synchronize_session=False)
            db.query(Organization).filter(Organization.id.in_(demo_org_ids)).delete(synchronize_session=False)

        if demo_part_ids:
            db.query(PartAlias).filter(PartAlias.part_id.in_(demo_part_ids)).delete(synchronize_session=False)
            db.query(Part).filter(Part.id.in_(demo_part_ids)).delete(synchronize_session=False)

        db.commit()
        print(f"Reset complete: removed {len(demo_org_ids)} synthetic org(s) and {len(demo_part_ids)} synthetic part(s).")
    finally:
        db.close()


def seed_demo_data() -> None:
    """Seed the synthetic Nagpur 6205-2RS demo scenario."""
    reset_demo_data()
    db = SessionLocal()
    now = datetime.now(timezone.utc)
    try:
        # 1. Organizations (all clearly labelled is_synthetic=True)
        def make_org(
            *,
            name: str,
            org_type: OrgType,
            address: str,
            lat: float,
            lon: float,
            email: str,
            desc: str,
            manufacturers: list[str],
            categories: list[str],
        ) -> Organization:
            org = Organization(
                name=name,
                org_type=org_type,
                verification_status=VerificationStatus.VERIFIED,
                is_discoverable=True,
                public_description=desc,
                supplier_categories=categories,
                supported_manufacturers=manufacturers,
                address=address,
                city="Nagpur",
                state="Maharashtra",
                country="India",
                postal_code="440001",
                latitude=lat,
                longitude=lon,
                location=WKTElement(f"POINT({lon} {lat})", srid=4326),
                contact_email=email,
                public_contact_email=email,
                is_synthetic=True,
            )
            db.add(org)
            db.flush()
            return org

        alpha = make_org(
            name="Factory Alpha (MIHAN Demo)",
            org_type=OrgType.FACTORY,
            address="Sector 8, MIHAN SEZ, Nagpur",
            lat=21.0500,
            lon=79.0400,
            email=f"alpha@{DEMO_EMAIL_DOMAIN.lstrip('.')}",
            desc="[Synthetic Demo] Automotive & precision machining plant in MIHAN SEZ, Nagpur.",
            manufacturers=["SKF", "Siemens"],
            categories=["Bearings", "Motors"],
        )
        beta = make_org(
            name="Factory Beta (Hingna MIDC Demo)",
            org_type=OrgType.FACTORY,
            address="Plot C-14, Hingna MIDC, Nagpur",
            lat=21.1000,
            lon=78.9800,
            email=f"beta@{DEMO_EMAIL_DOMAIN.lstrip('.')}",
            desc="[Synthetic Demo] Packaging & conveyor plant in Hingna MIDC with surplus bearing stock.",
            manufacturers=["SKF", "FAG"],
            categories=["Bearings", "Seals"],
        )
        butibori = make_org(
            name="Industrial Supplies (Butibori Demo)",
            org_type=OrgType.SUPPLIER,
            address="Plot E-42, Butibori MIDC, Nagpur",
            lat=20.9300,
            lon=79.0100,
            email=f"butibori@{DEMO_EMAIL_DOMAIN.lstrip('.')}",
            desc="[Synthetic Demo] Authorized industrial MRO distributor in Butibori MIDC, Nagpur.",
            manufacturers=["SKF", "FAG", "NSK"],
            categories=["Bearings", "Power Transmission"],
        )
        admin_org = make_org(
            name="PartSync Network Governance (Demo)",
            org_type=OrgType.ADMIN,
            address="Civil Lines, Nagpur",
            lat=21.1500,
            lon=79.0700,
            email=f"governance@{DEMO_EMAIL_DOMAIN.lstrip('.')}",
            desc="[Synthetic Demo] Network administrator organization.",
            manufacturers=[],
            categories=[],
        )

        # 2. Users
        pw_hash = hash_password(DEMO_PASSWORD)
        u_alpha = User(
            organization_id=alpha.id,
            email=f"buyer@alpha-mihan{DEMO_EMAIL_DOMAIN}",
            password_hash=pw_hash,
            full_name="Aarav Deshmukh (Demo Buyer)",
            role=UserRole.ORG_ADMIN,
        )
        u_beta = User(
            organization_id=beta.id,
            email=f"ops@beta-hingna{DEMO_EMAIL_DOMAIN}",
            password_hash=pw_hash,
            full_name="Sneha Kulkarni (Demo Plant Ops)",
            role=UserRole.ORG_ADMIN,
        )
        u_butibori = User(
            organization_id=butibori.id,
            email=f"sales@butibori-supplies{DEMO_EMAIL_DOMAIN}",
            password_hash=pw_hash,
            full_name="Rohan Joshi (Demo Supplier)",
            role=UserRole.ORG_ADMIN,
        )
        u_admin = User(
            organization_id=admin_org.id,
            email=f"admin@{DEMO_EMAIL_DOMAIN.lstrip('.')}",
            password_hash=pw_hash,
            full_name="Network Admin (Demo)",
            role=UserRole.NETWORK_ADMIN,
        )
        db.add_all([u_alpha, u_beta, u_butibori, u_admin])
        db.flush()

        # 3. Canonical Parts & Aliases (is_synthetic=True)
        p_6205_2rs = Part(
            canonical_part_number="6205-2RS",
            name="Deep Groove Ball Bearing 6205-2RS (25x52x15mm)",
            category="Bearings",
            manufacturer="SKF",
            description="[Synthetic Demo] Double rubber-sealed deep groove ball bearing 25mm bore x 52mm OD x 15mm width.",
            specs={"bore_mm": 25.0, "od_mm": 52.0, "width_mm": 15.0, "seal_type": "2RS", "bearing_type": "deep_groove_ball"},
            is_synthetic=True,
        )
        p_6205_zz = Part(
            canonical_part_number="6205-ZZ",
            name="Deep Groove Ball Bearing 6205-ZZ (25x52x15mm)",
            category="Bearings",
            manufacturer="FAG",
            description="[Synthetic Demo] Double metal-shielded deep groove ball bearing; potential alternative requiring engineering validation.",
            specs={"bore_mm": 25.0, "od_mm": 52.0, "width_mm": 15.0, "seal_type": "ZZ", "bearing_type": "deep_groove_ball"},
            is_synthetic=True,
        )
        p_6305_2rs = Part(
            canonical_part_number="6305-2RS",
            name="Deep Groove Ball Bearing 6305-2RS (25x62x17mm)",
            category="Bearings",
            manufacturer="SKF",
            description="[Synthetic Demo] Heavy-series bearing (62mm OD x 17mm width); incompatible with 6205 housings.",
            specs={"bore_mm": 25.0, "od_mm": 62.0, "width_mm": 17.0, "seal_type": "2RS", "bearing_type": "deep_groove_ball"},
            is_synthetic=True,
        )
        db.add_all([p_6205_2rs, p_6205_zz, p_6305_2rs])
        db.flush()

        db.add_all([
            PartAlias(part_id=p_6205_2rs.id, alias_part_number="6205 2RS"),
            PartAlias(part_id=p_6205_2rs.id, alias_part_number="SKF-6205-2RS"),
            PartAlias(part_id=p_6205_2rs.id, alias_part_number="6205-2RS1"),
            PartAlias(part_id=p_6205_zz.id, alias_part_number="6205 ZZ"),
            PartAlias(part_id=p_6205_zz.id, alias_part_number="6205-2Z"),
        ])

        # 4. Inventory Records (Factory Alpha has 0; Factory Beta has 3; Industrial Supplies has 8 + 6 6205-ZZ)
        inv_beta = Inventory(
            organization_id=beta.id,
            part_id=p_6205_2rs.id,
            original_part_number="SKF-6205-2RS",
            original_name="SKF 6205-2RS Deep Groove Bearing (Surplus Line-2)",
            available_quantity=3,
            reserved_quantity=0,
            unit_price=Decimal("410.00"),
            currency="INR",
            condition=PartCondition.SURPLUS_UNUSED,
            warehouse_location="Hingna Store Rack B-04",
            last_verified_at=now - timedelta(hours=4),
        )
        inv_butibori_2rs = Inventory(
            organization_id=butibori.id,
            part_id=p_6205_2rs.id,
            original_part_number="6205-2RS1",
            original_name="Rubber Sealed Ball Bearing 25x52x15mm (6205-2RS)",
            available_quantity=8,
            reserved_quantity=0,
            unit_price=Decimal("425.00"),
            currency="INR",
            condition=PartCondition.NEW,
            warehouse_location="Butibori Depot Aisle 3",
            last_verified_at=now - timedelta(hours=2),
        )
        inv_butibori_zz = Inventory(
            organization_id=butibori.id,
            part_id=p_6205_zz.id,
            original_part_number="6205-ZZ",
            original_name="FAG 6205-ZZ Metal Shielded Bearing 25x52x15mm",
            available_quantity=6,
            reserved_quantity=0,
            unit_price=Decimal("375.00"),
            currency="INR",
            condition=PartCondition.NEW,
            warehouse_location="Butibori Depot Aisle 3",
            last_verified_at=now - timedelta(hours=2),
        )
        db.add_all([inv_beta, inv_butibori_2rs, inv_butibori_zz])
        db.flush()

        # 5. Sample Sent RFQ from Factory Alpha (4 units of 6205-2RS) + Beta's sample offer
        rfq = RFQ(
            rfq_number=f"RFQ-DEMO-{uuid.uuid4().hex[:6].upper()}",
            buyer_organization_id=alpha.id,
            created_by_user_id=u_alpha.id,
            part_id=p_6205_2rs.id,
            requested_part_number="6205-2RS",
            requested_part_name="Deep Groove Ball Bearing 6205-2RS (25x52x15mm)",
            requested_manufacturer="SKF",
            required_quantity=4,
            unit="units",
            delivery_city="Nagpur",
            delivery_state="Maharashtra",
            delivery_country="India",
            technical_notes="[Synthetic Demo] Urgent conveyor drive replacement at MIHAN Plant; 4 units 6205-2RS required.",
            urgency=RequestUrgency.CRITICAL,
            status=RFQStatus.SENT,
            sent_at=now - timedelta(minutes=30),
            expires_at=now + timedelta(days=5),
        )
        db.add(rfq)
        db.flush()

        t_beta = RFQTarget(
            rfq_id=rfq.id,
            supplier_organization_id=beta.id,
            source_inventory_id=inv_beta.id,
            target_status=RFQTargetStatus.QUOTED,
            responded_at=now - timedelta(minutes=15),
        )
        t_butibori = RFQTarget(
            rfq_id=rfq.id,
            supplier_organization_id=butibori.id,
            source_inventory_id=inv_butibori_2rs.id,
            target_status=RFQTargetStatus.PENDING,
        )
        db.add_all([t_beta, t_butibori])
        db.flush()

        quote_beta = Quotation(
            quotation_number=f"QT-DEMO-{uuid.uuid4().hex[:6].upper()}",
            rfq_id=rfq.id,
            rfq_target_id=t_beta.id,
            supplier_organization_id=beta.id,
            submitted_by_user_id=u_beta.id,
            part_id=p_6205_2rs.id,
            source_inventory_id=inv_beta.id,
            compatibility_classification="EXACT",
            unit_price=Decimal("410.00"),
            currency="INR",
            offered_quantity=3,
            lead_time_days=1,
            condition=PartCondition.SURPLUS_UNUSED,
            notes="[Synthetic Demo] We have 3 surplus unused SKF 6205-2RS units ready for immediate pickup in Hingna.",
            status=QuotationStatus.PENDING,
            valid_until=now + timedelta(days=7),
        )
        db.add(quote_beta)
        db.commit()

        print("Seeded synthetic Nagpur 6205-2RS demo dataset successfully!")
        print(f"  Factory Alpha (MIHAN):      {u_alpha.email} / {DEMO_PASSWORD} (0 units)")
        print(f"  Factory Beta (Hingna):      {u_beta.email} / {DEMO_PASSWORD} (3 units 6205-2RS)")
        print(f"  Industrial Supplies (Butibori): {u_butibori.email} / {DEMO_PASSWORD} (8 units 6205-2RS, 6 units 6205-ZZ)")
        print(f"  Network Admin:              {u_admin.email} / {DEMO_PASSWORD}")
        print(f"  Sample RFQ:                 {rfq.rfq_number} (4 units, Beta quoted 3 units; Butibori awaiting response)")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed or reset synthetic Nagpur demo data for PartSync.")
    parser.add_argument("--reset", action="store_true", help="Remove synthetic demo data without re-seeding.")
    args = parser.parse_args()
    if args.reset:
        reset_demo_data()
    else:
        seed_demo_data()
