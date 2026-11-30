from dataclasses import replace
from datetime import datetime
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import openpyxl
from fastapi.testclient import TestClient

from app.config import Settings
from app.domain.common import RoleCode
from app.main import create_app
from app.seed.generator import build_seed_snapshot
from app.storage.json_uow import JsonUnitOfWork

ORIGIN = {"Origin": "http://127.0.0.1:5173"}
SAMPLE = Path(__file__).resolve().parents[3] / "output/pdf/receipt-v1-900304-2025-12.pdf"


def workbook(index: str, month: str, resource: str, quantity: float, cost: float) -> bytes:
    document = openpyxl.Workbook()
    sheet = document.active
    sheet.title = "Квитанция"
    sheet.append(("postal_code", "month", "resource", "quantity", "cost_rub"))
    sheet.append((index, month, resource, quantity, cost))
    result = BytesIO()
    document.save(result)
    return result.getvalue()


def test_receipt_preview_is_scoped_and_read_only(test_settings: Settings) -> None:
    test_settings.receipt_tesseract = test_settings.data_dir / "unavailable-ocr.exe"
    clock = SimpleNamespace(now=lambda: datetime.fromisoformat("2026-11-29T12:00:00Z"))
    snapshot, _ = build_seed_snapshot(as_of=clock.now())
    employee = next(item for item in snapshot.users if item.role_code == RoleCode.EMPLOYEE)
    owner = next(item for item in snapshot.users if item.role_code == RoleCode.NETWORK_OWNER)
    branch_id = employee.primary_branch_id
    assert branch_id is not None and test_settings.state_file is not None
    other = next(branch.id for branch in snapshot.branches if branch.id != branch_id)
    branches = tuple(
        replace(branch, postal_code="900304") if branch.id == branch_id else branch
        for branch in snapshot.branches
    )
    uow = JsonUnitOfWork(test_settings.state_file, clock=clock)
    uow.write_initial_snapshot(replace(snapshot, branches=branches))
    application = create_app(test_settings)
    application.state.clock = clock
    saved_before = uow.read_snapshot().monthly_receipts
    path = f"/api/v1/branches/{branch_id}/receipts/preview"

    def login(client: TestClient, user_id: str) -> None:
        assert client.post(
            "/api/v1/auth/demo-session", headers=ORIGIN, json={"user_id": user_id},
        ).status_code == 200

    with TestClient(application) as client:
        login(client, str(employee.id))
        for resource, quantity in (("water", 4.125), ("heat", 0)):
            response = client.post(path, headers=ORIGIN, files={
                "file": ("receipt.xlsx", workbook("900304", "2025-12", resource, quantity, 0)),
            })
            assert response.status_code == 200, response.text
            values = response.json()
            assert values["method"] == "xlsx"
            assert values["resource_type_id"]
            assert values["fields"]["quantity"]["value"] == str(quantity)
            assert values["fields"]["cost_rub"]["value"] == "0"
        pdf = client.post(path, headers=ORIGIN, files={"file": (SAMPLE.name, SAMPLE.read_bytes())})
        assert pdf.status_code == 200, pdf.text
        assert pdf.headers["Cache-Control"] == "private, no-store"
        values = pdf.json()
        assert values["method"] == "pdf_text"
        assert values["fields"]["month"]["value"] == "2025-12"
        assert values["fields"]["issued_on"]["value"] == "12.01.2026"
        assert values["fields"]["cost_rub"]["value"] == "9276.44"
        raster = SAMPLE.with_suffix(".png")
        no_ocr = client.post(
            path, headers=ORIGIN, files={"file": (raster.name, raster.read_bytes())},
        )
        assert no_ocr.json()["error"]["code"] == "RECEIPT_OCR_UNAVAILABLE"

        bad = client.post(path, headers=ORIGIN, files={
            "file": ("receipt.xlsx", workbook("900305", "2025-12", "water", 1, 2)),
        })
        assert bad.json()["error"]["code"] == "RECEIPT_BRANCH_MISMATCH"
        future = client.post(path, headers=ORIGIN, files={
            "file": ("receipt.xlsx", workbook("900304", "2027-12", "water", 1, 2)),
        })
        assert future.json()["fields"]["month"]["value"] is None
        invalid = client.post(path, headers=ORIGIN, files={"file": ("broken.pdf", b"no")})
        assert invalid.status_code == 415
        assert client.post(
            f"/api/v1/branches/{other}/receipts/preview", headers=ORIGIN,
            files={"file": ("receipt.pdf", b"not parsed")},
        ).status_code == 404
        login(client, str(owner.id))
        assert client.post(
            path, headers=ORIGIN, files={"file": ("receipt.pdf", b"not parsed")},
        ).status_code == 403
    assert uow.read_snapshot().monthly_receipts == saved_before
