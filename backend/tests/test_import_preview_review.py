from collections.abc import Generator
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from geoalchemy2 import Geography
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID as PG_UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.exceptions import AppException
from app.db.enums import (
    AliasSourceType,
    ImportMatchStatus,
    ImportQuantityMode,
    ImportRowAction,
    ImportRowValidationStatus,
    ImportWorkflowStatus,
    InventoryVerificationStatus,
    OrgType,
    PartCondition,
    UserRole,
    VerificationStatus,
)
from app.db.models import (
    Base,
    Inventory,
    InventoryImport,
    InventoryImportRow,
    Organization,
    Part,
    PartAlias,
    User,
)
from app.modules.imports.schemas import ImportColumnMappingUpdateRequest, ImportRowReviewRequest
from app.modules.imports.service import (
    approve_import_job,
    get_import_preview,
    review_import_row,
    update_column_mapping,
    upload_inventory_file,
)


@compiles(PG_UUID, "sqlite")
def _compile_uuid_sqlite(_type: PG_UUID, _compiler: object, **_kw: object) -> str:
    return "CHAR(36)"


@compiles(Geography, "sqlite")
def _compile_geography_sqlite(_type: Geography, _compiler: object, **_kw: object) -> str:
    return "TEXT"


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(_type: JSONB, _compiler: object, **_kw: object) -> str:
    return "TEXT"


@compiles(TSVECTOR, "sqlite")
def _compile_tsvector_sqlite(_type: TSVECTOR, _compiler: object, **_kw: object) -> str:
    return "TEXT"


def _prepare_sqlite_tables() -> None:
    for table in Base.metadata.tables.values():
        for col in table.columns:
            if col.server_default is not None:
                text_val = str(getattr(col.server_default, "arg", ""))
                if any(tok in text_val for tok in ("gen_random_uuid", "now()", "{}", "[]")):
                    col.server_default = None
            if col.computed is not None:
                col.computed = None
        for idx in list(table.indexes):
            if idx.name in {
                "idx_orgs_location",
                "idx_parts_search_vector",
                "idx_parts_name_trgm",
                "idx_parts_pn_trgm",
                "idx_parts_specs",
                "idx_part_aliases_pn_trgm",
                "idx_part_aliases_desc_trgm",
                "idx_inventory_available_stock",
            }:
                table.indexes.discard(idx)


