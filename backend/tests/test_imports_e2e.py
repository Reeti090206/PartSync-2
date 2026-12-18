from typing import cast
from uuid import UUID

from fastapi.testclient import TestClient

from tests.test_imports_api import _make_xlsx, import_api_env  # noqa: F401  (reused fixture)


def test_complete_phase5_supplier_onboarding_and_factory_search_e2e(
    import_api_env: dict[str, object],
) -> None:
    """End-to-end Phase 5 journey: CSV upload, preview, review, idempotent execute, and Factory search."""
    client = cast(TestClient, import_api_env["client"])
    sup_headers = cast(dict[str, str], import_api_env["supplier_headers"])
    buyer_headers = cast(dict[str, str], import_api_env["buyer_headers"])
    p_2rs_id = cast(UUID, import_api_env["p_2rs_id"])

    # Supplier spreadsheet containing:
    # - Row 1: Exact canonical alias ('6205 DDU') with leading space + UOM dozen (2 doz = 24 pcs), ₹ price
    # - Row 2: Typo ('6205-2RZ') -> fuzzy discovery candidate -> supplier manually selects canonical 6205-2RS OR skips
    # - Row 3: Unmatched genuinely new bearing 6305-2RS (25x62x17 mm) -> manually approved for new Part creation
    # - Row 4: Unsupported unit '5 kg' -> isolated INVALID error, repaired in review? Or left isolated!
    # - Row 5: Duplicate of Row 1 (' 6205-DDU ') -> DUPLICATE isolated cleanly
    csv_bytes = (
        "\ufeffSKU,Item Name,Brand,Qty,UOM,Unit Price,Condition,Bin\r\n"
        " 6205 DDU ,NSK Rubber Sealed Bearing,,2,dozen,₹ 420.00,Surplus,RACK-A1\r\n"
        "6205-2RZ,Bearing 6205 Typo,SKF,4,pcs,410,New,RACK-A2\r\n"
        "6305-2RS,Deep Groove Ball Bearing 25x62x17mm 6305-2RS,SKF,6,pcs,650.00,New,RACK-B1\r\n"
        "BRG-GRS,High Temp Bearing Grease,SKF,5,kg,900,New,RACK-C1\r\n"
        "6205-DDU,Duplicate Row,,1,pcs,400,Surplus,RACK-A1\r\n"
    ).encode("utf-8")

    # 1. Upload CSV (auto-detects standard columns & runs preview immediately)
    up = client.post(
        "/api/v1/imports/upload",
        headers=sup_headers,
        files={"file": ("mihan_onboarding.csv", csv_bytes, "text/csv")},
        data={"quantity_mode": "REPLACE", "is_synthetic": "true"},
    )
    assert up.status_code == 201
    job_id = up.json()["id"]
    assert up.json()["workflow_status"] == "PREVIEW_READY"

    # 2. Preview shows exact alias, fuzzy review, unmatched new part, unsupported kg error, and duplicate
    prev = client.get(f"/api/v1/imports/{job_id}/preview", headers=sup_headers).json()
    assert prev["total"] == 5
    r1, r2, r3, r4, r5 = prev["items"]
    assert r1["matched_part_id"] == str(p_2rs_id)
    assert r1["normalized_quantity"] == 24
    assert r1["condition"] == "SURPLUS_UNUSED"
    assert r2["match_status"] == "FUZZY_CANDIDATES"
    assert r2["validation_status"] == "MANUAL_REVIEW"
    assert r3["matched_part_id"] is None
    assert r3["match_status"] in ("FUZZY_CANDIDATES", "UNMATCHED")
    assert r3["validation_status"] == "MANUAL_REVIEW"
    assert r4["validation_status"] == "INVALID"
    assert r5["validation_status"] == "DUPLICATE"

    # 3. Skip fuzzy typo Row 2, repair & approve Row 3 as new canonical Part 6305-2RS
    assert (
        client.patch(
            f"/api/v1/imports/{job_id}/rows/{r2['id']}",
            headers=sup_headers,
            json={"action": "SKIP"},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/imports/{job_id}/rows/{r3['id']}",
            headers=sup_headers,
            json={"create_new_part": True, "proposed_part_category": "Bearings"},
        ).status_code
        == 200
    )

    # 4. Approve & Execute
    assert client.post(f"/api/v1/imports/{job_id}/approve", headers=sup_headers).status_code == 200
    exe = client.post(
        f"/api/v1/imports/{job_id}/execute",
        headers=sup_headers,
        json={"idempotency_key": "e2e-phase5-001"},
    )
    assert exe.status_code == 200
    exe_body = exe.json()
    assert exe_body["workflow_status"] == "COMPLETED_WITH_ERRORS"
    assert exe_body["imported_rows"] == 2
    assert exe_body["new_parts_created"] == 1
    assert exe_body["skipped_rows"] == 1
    assert exe_body["failed_rows"] == 2

    # 5. Re-executing idempotently returns same result without changing quantities
    replay = client.post(
        f"/api/v1/imports/{job_id}/execute",
        headers=sup_headers,
        json={"idempotency_key": "e2e-phase5-001"},
    )
    assert replay.status_code == 200
    assert replay.json()["imported_rows"] == 2

    # 6. Buyer Factory Alpha discovers BOTH newly onboarded SKUs via Phase 4 search
    search_2rs = client.post(
        "/api/v1/search/parts",
        headers=buyer_headers,
        json={"query": "6205-2RS"},
    ).json()
    assert search_2rs["items"][0]["total_free_quantity"] == 24
    assert search_2rs["items"][0]["inventory_listings"][0]["condition"] == "SURPLUS_UNUSED"
    assert "RACK-A1" not in str(search_2rs)  # warehouse_location stays private

    search_6305 = client.post(
        "/api/v1/search/parts",
        headers=buyer_headers,
        json={"query": "6305-2RS"},
    ).json()
    assert search_6305["exact_match_found"] is True
    assert search_6305["items"][0]["total_free_quantity"] == 6
    assert search_6305["items"][0]["part"]["specs"]["bore_mm"] == 25.0

    # 7. Organization isolation: Factory Alpha cannot see Supplier's import history
    assert client.get("/api/v1/imports", headers=buyer_headers).json()["total"] == 0

    # 8. Second XLSX restock upload in INCREMENT mode safely adds to existing stock without duplicating rows
    xlsx_restock = _make_xlsx(
        [
            ["Part Number", "Product Name", "Brand", "Quantity", "Condition"],
            ["6305-2RS", "Deep Groove Ball Bearing 6305-2RS", "SKF", 4, "New"],
        ]
    )
    up2 = client.post(
        "/api/v1/imports/upload",
        headers=sup_headers,
        files={"file": ("restock.xlsx", xlsx_restock, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"quantity_mode": "INCREMENT"},
    )
    assert up2.status_code == 201
    job2_id = up2.json()["id"]
    assert client.post(f"/api/v1/imports/{job2_id}/approve", headers=sup_headers).status_code == 200
    exe2 = client.post(f"/api/v1/imports/{job2_id}/execute", headers=sup_headers)
    assert exe2.status_code == 200
    assert exe2.json()["workflow_status"] == "COMPLETED"

    # 6 + 4 = 10 free units for 6305-2RS!
    search_6305_after = client.post(
        "/api/v1/search/parts",
        headers=buyer_headers,
        json={"query": "6305-2RS"},
    ).json()
    assert search_6305_after["items"][0]["total_free_quantity"] == 10
