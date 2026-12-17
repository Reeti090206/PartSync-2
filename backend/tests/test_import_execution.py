from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.exceptions import AppException
from app.db.enums import (
    ImportQuantityMode,
    ImportRowAction,
    ImportRowExecutionStatus,
    ImportStatus,
    ImportWorkflowStatus,
    PartCondition,
    VerificationStatus,
)
from app.db.models import Inventory, Organization, Part
from app.modules.imports.schemas import ImportExecuteRequest, ImportRowReviewRequest
from app.modules.imports.service import (
    approve_import_job,
    cancel_import_job,
    execute_import_job,
    get_import_preview,
    list_import_jobs,
    review_import_row,
    upload_inventory_file,
)
from tests.test_import_preview_review import import_db  # noqa: F401  (reused fixture)


def test_execute_approved_import_partial_failures_new_part_and_idempotency(
    import_db: dict[str, object],
) -> None:
    SessionLocal = import_db["SessionLocal"]  # type: ignore[assignment]
    u_supplier = import_db["u_supplier"]  # type: ignore[assignment]
    p_2rs_id = import_db["p_2rs_id"]
    p_zz_id = import_db["p_zz_id"]
    existing_inv_id = import_db["existing_inv_id"]

    # Row 1: Updates existing 6205-2RS (reserved=3, existing available=5) -> REPLACE to 9 (valid!)
    # Row 2: Exact canonical 6205-ZZ -> INSERT new Inventory (qty=12)
    # Row 3: New unmatched 6208-2RS -> reviewed + approved to create canonical Part (qty=4)
    # Row 4: Unmatched -> reviewed as SKIP
    # Row 5: Invalid negative qty -> stays INVALID / ERROR, must NOT block Rows 1–3!
    csv_bytes = (
        "Part Number,Item Name,Manufacturer,Qty,Unit Price,Warehouse Location\n"
        "6205 DDU,Contact Bearing 6205-2RS,SKF,9,425.00,Aisle A1\n"
        "6205-ZZ,Shielded Bearing 6205-ZZ,FAG,12,355.00,Aisle B2\n"
        "6208-2RS,Deep Groove Bearing 6208-2RS 40x80x18mm,SKF,4,690.00,Aisle C3\n"
        "OLD-SKIP-PART,Obsolete Bracket,Custom,2,50,Rack Z\n"
        "BAD-QTY,Broken Qty,SKF,-10,100,Rack E\n"
    ).encode("utf-8")

    with SessionLocal() as db:  # type: ignore[operator]
        job = upload_inventory_file(
            db,
            filename="batch_01.csv",
            content=csv_bytes,
            current_user=u_supplier,
            quantity_mode=ImportQuantityMode.REPLACE,
        )

        # Cannot execute before approval
        with pytest.raises(AppException) as unapproved:
            execute_import_job(db, job.id, u_supplier)
        assert unapproved.value.detail["error"]["code"] == "IMPORT_NOT_APPROVED"

        preview = get_import_preview(db, job.id, u_supplier)
        r3, r4 = preview.items[2], preview.items[3]

        review_import_row(
            db,
            job.id,
            r3.id,
            ImportRowReviewRequest(create_new_part=True, proposed_part_category="Bearings"),
            u_supplier,
        )
        review_import_row(
            db,
            job.id,
            r4.id,
            ImportRowReviewRequest(action=ImportRowAction.SKIP),
            u_supplier,
        )

        approve_import_job(db, job.id, u_supplier)

        executed = execute_import_job(
            db,
            job.id,
            u_supplier,
            ImportExecuteRequest(idempotency_key="run-batch-01"),
        )
        assert executed.status == ImportStatus.COMPLETED_WITH_ERRORS
        assert executed.workflow_status == ImportWorkflowStatus.COMPLETED_WITH_ERRORS
        assert executed.imported_rows == 3
        assert executed.new_parts_created == 1
        assert executed.failed_rows == 1
        assert executed.skipped_rows == 1
        assert executed.completed_at is not None

        # Existing inventory updated, reserved_quantity=3 strictly preserved, raw PN preserved
        inv_2rs = db.execute(select(Inventory).where(Inventory.id == existing_inv_id)).scalar_one()
        assert inv_2rs.available_quantity == 9
        assert inv_2rs.reserved_quantity == 3
        assert inv_2rs.free_quantity == 6
        assert inv_2rs.original_part_number == "6205 DDU"
        assert inv_2rs.import_id == executed.id
        assert inv_2rs.part_id == p_2rs_id

        # Inserted 6205-ZZ inventory + new canonical 6208-2RS Part & inventory
        inv_zz = db.execute(
            select(Inventory).where(Inventory.part_id == p_zz_id, Inventory.condition == PartCondition.NEW)
        ).scalar_one()
        assert inv_zz.available_quantity == 12
        assert inv_zz.reserved_quantity == 0
        assert inv_zz.import_id == executed.id

        new_part = db.execute(select(Part).where(Part.canonical_part_number == "6208-2RS")).scalar_one()
        assert new_part.category == "Bearings"
        assert new_part.specs["bore_mm"] == 40.0

        # Idempotent replay with same idempotency_key MUST NOT double-count or mutate stock
        replayed = execute_import_job(
            db,
            job.id,
            u_supplier,
            ImportExecuteRequest(quantity_mode=ImportQuantityMode.INCREMENT, idempotency_key="run-batch-01"),
        )
        assert replayed.id == executed.id
        db.refresh(inv_2rs)
        assert inv_2rs.available_quantity == 9

        # Different idempotency key on completed job -> 409 conflict
        with pytest.raises(AppException) as diff_key:
            execute_import_job(
                db,
                job.id,
                u_supplier,
                ImportExecuteRequest(idempotency_key="different-key"),
            )
        assert diff_key.value.detail["error"]["code"] == "IMPORT_ALREADY_EXECUTED"

        # History list scoped cleanly to supplier org
        jobs, total = list_import_jobs(db, u_supplier)
        assert total == 1
        assert jobs[0].id == executed.id


