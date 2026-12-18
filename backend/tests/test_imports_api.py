from collections.abc import Generator
from datetime import datetime, timezone
import io
from typing import cast
from uuid import UUID, uuid4

import openpyxl
import pytest
from fastapi.testclient import TestClient
from geoalchemy2 import Geography
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID as PG_UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token
from app.db.enums import AliasSourceType, OrgType, UserRole, VerificationStatus
from app.db.models import (
    Base,
    Inventory,
    InventoryImportRow,
    Organization,
    Part,
    PartAlias,
    User,
)
from app.db.session import get_db
from app.main import app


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


def _make_xlsx(rows: list[list[object]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


@pytest.fixture()
def import_api_env() -> Generator[dict[str, object], None, None]:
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

    supplier_id, buyer_id = uuid4(), uuid4()
    supplier_user_id, buyer_user_id = uuid4(), uuid4()
    p_2rs_id = uuid4()

    with SessionLocal() as db:
        db.add_all(
            [
                Organization(
                    id=supplier_id,
                    name="Butibori Industrial Supplies",
                    org_type=OrgType.SUPPLIER,
                    verification_status=VerificationStatus.VERIFIED,
                    address="PRIVATE_SUPPLIER_PLOT",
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
                    id=buyer_id,
                    name="Factory Alpha",
                    org_type=OrgType.FACTORY,
                    verification_status=VerificationStatus.VERIFIED,
                    address="PRIVATE_FACTORY_PLOT",
                    city="Nagpur",
                    state="Maharashtra",
                    country="India",
                    latitude=21.0583,
                    longitude=79.0485,
                    location="POINT(79.0485 21.0583)",
                    contact_email="ops@alpha.example.com",
                    is_synthetic=True,
                ),
            ]
        )
        db.add_all(
            [
                User(
                    id=supplier_user_id,
                    organization_id=supplier_id,
                    full_name="Supplier Admin",
                    email="admin@butibori.example.com",
                    password_hash="hashed",
                    role=UserRole.ORG_ADMIN,
                    is_active=True,
                ),
                User(
                    id=buyer_user_id,
                    organization_id=buyer_id,
                    full_name="Factory Engineer",
                    email="eng@alpha.example.com",
                    password_hash="hashed",
                    role=UserRole.ORG_USER,
                    is_active=True,
                ),
            ]
        )
        db.add(
            Part(
                id=p_2rs_id,
                canonical_part_number="6205-2RS",
                name="Deep Groove Ball Bearing 6205-2RS",
                category="Bearings",
                manufacturer="SKF",
                description="25x52x15 rubber seal",
                specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "seal_type": "2RS"},
                is_synthetic=True,
            )
        )
        db.add(
            PartAlias(
                id=uuid4(),
                part_id=p_2rs_id,
                alias_part_number="6205 DDU",
                alias_description="NSK 2RS equivalent",
                source_type=AliasSourceType.IMPORT,
            )
        )
        db.commit()

    def _override_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    yield {
        "client": client,
        "supplier_headers": {
            "Authorization": f"Bearer {create_access_token(user_id=supplier_user_id, organization_id=supplier_id, role=UserRole.ORG_ADMIN.value)}"
        },
        "buyer_headers": {
            "Authorization": f"Bearer {create_access_token(user_id=buyer_user_id, organization_id=buyer_id, role=UserRole.ORG_USER.value)}"
        },
        "p_2rs_id": p_2rs_id,
    }
    app.dependency_overrides.clear()


def test_import_api_auth_template_and_invalid_upload_errors(
    import_api_env: dict[str, object],
) -> None:
    client = cast(TestClient, import_api_env["client"])
    sup_headers = cast(dict[str, str], import_api_env["supplier_headers"])

    # Unauthenticated access rejected
    assert client.get("/api/v1/imports").status_code == 401
    assert client.post("/api/imports/upload").status_code == 401

    # Template download works cleanly
    tpl = client.get("/api/v1/imports/template", headers=sup_headers)
    assert tpl.status_code == 200
    assert "Part Number,Product Name" in tpl.text

    # Invalid file extension
    bad = client.post(
        "/api/v1/imports/upload",
        headers=sup_headers,
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
    )
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"

    # Invalid column_mapping JSON
    bad_map = client.post(
        "/api/v1/imports/upload",
        headers=sup_headers,
        files={"file": ("stock.csv", b"SKU,Name,Qty\n6205-2RS,Bearing,5\n", "text/csv")},
        data={"column_mapping": "{bad-json"},
    )
    assert bad_map.status_code == 400
    assert bad_map.json()["error"]["code"] == "INVALID_COLUMN_MAPPING"


def test_end_to_end_xlsx_import_workflow_org_isolation_and_searchability(
    import_api_env: dict[str, object],
) -> None:
    client = cast(TestClient, import_api_env["client"])
    sup_headers = cast(dict[str, str], import_api_env["supplier_headers"])
    buyer_headers = cast(dict[str, str], import_api_env["buyer_headers"])
    p_2rs_id = cast(UUID, import_api_env["p_2rs_id"])

    xlsx_bytes = _make_xlsx(
        [
            ["Col1", "Col2", "Col3", "Col4", "Col5"],
            ["6205 DDU", "SKF Radial Bearing 6205-2RS", "SKF", 8, 410.0],
            ["6205-2RZ", "Misspelled Bearing TYPO", "SKF", 3, 395.0],
            ["6209-ZZ", "Bearing 6209-ZZ 45x85x19mm", "FAG", 5, 780.0],
        ]
    )

    # 1. Upload with obscure headers -> UPLOADED awaiting mapping
    up_res = client.post(
        "/api/v1/imports/upload",
        headers=sup_headers,
        files={"file": ("butibori_stock.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert up_res.status_code == 201
    job = up_res.json()
    job_id = job["id"]
    assert job["workflow_status"] == "UPLOADED"
    assert job["total_rows"] == 3

    # 2. Cross-organization user MUST NOT see or mutate another org's import
    assert client.get(f"/api/v1/imports/{job_id}", headers=buyer_headers).status_code == 403
    assert client.get(f"/api/v1/imports/{job_id}/preview", headers=buyer_headers).status_code == 403
    assert client.get("/api/v1/imports", headers=buyer_headers).json()["total"] == 0

    # 3. Map columns manually
    map_res = client.put(
        f"/api/v1/imports/{job_id}/mapping",
        headers=sup_headers,
        json={
            "column_mapping": {
                "part_number": "Col1",
                "name": "Col2",
                "manufacturer": "Col3",
                "quantity": "Col4",
                "unit_price": "Col5",
            }
        },
    )
    assert map_res.status_code == 200
    assert map_res.json()["workflow_status"] == "PREVIEW_READY"

    # 4. Preview staged results
    prev_res = client.get(f"/api/v1/imports/{job_id}/preview?page=1&page_size=20", headers=sup_headers)
    assert prev_res.status_code == 200
    prev = prev_res.json()
    assert prev["total"] == 3
    assert prev["expected_changes"]["blocking_review_count"] == 2  # rows 2 & 3 need manual review
    r1, r2, r3 = prev["items"]
    assert r1["matched_part_id"] == str(p_2rs_id)
    assert r2["match_status"] == "FUZZY_CANDIDATES"
    assert r3["match_status"] == "UNMATCHED"

    # 5. Review Row 2 (SKIP fuzzy typo) & Row 3 (explicitly create new Part 6209-ZZ)
    skip_res = client.patch(
        f"/api/v1/imports/{job_id}/rows/{r2['id']}",
        headers=sup_headers,
        json={"action": "SKIP"},
    )
    assert skip_res.status_code == 200
    assert skip_res.json()["action"] == "SKIP"

    create_res = client.patch(
        f"/api/imports/{job_id}/rows/{r3['id']}",
        headers=sup_headers,
        json={"create_new_part": True, "proposed_part_category": "Bearings"},
    )
    assert create_res.status_code == 200
    assert create_res.json()["match_status"] == "CREATE_NEW_PART"

    # 6. Approve & execute (idempotent!)
    app_res = client.post(f"/api/v1/imports/{job_id}/approve", headers=sup_headers)
    assert app_res.status_code == 200
    assert app_res.json()["workflow_status"] == "APPROVED"

    exec_res = client.post(
        f"/api/v1/imports/{job_id}/execute",
        headers=sup_headers,
        json={"idempotency_key": "exec-key-1"},
    )
    assert exec_res.status_code == 200
    exec_body = exec_res.json()
    assert exec_body["workflow_status"] == "COMPLETED"
    assert exec_body["imported_rows"] == 2
    assert exec_body["new_parts_created"] == 1
    assert exec_body["skipped_rows"] == 1

    # Idempotent replay
    replay = client.post(
        f"/api/imports/{job_id}/execute",
        headers=sup_headers,
        json={"idempotency_key": "exec-key-1"},
    )
    assert replay.status_code == 200
    assert replay.json()["imported_rows"] == 2

    # 7. Verify imported supplier stock is immediately discoverable by Factory Alpha via Phase 4 search!
    search_2rs = client.post(
        "/api/v1/search/parts",
        headers=buyer_headers,
        json={"query": "6205-2RS"},
    )
    assert search_2rs.status_code == 200
    assert search_2rs.json()["items"][0]["total_free_quantity"] == 8
    assert search_2rs.json()["items"][0]["inventory_listings"][0]["original_part_number"] == "6205 DDU"

    search_new = client.post(
        "/api/v1/search/parts",
        headers=buyer_headers,
        json={"query": "6209-ZZ"},
    )
    assert search_new.status_code == 200
    assert search_new.json()["items"][0]["total_free_quantity"] == 5

    # And ensure supplier's own inventory endpoint lists imported records
    my_inv = client.get("/api/v1/inventory", headers=sup_headers)
    assert my_inv.status_code == 200
    assert my_inv.json()["total"] == 2
