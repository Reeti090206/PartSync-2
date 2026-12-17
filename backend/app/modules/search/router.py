from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.organizations.dependencies import CallerContext
from app.modules.search import service
from app.modules.search.schemas import (
    ExactPartSearchResult,
    PartCompareRequest,
    PartCompareResponse,
    PartSearchRequest,
    PartSearchResponse,
)

router = APIRouter(tags=["Search"])


def _require_caller_context(
    current_user: User = Depends(get_current_user),
) -> CallerContext:
    """Require an active JWT user and derive organization isolation strictly from token."""
    return CallerContext(
        role=current_user.role,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
    )


@router.post(
    "/api/search/parts",
    response_model=PartSearchResponse,
    summary="Hybrid part discovery with explainable ranking and compatibility classification",
)
@router.post(
    "/api/v1/search/parts",
    response_model=PartSearchResponse,
    summary="Hybrid part discovery with explainable ranking and compatibility classification (v1)",
)
def search_parts_post(
    payload: PartSearchRequest,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller_context),
) -> PartSearchResponse:
    return service.search_parts_for_api(db=db, payload=payload, caller=caller)


@router.get(
    "/api/search/parts",
    response_model=PartSearchResponse,
    summary="Search industrial spare parts via query parameters",
)
@router.get(
    "/api/v1/search/parts",
    response_model=PartSearchResponse,
    summary="Search industrial spare parts via query parameters (v1)",
)
def search_parts_get(
    q: Optional[str] = Query(default=None, max_length=300),
    manufacturer: Optional[str] = Query(default=None, max_length=120),
    category: Optional[str] = Query(default=None, max_length=100),
    in_stock_only: bool = Query(default=False),
    exclude_incompatible: bool = Query(default=False),
    target_part_id: Optional[UUID] = Query(default=None),
    page: int = Query(default=1, ge=1, le=1000),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller_context),
) -> PartSearchResponse:
    payload = PartSearchRequest(
        query=q,
        manufacturer=manufacturer,
        category=category,
        in_stock_only=in_stock_only,
        exclude_incompatible=exclude_incompatible,
        target_part_id=target_part_id,
        page=page,
        page_size=page_size,
    )
    return service.search_parts_for_api(db=db, payload=payload, caller=caller)


@router.get(
    "/api/search/exact",
    response_model=ExactPartSearchResult,
    summary="Authoritative exact canonical, alias, and manufacturer-qualified part-number lookup",
)
@router.get(
    "/api/v1/search/exact",
    response_model=ExactPartSearchResult,
    summary="Authoritative exact canonical, alias, and manufacturer-qualified part-number lookup (v1)",
)
def search_exact_part(
    part_number: str = Query(..., min_length=1, max_length=120),
    manufacturer: Optional[str] = Query(default=None, max_length=120),
    in_stock_only: bool = Query(default=True),
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller_context),
) -> ExactPartSearchResult:
    return service.find_exact_part_matches(
        db=db,
        part_number=part_number,
        manufacturer=manufacturer,
        caller_org_id=caller.organization_id,
        in_stock_only=in_stock_only,
        include_own_unverified=False,
    )


@router.post(
    "/api/search/compare",
    response_model=PartCompareResponse,
    summary="Compare a target canonical part against candidate parts spec-by-spec",
)
@router.post(
    "/api/v1/search/compare",
    response_model=PartCompareResponse,
    summary="Compare a target canonical part against candidate parts spec-by-spec (v1)",
)
def compare_parts_endpoint(
    payload: PartCompareRequest,
    db: Session = Depends(get_db),
    _caller: CallerContext = Depends(_require_caller_context),
) -> PartCompareResponse:
    return service.compare_parts_for_api(db=db, payload=payload)
