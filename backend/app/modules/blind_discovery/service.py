"""Service layer for Blind Inventory Discovery (Preferences, Anonymous Search, Requests, Mutual Disclosure, PO Integration)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List, Optional
from uuid import UUID, uuid4

from fastapi import status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import AppException, not_found
from app.core.rbac import ensure_org_access, ensure_owner_or_admin
from app.db.enums import (
    FulfilmentStatus,
    InventoryVerificationStatus,
    OrgType,
    PurchaseOrderStatus,
    ShipmentStatus,
    VerificationStatus,
)
from app.modules.auth.models import User
from app.modules.blind_discovery.models import (
    BlindDiscoveryMatch,
    BlindOffer,
    BlindRequest,
)
from app.modules.blind_discovery.schemas import (
    AcceptOfferResponse,
    BlindDiscoveryPreferencesResponse,
    BlindDiscoveryPreferencesUpdateRequest,
    BlindOfferCreateRequest,
    BlindOfferResponse,
    BlindRequestCreateRequest,
    BlindRequestListResponse,
    BlindRequestResponse,
    BlindSearchRequest,
    BlindSearchResponse,
    BlindSearchResultItem,
    DisclosedOrganizationInfo,
)
from app.modules.inventory.models import Inventory
from app.modules.logistics.inventory_reconciliation import reserve_stock_for_shipment_item
from app.modules.logistics.models import Shipment, ShipmentItem
from app.modules.normalization.models import Part
from app.modules.notifications.service import create_notification
from app.modules.organizations.dependencies import CallerContext
from app.modules.organizations.models import Organization
from app.modules.procurement_network.models import PurchaseOrder, PurchaseOrderItem
from app.modules.search.schemas import PartSearchRequest, SearchMatchTier
from app.modules.search.service import search_parts_for_api
from app.modules.suppliers.geo import haversine_km

BLIND_DISCOVERY_ELIGIBLE_ORG_TYPES = {OrgType.FACTORY, OrgType.SUPPLIER, OrgType.REPAIR_SHOP}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _availability_band(free_qty: int, required_qty: int) -> str:
    if free_qty >= max(required_qty * 2, 10):
        return "HIGH"
    if free_qty >= required_qty:
        return "MEDIUM"
    return "LOW"


def _distance_band(buyer_org: Optional[Organization], sup_org: Organization) -> str:
    if (
        buyer_org is None
        or buyer_org.latitude is None
        or buyer_org.longitude is None
        or sup_org.latitude is None
        or sup_org.longitude is None
    ):
        return "Unknown"
    km = haversine_km(buyer_org.latitude, buyer_org.longitude, sup_org.latitude, sup_org.longitude)
    if km < 10:
        return "< 10 km"
    if km < 25:
        return "10-25 km"
    if km < 50:
        return "25-50 km"
    return "50+ km"


def _match_type_label(tier: SearchMatchTier, compat_classification: str) -> str:
    if compat_classification == "EXACT" or tier in {
        SearchMatchTier.CANONICAL_PART_NUMBER,
        SearchMatchTier.REGISTERED_ALIAS,
        SearchMatchTier.MANUFACTURER_QUALIFIED,
    }:
        return "EXACT"
    if compat_classification == "POTENTIAL_ALTERNATIVE":
        return "POTENTIAL_ALTERNATIVE"
    return "RELATED"


# --- Phase 1: Organization Privacy Preferences ---

def build_preferences_response(org: Organization) -> BlindDiscoveryPreferencesResponse:
    return BlindDiscoveryPreferencesResponse(
        organization_id=org.id,
        blind_discovery_enabled=bool(org.blind_discovery_enabled),
        blind_allow_exact_match=bool(org.blind_allow_exact_match),
        blind_allow_potential_match=bool(org.blind_allow_potential_match),
        blind_min_order_quantity=int(org.blind_min_order_quantity),
        blind_permitted_categories=list(org.blind_permitted_categories or []),
        updated_at=org.updated_at,
    )


def get_organization_preferences(db: Session, org_id: UUID, current_user: User) -> Organization:
    ensure_org_access(current_user, org_id, allow_network_admin=True)
    org = db.execute(select(Organization).where(Organization.id == org_id)).scalar_one_or_none()
    if org is None:
        raise not_found("ORGANIZATION_NOT_FOUND", "Organization was not found.")
    return org


def update_organization_preferences(
    db: Session,
    org_id: UUID,
    payload: BlindDiscoveryPreferencesUpdateRequest,
    current_user: User,
) -> Organization:
    ensure_owner_or_admin(current_user, org_id)
    org = db.execute(select(Organization).where(Organization.id == org_id)).scalar_one_or_none()
    if org is None:
        raise not_found("ORGANIZATION_NOT_FOUND", "Organization was not found.")
    if org.org_type not in BLIND_DISCOVERY_ELIGIBLE_ORG_TYPES:
        raise AppException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "BLIND_DISCOVERY_UNSUPPORTED_ORG_TYPE",
            "Blind discovery preferences are only available for Factory, Supplier, and Repair Shop organizations.",
        )

    updates = payload.model_dump(exclude_unset=True)
    effective_enabled = updates.get("blind_discovery_enabled", org.blind_discovery_enabled)
    effective_exact = updates.get("blind_allow_exact_match", org.blind_allow_exact_match)
    effective_potential = updates.get("blind_allow_potential_match", org.blind_allow_potential_match)
    if effective_enabled and not (effective_exact or effective_potential):
        raise AppException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "INVALID_BLIND_MATCH_PREFERENCES",
            "Enable at least one request type (exact-match or potential-match) when participating in blind discovery.",
        )

    for field, value in updates.items():
        setattr(org, field, value)
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def is_org_eligible_for_blind_discovery(
    org: Organization,
    *,
    match_type: str = "EXACT",
    requested_quantity: Optional[int] = None,
    category: Optional[str] = None,
) -> bool:
    if org.org_type not in BLIND_DISCOVERY_ELIGIBLE_ORG_TYPES:
        return False
    if org.verification_status != VerificationStatus.VERIFIED:
        return False
    if not bool(org.blind_discovery_enabled):
        return False

    normalized_match = match_type.strip().upper()
    if normalized_match == "EXACT" and not bool(org.blind_allow_exact_match):
        return False
    if normalized_match in {"POTENTIAL", "POTENTIAL_ALTERNATIVE", "RELATED"} and not bool(
        org.blind_allow_potential_match
    ):
        return False

    if requested_quantity is not None and requested_quantity < int(org.blind_min_order_quantity):
        return False

    permitted = org.blind_permitted_categories or []
    if permitted and category is not None:
        allowed_lower = {c.strip().casefold() for c in permitted if isinstance(c, str) and c.strip()}
        if allowed_lower and category.strip().casefold() not in allowed_lower:
            return False

    return True


# --- Step 2: Anonymous Inventory Discovery ---

def search_blind_inventory(
    db: Session,
    payload: BlindSearchRequest,
    current_user: User,
) -> BlindSearchResponse:
    """Search eligible blind-discovery supplier stock, returning strictly anonymized references."""
    if current_user.organization_id is None:
        raise AppException(status.HTTP_400_BAD_REQUEST, "ORGANIZATION_REQUIRED", "Organization context is required.")

    buyer_org = db.get(Organization, current_user.organization_id)
    caller = CallerContext(
        role=current_user.role,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
    )

    search_resp = search_parts_for_api(
        db,
        PartSearchRequest(
            query=payload.query,
            manufacturer=payload.manufacturer,
            category=payload.category,
            in_stock_only=True,
            exclude_incompatible=True,
            page=1,
            page_size=50,
        ),
        caller,
    )

    # Batch-fetch supplier orgs and inventory records for privacy checks
    sup_org_ids: set[UUID] = set()
    inv_ids: set[UUID] = set()
    for p_item in search_resp.items:
        for listing in p_item.inventory_listings:
            if listing.organization.id != current_user.organization_id:
                sup_org_ids.add(listing.organization.id)
                inv_ids.add(listing.inventory_id)

    if not sup_org_ids:
        return BlindSearchResponse(query=payload.query, required_quantity=payload.required_quantity, total=0, items=[])

    sup_orgs: Dict[UUID, Organization] = {
        o.id: o
        for o in db.execute(select(Organization).where(Organization.id.in_(sup_org_ids))).scalars().all()
    }
    invs: Dict[UUID, Inventory] = {
        i.id: i
        for i in db.execute(select(Inventory).where(Inventory.id.in_(inv_ids))).scalars().all()
    }

    results: List[BlindSearchResultItem] = []
    for p_item in search_resp.items:
        compat_cls = p_item.compatibility_classification.value
        req_val = bool(p_item.requires_engineering_validation)
        match_type = _match_type_label(p_item.match_tier, compat_cls)

        for listing in p_item.inventory_listings:
            sup_org = sup_orgs.get(listing.organization.id)
            inv = invs.get(listing.inventory_id)
            if sup_org is None or inv is None:
                continue
            if sup_org.id == current_user.organization_id:
                continue
            if inv.verification_status != InventoryVerificationStatus.VERIFIED:
                continue
            if inv.free_quantity <= 0:
                continue
            if not is_org_eligible_for_blind_discovery(
                sup_org,
                match_type=match_type,
                requested_quantity=payload.required_quantity,
                category=p_item.part.category,
            ):
                continue

            anon_ref = f"SUP-{uuid4().hex[:8].upper()}"
            match_row = BlindDiscoveryMatch(
                anon_supplier_ref=anon_ref,
                buyer_organization_id=current_user.organization_id,
                supplier_organization_id=sup_org.id,
                inventory_id=inv.id,
                part_id=p_item.part.id,
                match_type=match_type,
            )
            db.add(match_row)

            results.append(
                BlindSearchResultItem(
                    anon_supplier_ref=anon_ref,
                    part_id=p_item.part.id,
                    canonical_part_number=p_item.part.canonical_part_number,
                    part_name=p_item.part.name,
                    manufacturer=p_item.part.manufacturer,
                    category=p_item.part.category,
                    specs=dict(p_item.part.specs or {}),
                    match_type=match_type,
                    compatibility_classification=compat_cls,
                    requires_engineering_validation=req_val,
                    condition=inv.condition,
                    availability_band=_availability_band(inv.free_quantity, payload.required_quantity),
                    distance_band=_distance_band(buyer_org, sup_org),
                )
            )

    db.commit()
    return BlindSearchResponse(
        query=payload.query,
        required_quantity=payload.required_quantity,
        total=len(results),
        items=results,
    )


# --- Serialization with Mutual Disclosure Gate ---

def _serialize_blind_request(
    db: Session,
    req: BlindRequest,
    viewer_org_id: UUID,
) -> BlindRequestResponse:
    role = "BUYER" if viewer_org_id == req.buyer_organization_id else "SUPPLIER"
    mutually_disclosed = (
        req.disclosure_status == "DISCLOSED"
        and bool(req.buyer_disclosure_approved)
        and bool(req.supplier_disclosure_approved)
    )

    partner_info: Optional[DisclosedOrganizationInfo] = None
    if mutually_disclosed:
        partner_id = req.supplier_organization_id if role == "BUYER" else req.buyer_organization_id
        partner = db.get(Organization, partner_id)
        if partner is not None:
            partner_info = DisclosedOrganizationInfo(
                organization_id=partner.id,
                name=partner.name,
                org_type=partner.org_type.value,
                city=partner.city,
                state=partner.state,
                country=partner.country,
                contact_email=partner.contact_email,
                contact_phone=partner.contact_phone,
            )

    offers_out = [
        BlindOfferResponse(
            id=o.id,
            offered_quantity=o.offered_quantity,
            unit_price=o.unit_price,
            currency=o.currency,
            condition=o.condition,
            delivery_estimate=o.delivery_estimate,
            notes=o.notes,
            status=o.status,
            created_at=o.created_at,
        )
        for o in (req.offers or [])
    ]

    return BlindRequestResponse(
        id=req.id,
        request_number=req.request_number,
        role=role,
        anon_buyer_ref=req.anon_buyer_ref,
        anon_supplier_ref=req.anon_supplier_ref,
        part_id=req.part_id,
        requested_part_number=req.requested_part_number,
        requested_part_name=req.requested_part_name,
        required_quantity=req.required_quantity,
        specifications=dict(req.specifications or {}),
        delivery_requirements=req.delivery_requirements,
        status=req.status,
        disclosure_status=req.disclosure_status,
        disclosure_requested_by=req.disclosure_requested_by,
        buyer_disclosure_approved=bool(req.buyer_disclosure_approved),
        supplier_disclosure_approved=bool(req.supplier_disclosure_approved),
        disclosed_at=req.disclosed_at,
        disclosed_partner=partner_info,
        accepted_offer_id=req.accepted_offer_id,
        purchase_order_id=req.purchase_order_id,
        offers=offers_out,
        created_at=req.created_at,
        updated_at=req.updated_at,
    )


def _get_participant_request(db: Session, request_id: UUID, current_user: User) -> BlindRequest:
    req = (
        db.execute(
            select(BlindRequest)
            .options(selectinload(BlindRequest.offers))
            .where(BlindRequest.id == request_id)
        )
        .scalar_one_or_none()
    )
    if req is None:
        raise not_found("BLIND_REQUEST_NOT_FOUND", "Blind request was not found.")
    if current_user.organization_id not in {req.buyer_organization_id, req.supplier_organization_id}:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "CROSS_ORGANIZATION_ACCESS_DENIED",
            "You do not have permission to access this blind request.",
        )
    return req


# --- Step 3: Anonymous Requests & Offers ---

def create_blind_request(
    db: Session,
    payload: BlindRequestCreateRequest,
    current_user: User,
) -> BlindRequestResponse:
    match = (
        db.execute(
            select(BlindDiscoveryMatch).where(
                BlindDiscoveryMatch.anon_supplier_ref == payload.anon_supplier_ref.strip().upper()
            )
        )
        .scalar_one_or_none()
    )
    if match is None or match.buyer_organization_id != current_user.organization_id:
        raise not_found("BLIND_MATCH_NOT_FOUND", "Anonymous supplier reference was not found for your organization.")

    sup_org = db.get(Organization, match.supplier_organization_id)
    part = db.get(Part, match.part_id)
    if sup_org is None or part is None:
        raise not_found("BLIND_MATCH_INVALID", "Referenced part or organization is no longer available.")

    if not is_org_eligible_for_blind_discovery(
        sup_org,
        match_type=match.match_type,
        requested_quantity=payload.required_quantity,
        category=part.category,
    ):
        raise AppException(
            status.HTTP_409_CONFLICT,
            "SUPPLIER_NOT_ELIGIBLE",
            "This anonymous supplier is not eligible for the requested quantity or part category.",
        )

    req_num = f"BRQ-{_utcnow().strftime('%Y%m%d')}-{uuid4().hex[:6].upper()}"
    req = BlindRequest(
        request_number=req_num,
        match_id=match.id,
        anon_buyer_ref=f"BUY-{uuid4().hex[:8].upper()}",
        anon_supplier_ref=match.anon_supplier_ref,
        buyer_organization_id=current_user.organization_id,
        created_by_user_id=current_user.id,
        supplier_organization_id=match.supplier_organization_id,
        inventory_id=match.inventory_id,
        part_id=part.id,
        requested_part_number=part.canonical_part_number,
        requested_part_name=part.name,
        required_quantity=payload.required_quantity,
        specifications=dict(part.specs or {}),
        delivery_requirements=payload.delivery_requirements.strip() if payload.delivery_requirements else None,
        status="PENDING",
        disclosure_status="HIDDEN",
        buyer_disclosure_approved=False,
        supplier_disclosure_approved=False,
    )
    db.add(req)
    db.flush()

    create_notification(
        db,
        organization_id=match.supplier_organization_id,
        notification_type="BLIND_REQUEST_RECEIVED",
        title=f"Anonymous Blind Request {req.request_number}",
        message=f"Anonymous buyer {req.anon_buyer_ref} requested {req.required_quantity} unit(s) of {req.requested_part_number}.",
        reference_type="BLIND_REQUEST",
        reference_id=req.id,
    )
    db.commit()
    db.refresh(req)
    return _serialize_blind_request(db, req, current_user.organization_id)


def list_blind_requests(
    db: Session,
    current_user: User,
    *,
    role_filter: Optional[str] = None,
) -> BlindRequestListResponse:
    org_id = current_user.organization_id
    stmt = (
        select(BlindRequest)
        .options(selectinload(BlindRequest.offers))
        .order_by(BlindRequest.created_at.desc())
    )
    if role_filter == "BUYER":
        stmt = stmt.where(BlindRequest.buyer_organization_id == org_id)
    elif role_filter == "SUPPLIER":
        stmt = stmt.where(BlindRequest.supplier_organization_id == org_id)
    else:
        stmt = stmt.where(
            or_(
                BlindRequest.buyer_organization_id == org_id,
                BlindRequest.supplier_organization_id == org_id,
            )
        )
    rows = list(db.execute(stmt).scalars().all())
    items = [_serialize_blind_request(db, r, org_id) for r in rows]
    return BlindRequestListResponse(items=items, total=len(items))


def get_blind_request(db: Session, request_id: UUID, current_user: User) -> BlindRequestResponse:
    req = _get_participant_request(db, request_id, current_user)
    return _serialize_blind_request(db, req, current_user.organization_id)


def respond_to_blind_request(
    db: Session,
    request_id: UUID,
    action: str,
    current_user: User,
) -> BlindRequestResponse:
    req = _get_participant_request(db, request_id, current_user)
    if current_user.organization_id != req.supplier_organization_id:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "SUPPLIER_ROLE_REQUIRED",
            "Only the targeted supplier can accept or reject this blind request.",
        )
    if req.status not in {"PENDING", "ACCEPTED"}:
        raise AppException(status.HTTP_409_CONFLICT, "INVALID_REQUEST_STATE", f"Cannot update request in status '{req.status}'.")

    req.status = "ACCEPTED" if action == "ACCEPT" else "REJECTED"
    req.updated_at = _utcnow()
    db.commit()
    db.refresh(req)
    return _serialize_blind_request(db, req, current_user.organization_id)


def submit_blind_offer(
    db: Session,
    request_id: UUID,
    payload: BlindOfferCreateRequest,
    current_user: User,
) -> BlindRequestResponse:
    req = _get_participant_request(db, request_id, current_user)
    if current_user.organization_id != req.supplier_organization_id:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "SUPPLIER_ROLE_REQUIRED",
            "Only the targeted supplier can submit an offer on this blind request.",
        )
    if req.status in {"REJECTED", "AWARDED", "CANCELLED"}:
        raise AppException(status.HTTP_409_CONFLICT, "INVALID_REQUEST_STATE", f"Cannot submit offer for request in status '{req.status}'.")

    offer = BlindOffer(
        blind_request_id=req.id,
        supplier_organization_id=current_user.organization_id,
        submitted_by_user_id=current_user.id,
        offered_quantity=payload.offered_quantity,
        unit_price=payload.unit_price,
        currency=payload.currency,
        condition=payload.condition,
        delivery_estimate=payload.delivery_estimate.strip(),
        notes=payload.notes.strip() if payload.notes else None,
        status="SUBMITTED",
    )
    db.add(offer)
    req.status = "OFFERED"
    req.updated_at = _utcnow()
    create_notification(
        db,
        organization_id=req.buyer_organization_id,
        notification_type="BLIND_OFFER_RECEIVED",
        title=f"Anonymous Offer on {req.request_number}",
        message=f"{req.anon_supplier_ref} offered {offer.offered_quantity} unit(s) at {offer.currency} {offer.unit_price}.",
        reference_type="BLIND_REQUEST",
        reference_id=req.id,
    )
    db.commit()
    db.refresh(req)
    return _serialize_blind_request(db, req, current_user.organization_id)


# --- Step 4: Mutual Two-Party Identity Disclosure ---

def request_identity_disclosure(
    db: Session,
    request_id: UUID,
    current_user: User,
) -> BlindRequestResponse:
    req = _get_participant_request(db, request_id, current_user)
    if req.disclosure_status == "DISCLOSED":
        return _serialize_blind_request(db, req, current_user.organization_id)

    role = "BUYER" if current_user.organization_id == req.buyer_organization_id else "SUPPLIER"
    req.disclosure_status = "PENDING"
    req.disclosure_requested_by = role
    req.buyer_disclosure_approved = False
    req.supplier_disclosure_approved = False
    req.updated_at = _utcnow()

    other_org = req.supplier_organization_id if role == "BUYER" else req.buyer_organization_id
    create_notification(
        db,
        organization_id=other_org,
        notification_type="BLIND_DISCLOSURE_REQUESTED",
        title=f"Identity Disclosure Requested ({req.request_number})",
        message="Your counterparty requested mutual identity disclosure. Both organizations must approve.",
        reference_type="BLIND_REQUEST",
        reference_id=req.id,
    )
    db.commit()
    db.refresh(req)
    return _serialize_blind_request(db, req, current_user.organization_id)


def approve_identity_disclosure(
    db: Session,
    request_id: UUID,
    current_user: User,
) -> BlindRequestResponse:
    req = _get_participant_request(db, request_id, current_user)
    if req.disclosure_status == "REJECTED":
        raise AppException(
            status.HTTP_409_CONFLICT,
            "DISCLOSURE_REJECTED",
            "Identity disclosure was rejected; request disclosure again to restart.",
        )

    role = "BUYER" if current_user.organization_id == req.buyer_organization_id else "SUPPLIER"
    if req.disclosure_status == "HIDDEN":
        req.disclosure_status = "PENDING"
        req.disclosure_requested_by = role

    if role == "BUYER":
        req.buyer_disclosure_approved = True
    else:
        req.supplier_disclosure_approved = True

    if req.buyer_disclosure_approved and req.supplier_disclosure_approved:
        req.disclosure_status = "DISCLOSED"
        req.disclosed_at = _utcnow()
        for target_org in (req.buyer_organization_id, req.supplier_organization_id):
            create_notification(
                db,
                organization_id=target_org,
                notification_type="BLIND_DISCLOSURE_COMPLETED",
                title=f"Identities Disclosed ({req.request_number})",
                message="Both organizations approved mutual identity disclosure.",
                reference_type="BLIND_REQUEST",
                reference_id=req.id,
            )

    req.updated_at = _utcnow()
    db.commit()
    db.refresh(req)
    return _serialize_blind_request(db, req, current_user.organization_id)


def reject_identity_disclosure(
    db: Session,
    request_id: UUID,
    current_user: User,
) -> BlindRequestResponse:
    req = _get_participant_request(db, request_id, current_user)
    if req.disclosure_status == "DISCLOSED":
        raise AppException(
            status.HTTP_409_CONFLICT,
            "ALREADY_DISCLOSED",
            "Identities have already been mutually disclosed.",
        )

    req.disclosure_status = "REJECTED"
    req.buyer_disclosure_approved = False
    req.supplier_disclosure_approved = False
    req.updated_at = _utcnow()
    db.commit()
    db.refresh(req)
    return _serialize_blind_request(db, req, current_user.organization_id)


# --- Step 5: Offer Acceptance + Atomic Stock Reservation & Existing PO Integration ---

def accept_blind_offer(
    db: Session,
    offer_id: UUID,
    current_user: User,
) -> AcceptOfferResponse:
    offer = db.execute(select(BlindOffer).where(BlindOffer.id == offer_id)).scalar_one_or_none()
    if offer is None:
        raise not_found("BLIND_OFFER_NOT_FOUND", "Blind offer was not found.")

    req = _get_participant_request(db, offer.blind_request_id, current_user)
    if current_user.organization_id != req.buyer_organization_id:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "BUYER_ROLE_REQUIRED",
            "Only the buyer organization can accept an offer.",
        )
    if req.status == "AWARDED":
        raise AppException(status.HTTP_409_CONFLICT, "REQUEST_ALREADY_AWARDED", "An offer has already been accepted for this request.")
    if offer.status != "SUBMITTED":
        raise AppException(status.HTTP_409_CONFLICT, "INVALID_OFFER_STATE", f"Offer cannot be accepted in status '{offer.status}'.")

    # Reuse existing PurchaseOrder + Shipment + InventoryFulfilmentMovement reservation pipeline
    inv = db.get(Inventory, req.inventory_id)
    if inv is None:
        raise not_found("INVENTORY_NOT_FOUND", "Referenced inventory record was not found.")
    po_number = f"PO-BLD-{_utcnow().strftime('%Y%m%d')}-{uuid4().hex[:6].upper()}"
    total_amount = (Decimal(offer.unit_price) * Decimal(offer.offered_quantity)).quantize(Decimal("0.01"))
    po = PurchaseOrder(
        order_number=po_number,
        buyer_organization_id=req.buyer_organization_id,
        supplier_organization_id=req.supplier_organization_id,
        created_by_user_id=current_user.id,
        part_id=req.part_id,
        part_number_snapshot=req.requested_part_number,
        part_name_snapshot=req.requested_part_name,
        quantity=offer.offered_quantity,
        unit="units",
        unit_price=offer.unit_price,
        currency=offer.currency,
        total_amount=total_amount,
        condition=offer.condition,
        status=PurchaseOrderStatus.ACKNOWLEDGED,
        fulfilment_status=FulfilmentStatus.UNFULFILLED,
        delivery_address=req.delivery_requirements,
    )
    db.add(po)
    db.flush()

    po_item = PurchaseOrderItem(
        purchase_order_id=po.id,
        line_number=1,
        part_id=req.part_id,
        source_inventory_id=inv.id,
        part_number_snapshot=req.requested_part_number,
        part_name_snapshot=req.requested_part_name,
        ordered_quantity=offer.offered_quantity,
        allocated_quantity=offer.offered_quantity,
        shipped_quantity=0,
        delivered_quantity=0,
        cancelled_quantity=0,
        returned_quantity=0,
        unit="units",
        unit_price=offer.unit_price,
        condition=offer.condition,
    )
    db.add(po_item)
    db.flush()

    shipment = Shipment(
        shipment_number=f"SHP-BLD-{_utcnow().strftime('%Y%m%d')}-{uuid4().hex[:6].upper()}",
        tracking_number=f"TRK-BLD-{uuid4().hex[:8].upper()}",
        purchase_order_id=po.id,
        supplier_organization_id=req.supplier_organization_id,
        buyer_organization_id=req.buyer_organization_id,
        created_by_user_id=current_user.id,
        status=ShipmentStatus.CREATED,
        carrier_code="INTERNAL",
    )
    db.add(shipment)
    db.flush()

    ship_item = ShipmentItem(
        shipment_id=shipment.id,
        purchase_order_item_id=po_item.id,
        part_id=req.part_id,
        source_inventory_id=inv.id,
        shipped_quantity=offer.offered_quantity,
        delivered_quantity=0,
        unit="units",
    )
    db.add(ship_item)
    db.flush()

    reserve_stock_for_shipment_item(
        db,
        po_item=po_item,
        ship_item=ship_item,
        actor_user_id=current_user.id,
    )
    db.flush()
    db.refresh(inv)

    # Update offer & request states
    offer.status = "ACCEPTED"
    for other in req.offers:
        if other.id != offer.id and other.status == "SUBMITTED":
            other.status = "REJECTED"
    req.status = "AWARDED"
    req.accepted_offer_id = offer.id
    req.purchase_order_id = po.id
    req.updated_at = _utcnow()

    create_notification(
        db,
        organization_id=req.supplier_organization_id,
        notification_type="BLIND_OFFER_ACCEPTED",
        title=f"Offer Accepted ({req.request_number})",
        message=f"Your offer for {offer.offered_quantity} unit(s) was accepted. Stock reserved under PO {po.order_number}.",
        reference_type="PURCHASE_ORDER",
        reference_id=po.id,
    )
    db.commit()
    db.refresh(req)
    db.refresh(offer)

    return AcceptOfferResponse(
        request=_serialize_blind_request(db, req, current_user.organization_id),
        offer=BlindOfferResponse(
            id=offer.id,
            offered_quantity=offer.offered_quantity,
            unit_price=offer.unit_price,
            currency=offer.currency,
            condition=offer.condition,
            delivery_estimate=offer.delivery_estimate,
            notes=offer.notes,
            status=offer.status,
            created_at=offer.created_at,
        ),
        purchase_order_id=po.id,
        po_number=po.order_number,
        reserved_quantity=inv.reserved_quantity,
    )