@pytest.fixture()
def import_db() -> Generator[dict[str, object], None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _register_geo_funcs(dbapi_conn: object, _conn_record: object) -> None:
        dbapi_conn.create_function("AsBinary", 1, lambda x: x)  # type: ignore[attr-defined]
        dbapi_conn.create_function("ST_GeogFromText", 1, lambda x: x)  # type: ignore[attr-defined]
        dbapi_conn.create_function("ST_AsEWKB", 1, lambda x: x)  # type: ignore[attr-defined]

    for model in (Organization, User, Part, Inventory, InventoryImportRow):
        @event.listens_for(model, "before_insert")
        def _set_ts(_mapper: object, _conn: object, target: object) -> None:
            now = datetime.now(timezone.utc)
            if hasattr(target, "created_at") and getattr(target, "created_at") is None:
                setattr(target, "created_at", now)
            if hasattr(target, "updated_at") and getattr(target, "updated_at") is None:
                setattr(target, "updated_at", now)

    @event.listens_for(PartAlias, "before_insert")
    def _set_alias_ts(_mapper: object, _conn: object, target: PartAlias) -> None:
        target.created_at = target.created_at or datetime.now(timezone.utc)

    _prepare_sqlite_tables()
    Base.metadata.create_all(bind=engine, checkfirst=True)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    org_id, other_org_id = uuid4(), uuid4()
    user_id, other_user_id = uuid4(), uuid4()
    p_2rs_id, p_zz_id = uuid4(), uuid4()
    existing_inv_id = uuid4()
    now = datetime.now(timezone.utc)

    with SessionLocal() as db:
        db.add_all(
            [
                Organization(
                    id=org_id,
                    name="Butibori Industrial Supplies",
                    org_type=OrgType.SUPPLIER,
                    verification_status=VerificationStatus.VERIFIED,
                    address="Plot 5, Butibori MIDC",
                    city="Nagpur",
                    state="Maharashtra",
                    country="India",
                    latitude=20.9312,
                    longitude=78.9951,
                    location="POINT(78.9951 20.9312)",
                    contact_email="sales@butibori.example.com",
                    is_synthetic=True,
                ),
                Organization(
                    id=other_org_id,
                    name="Other Org",
                    org_type=OrgType.FACTORY,
                    verification_status=VerificationStatus.VERIFIED,
                    address="Other",
                    city="Pune",
                    state="Maharashtra",
                    country="India",
                    latitude=18.52,
                    longitude=73.85,
                    location="POINT(73.85 18.52)",
                    contact_email="other@example.com",
                    is_synthetic=True,
                ),
            ]
        )
        u_supplier = User(
            id=user_id,
            organization_id=org_id,
            full_name="Supplier Ops",
            email="ops@butibori.example.com",
            password_hash="hashed",
            role=UserRole.ORG_ADMIN,
            is_active=True,
        )
        u_other = User(
            id=other_user_id,
            organization_id=other_org_id,
            full_name="Other User",
            email="other@example.com",
            password_hash="hashed",
            role=UserRole.ORG_USER,
            is_active=True,
        )
        db.add_all([u_supplier, u_other])

        db.add_all(
            [
                Part(
                    id=p_2rs_id,
                    canonical_part_number="6205-2RS",
                    name="Deep Groove Ball Bearing 6205-2RS",
                    category="Bearings",
                    manufacturer="SKF",
                    description="25x52x15 rubber seal",
                    specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "seal_type": "2RS"},
                    is_synthetic=True,
                ),
                Part(
                    id=p_zz_id,
                    canonical_part_number="6205-ZZ",
                    name="Deep Groove Ball Bearing 6205-ZZ",
                    category="Bearings",
                    manufacturer="FAG",
                    description="25x52x15 metal shield",
                    specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "seal_type": "ZZ"},
                    is_synthetic=True,
                ),
            ]
        )
        db.add(
            PartAlias(
                id=uuid4(),
                part_id=p_2rs_id,
                alias_part_number="6205 DDU",
                alias_description="NSK contact rubber seal",
                source_type=AliasSourceType.IMPORT,
            )
        )
        db.add(
            Inventory(
                id=existing_inv_id,
                organization_id=org_id,
                part_id=p_2rs_id,
                original_part_number="6205-2RS",
                original_name="Existing 6205-2RS Stock",
                condition=PartCondition.NEW,
                available_quantity=5,
                reserved_quantity=3,
                unit_price=Decimal("400.00"),
                verification_status=InventoryVerificationStatus.VERIFIED,
                last_verified_at=now,
                is_synthetic=True,
            )
        )
        db.commit()

    yield {
        "SessionLocal": SessionLocal,
        "u_supplier": u_supplier,
        "u_other": u_other,
        "p_2rs_id": p_2rs_id,
        "p_zz_id": p_zz_id,
        "existing_inv_id": existing_inv_id,
    }


def test_preview_does_not_mutate_inventory_and_detects_reserved_conflict(
    import_db: dict[str, object],
) -> None:
    SessionLocal = import_db["SessionLocal"]  # type: ignore[assignment]
    u_supplier = import_db["u_supplier"]  # type: ignore[assignment]
    existing_inv_id = import_db["existing_inv_id"]

    # Row 1 reduces 6205-2RS to qty 2 (< 3 reserved!) -> must flag BELOW_RESERVED_QUANTITY!
    # Row 2 matches 6205-ZZ cleanly (INSERT)
    # Row 3 fuzzy typo '6205-2RZ' -> MANUAL_REVIEW
    # Row 4 negative qty -> INVALID
    csv_data = (
        "Part Number,Product Name,Brand,Qty,Price,Condition\n"
        "6205-2RS,Ball Bearing 6205-2RS,SKF,2,410,New\n"
        "6205-ZZ,Shielded Bearing 6205-ZZ,FAG,10,360,New\n"
        "6205-2RZ,Typos Ball Bearing,SKF,4,390,New\n"
        "BAD-ROW,Broken Qty Item,SKF,-5,100,New\n"
    ).encode("utf-8")

    with SessionLocal() as db:  # type: ignore[operator]
        job = upload_inventory_file(
            db,
            filename="supplier_stock.csv",
            content=csv_data,
            current_user=u_supplier,
            quantity_mode=ImportQuantityMode.REPLACE,
        )
        assert job.workflow_status == ImportWorkflowStatus.PREVIEW_READY

        preview = get_import_preview(db, job.id, u_supplier)
        assert preview.total == 4
        r1, r2, r3, r4 = preview.items

        assert r1.validation_status == ImportRowValidationStatus.INVALID
        assert r1.action == ImportRowAction.ERROR
        assert any(e["code"] == "BELOW_RESERVED_QUANTITY" for e in r1.errors)

        assert r2.action == ImportRowAction.INSERT
        assert r2.expected_available_quantity == 10

        assert r3.match_status == ImportMatchStatus.FUZZY_CANDIDATES
        assert r3.validation_status == ImportRowValidationStatus.MANUAL_REVIEW
        assert r3.matched_part_id is None

        assert r4.validation_status == ImportRowValidationStatus.INVALID
        assert preview.expected_changes.blocking_review_count == 1
        assert preview.expected_changes.ready_to_approve is False

        # Approval MUST fail until MANUAL_REVIEW row 3 is resolved or skipped
        with pytest.raises(AppException) as unres:
            approve_import_job(db, job.id, u_supplier)
        assert unres.value.detail["error"]["code"] == "UNRESOLVED_MANUAL_REVIEW"

        # Preview MUST NOT have modified production inventory
        inv_count = db.execute(select(func.count()).select_from(Inventory)).scalar_one()
        assert inv_count == 1
        inv = db.execute(select(Inventory).where(Inventory.id == existing_inv_id)).scalar_one()
        assert inv.available_quantity == 5