def test_execution_concurrent_reservation_safety_and_security_isolation(
    import_db: dict[str, object],
) -> None:
    SessionLocal = import_db["SessionLocal"]  # type: ignore[assignment]
    u_supplier = import_db["u_supplier"]  # type: ignore[assignment]
    u_other = import_db["u_other"]  # type: ignore[assignment]
    existing_inv_id = import_db["existing_inv_id"]

    # Preview succeeds at qty=4 (reserved was 3), then reserved grows to 5 before execution
    csv_bytes = (
        "Part Number,Item Name,Manufacturer,Qty\n"
        "6205-2RS,Bearing 6205-2RS,SKF,4\n"
        "6205-ZZ,Bearing 6205-ZZ,FAG,7\n"
    ).encode("utf-8")

    with SessionLocal() as db:  # type: ignore[operator]
        job = upload_inventory_file(db, filename="race.csv", content=csv_bytes, current_user=u_supplier)
        approve_import_job(db, job.id, u_supplier)

        # Cross-org user MUST NEVER access, review, approve, execute, or cancel another org's import
        with pytest.raises(AppException) as cross_err:
            get_import_preview(db, job.id, u_other)
        assert cross_err.value.status_code == 403

        with pytest.raises(AppException) as cross_exec:
            execute_import_job(db, job.id, u_other)
        assert cross_exec.value.status_code == 403

        other_jobs, other_total = list_import_jobs(db, u_other)
        assert other_total == 0
        assert other_jobs == []

        # Simulate concurrent reservation between approval and execution (reserved 3 -> 5, available=5)
        inv = db.execute(select(Inventory).where(Inventory.id == existing_inv_id)).scalar_one()
        inv.reserved_quantity = 5
        db.commit()

        executed = execute_import_job(db, job.id, u_supplier)
        assert executed.status == ImportStatus.COMPLETED_WITH_ERRORS
        assert executed.imported_rows == 1  # 6205-ZZ still succeeds!
        assert executed.failed_rows == 1  # 6205-2RS safely rolled back inside nested savepoint

        post_preview = get_import_preview(db, job.id, u_supplier)
        assert post_preview.items[0].execution_status == ImportRowExecutionStatus.FAILED
        assert "reserved quantity" in (post_preview.items[0].execution_error or "").lower()
        assert post_preview.items[1].execution_status == ImportRowExecutionStatus.APPLIED


def test_unverified_organization_blocked_from_executing_and_cancel_works(
    import_db: dict[str, object],
) -> None:
    SessionLocal = import_db["SessionLocal"]  # type: ignore[assignment]
    u_supplier = import_db["u_supplier"]  # type: ignore[assignment]

    csv_bytes = "Part Number,Item Name,Manufacturer,Qty\n6205-ZZ,Bearing 6205-ZZ,FAG,5\n".encode("utf-8")

    with SessionLocal() as db:  # type: ignore[operator]
        org = db.execute(select(Organization).where(Organization.id == u_supplier.organization_id)).scalar_one()
        org.verification_status = VerificationStatus.PENDING
        db.commit()

        job = upload_inventory_file(db, filename="pending_org.csv", content=csv_bytes, current_user=u_supplier)
        approve_import_job(db, job.id, u_supplier)

        with pytest.raises(AppException) as not_verified:
            execute_import_job(db, job.id, u_supplier)
        assert not_verified.value.status_code == 403
        assert not_verified.value.detail["error"]["code"] == "ORG_NOT_VERIFIED"

        cancelled = cancel_import_job(db, job.id, u_supplier)
        assert cancelled.workflow_status == ImportWorkflowStatus.CANCELLED