def test_manual_mapping_row_review_skip_new_part_and_approval(
    import_db: dict[str, object],
) -> None:
    SessionLocal = import_db["SessionLocal"]  # type: ignore[assignment]
    u_supplier = import_db["u_supplier"]  # type: ignore[assignment]
    p_2rs_id = import_db["p_2rs_id"]

    # Custom obscure headers so manual remapping is needed
    csv_data = (
        "Col_A,Col_B,Col_C,Col_D\n"
        "6205 DDU,Contact Bearing,SKF,8\n"
        "NEW-6208-2RS,Deep Groove Bearing 6208-2RS 40x80x18mm,FAG,6\n"
        "UNKNOWN-TO-SKIP,Old Bracket,,2\n"
    ).encode("utf-8")

    with SessionLocal() as db:  # type: ignore[operator]
        job = upload_inventory_file(db, filename="obscure.csv", content=csv_data, current_user=u_supplier)
        assert job.workflow_status == ImportWorkflowStatus.UPLOADED

        remapped = update_column_mapping(
            db,
            job.id,
            ImportColumnMappingUpdateRequest(
                column_mapping={
                    "part_number": "Col_A",
                    "name": "Col_B",
                    "manufacturer": "Col_C",
                    "quantity": "Col_D",
                }
            ),
            u_supplier,
        )
        assert remapped.workflow_status == ImportWorkflowStatus.PREVIEW_READY

        preview = get_import_preview(db, job.id, u_supplier)
        r1, r2, r3 = preview.items
        assert r1.matched_part_id == p_2rs_id
        assert r1.action == ImportRowAction.UPDATE
        assert r1.expected_available_quantity == 8
        assert r1.existing_available_quantity == 5
        assert r1.existing_reserved_quantity == 3

        assert r2.validation_status == ImportRowValidationStatus.MANUAL_REVIEW
        assert r3.validation_status == ImportRowValidationStatus.MANUAL_REVIEW

        # Approve row 2 for explicit new canonical Part creation + category, skip row 3
        reviewed_2 = review_import_row(
            db,
            job.id,
            r2.id,
            ImportRowReviewRequest(create_new_part=True, proposed_part_category="Bearings", corrected_quantity=7),
            u_supplier,
        )
        assert reviewed_2.match_status == ImportMatchStatus.CREATE_NEW_PART
        assert reviewed_2.normalized_quantity == 7
        assert reviewed_2.action == ImportRowAction.INSERT

        reviewed_3 = review_import_row(
            db,
            job.id,
            r3.id,
            ImportRowReviewRequest(action=ImportRowAction.SKIP),
            u_supplier,
        )
        assert reviewed_3.action == ImportRowAction.SKIP

        preview_ready = get_import_preview(db, job.id, u_supplier)
        assert preview_ready.expected_changes.ready_to_approve is True
        assert preview_ready.expected_changes.expected_updates == 1
        assert preview_ready.expected_changes.expected_inserts == 1
        assert preview_ready.expected_changes.expected_skips == 1
        assert preview_ready.expected_changes.new_parts_to_create == 1

        approved = approve_import_job(db, job.id, u_supplier)
        assert approved.workflow_status == ImportWorkflowStatus.APPROVED
        assert approved.approved_by == u_supplier.id
