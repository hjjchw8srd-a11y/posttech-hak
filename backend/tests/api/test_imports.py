import io
import json
import zipfile
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import jsonschema
import openpyxl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from tests.credential_helpers import login_for, new_credentials

from app.api.auth import router as auth_router
from app.api.errors import register_domain_exception_handlers
from app.api.routes.branches import router as branches_router
from app.api.routes.imports import router as imports_router
from app.api.routes.resources import router as resources_router
from app.api.routes.users import router as users_router
from app.config import Settings
from app.domain.clock import ensure_utc
from app.domain.common import HeatingKind, RoleCode
from app.main import create_app
from app.seed.config import DEFAULT_AS_OF_ISO
from app.seed.generator import build_seed_snapshot
from app.storage.json_uow import JsonUnitOfWork

pytestmark = pytest.mark.api

PROJECT_ROOT = Path(__file__).resolve().parents[3]
OPENAPI_PATH = PROJECT_ROOT / "contracts" / "openapi.json"
FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "imports"
ALLOWED_ORIGIN = "http://127.0.0.1:5173"


class MutableClock:
    def __init__(self, initial_time: datetime) -> None:
        self.current_time = ensure_utc(initial_time)

    def now(self) -> datetime:
        return self.current_time

    def advance(self, **kwargs: int) -> datetime:
        self.current_time = self.current_time + timedelta(**kwargs)
        return self.current_time


def _load_openapi_spec() -> dict[str, Any]:
    with OPENAPI_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def assert_matches_openapi(schema_name: str, payload: Any) -> None:
    spec = _load_openapi_spec()
    schema = {"$ref": f"#/components/schemas/{schema_name}", **spec}
    validator_cls = jsonschema.validators.validator_for(spec)
    validator_cls(schema).validate(payload)


def build_imports_test_app(
    settings: Settings,
    *,
    clock: MutableClock | None = None,
    seed_initial: bool = True,
) -> tuple[FastAPI, MutableClock, JsonUnitOfWork]:
    default_time = datetime.fromisoformat(DEFAULT_AS_OF_ISO.replace("Z", "+00:00"))
    active_clock = clock or MutableClock(default_time)
    assert settings.state_file is not None
    uow = JsonUnitOfWork(settings.state_file, clock=active_clock)
    if seed_initial:
        snapshot, _ = build_seed_snapshot(as_of=active_clock.now())
        uow.write_initial_snapshot(snapshot)
    app = create_app(settings)
    app.state.clock = active_clock
    register_domain_exception_handlers(app)
    for router in (auth_router, branches_router, resources_router, users_router, imports_router):
        app.include_router(router)
    return app, active_clock, uow


def login_as_user(client: TestClient, user_id: UUID) -> None:
    resp = login_for(client, str(user_id), {"Origin": ALLOWED_ORIGIN})
    assert resp.status_code == 200


def _make_xlsx_bytes(rows: list[list[Any]], *, extra_sheet: bool = False) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    for row in rows:
        ws.append(row)
    if extra_sheet:
        ws2 = wb.create_sheet("Second")
        ws2.append(["bad_col"])
        ws2.append(["bad_val"])
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _preview_upload(
    client: TestClient,
    *,
    filename: str,
    content: bytes,
    content_type: str = "text/csv",
    idempotency_key: UUID | None = None,
    origin: str | None = ALLOWED_ORIGIN,
) -> Any:
    headers: dict[str, str] = {
        "Idempotency-Key": str(idempotency_key or uuid4()),
    }
    if origin is not None:
        headers["Origin"] = origin
    return client.post(
        "/api/v1/imports/readings/preview",
        files={"file": (filename, content, content_type)},
        headers=headers,
    )


def _create_clean_branch(
    client: TestClient,
    snap: Any,
    responsible_id: UUID,
    postal_code: str,
) -> UUID:
    settlement = snap.settlements[0]
    branch_type = snap.branch_types[0]
    required_def = next(
        d for d in snap.custom_field_definitions if d.entity_type.value == "branch" and d.required
    )
    resp = client.post(
        "/api/v1/branches",
        json={
            "postal_code": postal_code,
            "settlement_id": str(settlement.id),
            "branch_type_id": str(branch_type.id),
            "address": "ул. Импортная, д. 1",
            "area_m2": "120",
            "heated_area_m2": "30",
            "placement_type": "embedded",
            "floors": 1,
            "weekly_open_hours": "40",
            "timezone": "Europe/Moscow",
            "schedule": [{"weekday": 1, "open": "09:00", "close": "18:00"}],
            "responsible_user_ids": [str(responsible_id)],
            "heating_kind": HeatingKind.CENTRAL.value,
            "custom_values": [{"definition_id": str(required_def.id), "value": True}],
        },
        headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
    )
    assert resp.status_code == 201
    return UUID(resp.json()["id"])


def _create_empty_meter(
    client: TestClient,
    branch_id: UUID,
    resource_type_id: UUID,
    installed_at: str,
    *,
    initial_value: str = "10",
    serial_number: str = "IMP-M-1",
) -> tuple[UUID, int]:
    resp = client.post(
        "/api/v1/meters",
        json={
            "branch_id": str(branch_id),
            "resource_type_id": str(resource_type_id),
            "serial_number": serial_number,
            "multiplier": "1",
            "installed_at": installed_at,
            "retired_at": None,
            "initial_value": initial_value,
            "replacement_of_id": None,
            "equipment_id": None,
        },
        headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
    )
    assert resp.status_code == 201
    body = resp.json()
    return UUID(body["id"]), body["version"]


def test_import_permissions_limits_encoding_and_xlsx_security(
    test_settings: Settings,
) -> None:
    app, _clock, uow = build_imports_test_app(test_settings)
    snap = uow.read_snapshot()
    maint = next(u for u in snap.users if u.role_code == RoleCode.NETWORK_OWNER)
    employee = next(u for u in snap.users if u.role_code == RoleCode.EMPLOYEE)

    with TestClient(app) as client:
        unauth_prev = _preview_upload(client, filename="readings.csv", content=b"a,b,c\n")
        assert unauth_prev.status_code == 401
        assert_matches_openapi("Error", unauth_prev.json())

        unauth_commit = client.post(
            f"/api/v1/imports/{uuid4()}/commit",
            json={},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": str(uuid4()),
            },
        )
        assert unauth_commit.status_code == 401
        assert_matches_openapi("Error", unauth_commit.json())

        no_origin = _preview_upload(
            client,
            filename="readings.csv",
            content=b"a,b,c\n",
            origin=None,
        )
        assert no_origin.status_code == 403

        login_as_user(client, maint.id)
        forb_prev = _preview_upload(
            client,
            filename="readings.csv",
            content=b"meter_id,measured_at,value\n",
        )
        assert forb_prev.status_code == 403
        assert_matches_openapi("Error", forb_prev.json())

        forb_commit = client.post(
            f"/api/v1/imports/{uuid4()}/commit",
            json={},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": str(uuid4()),
            },
        )
        assert forb_commit.status_code == 403

        login_as_user(client, employee.id)

        oversized = _preview_upload(
            client,
            filename="big.csv",
            content=b"a" * (5 * 1024 * 1024 + 1),
        )
        assert oversized.status_code == 413
        assert_matches_openapi("Error", oversized.json())

        bad_ext = _preview_upload(
            client,
            filename="readings.txt",
            content=b"meter_id,measured_at,value\n",
            content_type="text/plain",
        )
        assert bad_ext.status_code == 415

        bad_macro_ext = _preview_upload(
            client,
            filename="readings.xlsm",
            content=b"PK\x03\x04",
            content_type="application/vnd.ms-excel.sheet.macroEnabled.12",
        )
        assert bad_macro_ext.status_code == 415

        not_xlsx = _preview_upload(
            client,
            filename="not_xlsx.xlsx",
            content=(FIXTURES_DIR / "not_xlsx.xlsx").read_bytes(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        assert not_xlsx.status_code == 415

        zip_as_csv = _preview_upload(
            client,
            filename="spoof.csv",
            content=(FIXTURES_DIR / "formula.xlsx").read_bytes(),
        )
        assert zip_as_csv.status_code == 415

        cp1251_resp = _preview_upload(
            client,
            filename="cp1251.csv",
            content=(FIXTURES_DIR / "cp1251.csv").read_bytes(),
        )
        assert cp1251_resp.status_code == 422
        assert cp1251_resp.json()["error"]["code"] == "INVALID_ENCODING"

        bad_hdr_resp = _preview_upload(
            client,
            filename="bad_headers.csv",
            content=(FIXTURES_DIR / "bad_headers.csv").read_bytes(),
        )
        assert bad_hdr_resp.status_code == 422
        assert bad_hdr_resp.json()["error"]["code"] == "INVALID_HEADERS"

        for fixture_name, expected_code in (
            ("formula.xlsx", "XLSX_FORMULAS_FORBIDDEN"),
            ("xxe_doctype.xlsx", "XLSX_DOCTYPE_FORBIDDEN"),
            ("external_link.xlsx", "XLSX_EXTERNAL_LINKS_FORBIDDEN"),
            ("macro_vba.xlsx", "XLSX_MACROS_FORBIDDEN"),
        ):
            resp = _preview_upload(
                client,
                filename=fixture_name,
                content=(FIXTURES_DIR / fixture_name).read_bytes(),
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            assert resp.status_code == 422
            assert resp.json()["error"]["code"] == expected_code
            assert_matches_openapi("Error", resp.json())

        base_xlsx = _make_xlsx_bytes(
            [
                ["meter_id", "measured_at", "value"],
                [str(uuid4()), "2026-01-15T10:00:00Z", "10.5"],
            ]
        )
        bomb_buf = io.BytesIO()
        with (
            zipfile.ZipFile(io.BytesIO(base_xlsx), "r") as zin,
            zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zout,
        ):
            for item in zin.infolist():
                zout.writestr(item.filename, zin.read(item.filename))
            zout.writestr("xl/bloat.xml", b"<!--" + b"0" * (21 * 1024 * 1024) + b"-->")
        bomb_resp = _preview_upload(
            client,
            filename="bomb.xlsx",
            content=bomb_buf.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        assert bomb_resp.status_code == 422
        assert bomb_resp.json()["error"]["code"] == "XLSX_TOO_LARGE_UNCOMPRESSED"

        wide_row = [str(uuid4()), "2026-01-15T10:00:00Z", "10.5"] + ["" for _ in range(998)]
        wide_rows = [["meter_id", "measured_at", "value"]] + [wide_row for _ in range(101)]
        many_cells_xlsx = _make_xlsx_bytes(wide_rows)
        too_many_cells_resp = _preview_upload(
            client,
            filename="many_cells.xlsx",
            content=many_cells_xlsx,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        assert too_many_cells_resp.status_code == 422
        assert too_many_cells_resp.json()["error"]["code"] == "XLSX_TOO_MANY_CELLS"

        many_csv_lines = ["meter_id,measured_at,value"] + [
            f"{uuid4()},2026-01-15T10:00:00Z,10.5" for _ in range(5_001)
        ]
        too_many_rows_resp = _preview_upload(
            client,
            filename="too_many.csv",
            content="\n".join(many_csv_lines).encode("utf-8"),
        )
        assert too_many_rows_resp.status_code == 422
        assert too_many_rows_resp.json()["error"]["code"] == "TOO_MANY_ROWS"


def test_import_row_validation_no_scope_leak_and_monotonicity(
    test_settings: Settings,
) -> None:
    app, _clock, uow = build_imports_test_app(test_settings)
    snap = uow.read_snapshot()
    employee = next(u for u in snap.users if u.role_code == RoleCode.EMPLOYEE)
    foreign_branch = next(
        b for b in snap.branches if b.archived_at is None and b.id not in employee.branch_ids
    )
    elec = next(rt for rt in snap.resource_types if rt.code == "electricity")
    foreign_meter = next(
        m for m in snap.meters if m.archived_at is None and m.branch_id == foreign_branch.id
    )

    with TestClient(app) as client:
        admin = next(u for u in snap.users if u.role_code == RoleCode.NETWORK_OWNER)
        maint = next(u for u in snap.users if u.role_code == RoleCode.NETWORK_OWNER)
        login_as_user(client, admin.id)
        clean_branch_id = _create_clean_branch(client, snap, maint.id, "179981")
        patch_emp = client.patch(
            f"/api/v1/users/{employee.id}",
            json={"branch_ids": [str(clean_branch_id)]},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{employee.version}"'},
        )
        assert patch_emp.status_code == 200
        meter_id, meter_ver = _create_empty_meter(
            client,
            clean_branch_id,
            elec.id,
            installed_at="2026-01-01T00:00:00Z",
            initial_value="50",
        )
        login_as_user(client, employee.id)
        post_existing = client.post(
            "/api/v1/readings",
            json={
                "meter_id": str(meter_id),
                "measured_at": "2026-01-10T10:00:00Z",
                "value": "100.25",
                "source": "manual",
                "quality": "actual",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert post_existing.status_code == 201
        post_final = client.post(
            "/api/v1/readings",
            json={
                "meter_id": str(meter_id),
                "measured_at": "2026-02-20T00:00:00Z",
                "value": "200",
                "source": "manual",
                "quality": "actual",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert post_final.status_code == 201
        login_as_user(client, admin.id)
        retire_meter = client.patch(
            f"/api/v1/meters/{meter_id}",
            json={"retired_at": "2026-02-20T00:00:00Z"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{meter_ver}"'},
        )
        assert retire_meter.status_code == 200
        readings_before = len(uow.read_snapshot().meter_readings)

        login_as_user(client, employee.id)
        csv_rows = [
            "meter_id,measured_at,value",
            f"{meter_id},2026-01-15T10:00:00+03:00,120.500001",
            f"{meter_id},2026-01-16T10:00:00Z,119",
            f"{meter_id},2026-01-15T07:00:00Z,125",
            f"{meter_id},2026-01-10T10:00:00Z,110",
            f"{meter_id},2025-12-31T23:59:59Z,60",
            f"{meter_id},2026-02-21T00:00:00Z,200",
            f"{meter_id},2026-01-05T10:00:00Z,40",
            f'{meter_id},2026-01-18T10:00:00,"125,50"',
            f'{meter_id},2026-01-19T10:00:00Z,"125,50"',
            f"{meter_id},2026-01-20T10:00:00Z,125.1234567",
            f"{foreign_meter.id},2026-01-15T10:00:00Z,200",
            f"{uuid4()},2026-01-15T10:00:00Z,200",
        ]
        prev_resp = _preview_upload(
            client,
            filename="mixed.csv",
            content=("\ufeff" + "\n".join(csv_rows)).encode("utf-8"),
        )
        assert prev_resp.status_code == 201
        assert prev_resp.headers["ETag"] == '"1"'
        body = prev_resp.json()
        assert_matches_openapi("ImportPreview", body)
        assert body["valid_count"] == 1
        assert len(body["rows"]) == 1
        assert body["rows"][0]["source"] == "import"
        assert body["rows"][0]["quality"] == "actual"
        assert body["rows"][0]["measured_at"] == "2026-01-15T07:00:00Z"
        assert body["rows"][0]["value"] == "120.500001"

        codes_by_row = {(err["row"], err["field"]): err["code"] for err in body["errors"]}
        assert codes_by_row[(3, "value")] == "READING_DECREASE"
        assert codes_by_row[(4, "measured_at")] == "DUPLICATE_READING"
        assert codes_by_row[(5, "measured_at")] == "DUPLICATE_READING"
        assert codes_by_row[(6, "measured_at")] == "READING_BEFORE_INSTALL"
        assert codes_by_row[(7, "measured_at")] == "READING_AFTER_RETIRED"
        assert codes_by_row[(8, "value")] == "READING_BELOW_INITIAL"
        assert codes_by_row[(9, "measured_at")] == "MISSING_TIMEZONE"
        assert codes_by_row[(9, "value")] == "INVALID_DECIMAL"
        assert codes_by_row[(10, "value")] == "INVALID_DECIMAL"
        assert codes_by_row[(11, "value")] == "INVALID_DECIMAL"
        assert codes_by_row[(12, "meter_id")] == "GENERIC_NOT_FOUND"
        assert codes_by_row[(13, "meter_id")] == "GENERIC_NOT_FOUND"
        assert (
            next(e for e in body["errors"] if e["row"] == 12)["message"]
            == next(e for e in body["errors"] if e["row"] == 13)["message"]
        )
        assert len(uow.read_snapshot().meter_readings) == readings_before

        commit_err = client.post(
            f"/api/v1/imports/{body['id']}/commit",
            json={},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": str(uuid4()),
            },
        )
        assert commit_err.status_code == 422
        assert commit_err.json()["error"]["code"] == "IMPORT_HAS_ERRORS"
        assert len(uow.read_snapshot().meter_readings) == readings_before


def test_import_xlsx_commit_concurrency_ttl_scope_race_idempotency_and_restart(
    test_settings: Settings,
) -> None:
    app, clock, uow = build_imports_test_app(test_settings)
    snap = uow.read_snapshot()
    employee = next(u for u in snap.users if u.role_code == RoleCode.EMPLOYEE)
    admin = next(u for u in snap.users if u.role_code == RoleCode.NETWORK_OWNER)
    branch_id = employee.branch_ids[0]
    elec = next(rt for rt in snap.resource_types if rt.code == "electricity")

    with (
        TestClient(app) as admin_client,
        TestClient(app) as client,
        TestClient(app) as other_employee_client,
    ):
        maint = next(u for u in snap.users if u.role_code == RoleCode.NETWORK_OWNER)
        login_as_user(admin_client, admin.id)
        clean_branch_id = _create_clean_branch(admin_client, snap, maint.id, "179982")
        patch_emp = admin_client.patch(
            f"/api/v1/users/{employee.id}",
            json={"branch_ids": [str(clean_branch_id)]},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{employee.version}"'},
        )
        assert patch_emp.status_code == 200
        meter_id, _ = _create_empty_meter(
            admin_client,
            clean_branch_id,
            elec.id,
            installed_at="2026-01-01T00:00:00Z",
            initial_value="0",
            serial_number="XLSX-M-1",
        )

        login_as_user(client, employee.id)
        xlsx_bytes = _make_xlsx_bytes(
            [
                ["meter_id", "measured_at", "value"],
                [str(meter_id), "2026-01-10T10:00:00Z", Decimal("10.25")],
                [str(meter_id), "2026-01-12T10:00:00Z", "25.5"],
            ],
            extra_sheet=True,
        )
        prev_key = uuid4()
        other_employee = admin_client.post(
            "/api/v1/users",
            json={
                **new_credentials(),
                "display_name": "Второй тестовый сотрудник",
                "role_code": "employee",
                "branch_ids": [str(branch_id)],
                "region_ids": [],
                "active": True,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert other_employee.status_code == 201
        login_as_user(other_employee_client, UUID(other_employee.json()["id"]))

        prev1 = _preview_upload(
            client,
            filename="valid.xlsx",
            content=xlsx_bytes,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            idempotency_key=prev_key,
        )
        assert prev1.status_code == 201
        preview_data = prev1.json()
        assert_matches_openapi("ImportPreview", preview_data)
        assert preview_data["valid_count"] == 2
        assert preview_data["errors"] == []

        prev_replay = _preview_upload(
            client,
            filename="valid.xlsx",
            content=xlsx_bytes,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            idempotency_key=prev_key,
        )
        assert prev_replay.status_code == 201
        assert prev_replay.json()["id"] == preview_data["id"]

        prev_conflict = _preview_upload(
            client,
            filename="other.csv",
            content=b"meter_id,measured_at,value\n",
            idempotency_key=prev_key,
        )
        assert prev_conflict.status_code == 409
        assert prev_conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

        foreign_commit = other_employee_client.post(
            f"/api/v1/imports/{preview_data['id']}/commit",
            json={},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": str(uuid4()),
            },
        )
        assert foreign_commit.status_code == 404

        missing_if_match = client.post(
            f"/api/v1/imports/{preview_data['id']}/commit",
            json={},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert missing_if_match.status_code == 428

        bad_body = client.post(
            f"/api/v1/imports/{preview_data['id']}/commit",
            json={"extra": 1},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": str(uuid4()),
            },
        )
        assert bad_body.status_code == 422

        stale_etag = client.post(
            f"/api/v1/imports/{preview_data['id']}/commit",
            json={},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"99"',
                "Idempotency-Key": str(uuid4()),
            },
        )
        assert stale_etag.status_code == 412

        commit_key = uuid4()
        commit_ok = client.post(
            f"/api/v1/imports/{preview_data['id']}/commit",
            json={},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": str(commit_key),
            },
        )
        assert commit_ok.status_code == 200, commit_ok.text
        result_body = commit_ok.json()
        assert_matches_openapi("ImportResult", result_body)
        assert result_body["import_id"] == preview_data["id"]
        assert result_body["created_count"] == 2

        commit_replay = client.post(
            f"/api/v1/imports/{preview_data['id']}/commit",
            json={},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": str(commit_key),
            },
        )
        assert commit_replay.status_code == 200
        assert commit_replay.json() == result_body

        recommit_new_key = client.post(
            f"/api/v1/imports/{preview_data['id']}/commit",
            json={},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"2"',
                "Idempotency-Key": str(uuid4()),
            },
        )
        assert recommit_new_key.status_code == 409
        assert recommit_new_key.json()["error"]["code"] == "IMPORT_ALREADY_COMMITTED"

        ttl_csv = f"meter_id,measured_at,value\n{meter_id},2026-01-13T10:00:00Z,30\n".encode()
        ttl_prev = _preview_upload(client, filename="ttl.csv", content=ttl_csv).json()
        clock.advance(minutes=31)
        expired_commit = client.post(
            f"/api/v1/imports/{ttl_prev['id']}/commit",
            json={},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": str(uuid4()),
            },
        )
        assert expired_commit.status_code == 409
        assert expired_commit.json()["error"]["code"] == "IMPORT_EXPIRED"

        compat_csv = f"meter_id,measured_at,value\n{meter_id},2026-01-20T10:00:00Z,50\n".encode()
        compat_prev = _preview_upload(client, filename="compat_race.csv", content=compat_csv).json()
        r_compat = client.post(
            "/api/v1/readings",
            json={
                "meter_id": str(meter_id),
                "measured_at": "2026-01-17T10:00:00Z",
                "value": "40",
                "source": "manual",
                "quality": "actual",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert r_compat.status_code == 201
        snap_before_compat_fail = uow.read_snapshot()
        compat_stale_commit = client.post(
            f"/api/v1/imports/{compat_prev['id']}/commit",
            json={},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": str(uuid4()),
            },
        )
        assert compat_stale_commit.status_code == 409
        assert compat_stale_commit.json()["error"]["code"] == "IMPORT_STALE"
        snap_after_compat_fail = uow.read_snapshot()
        assert snap_after_compat_fail.revision == snap_before_compat_fail.revision
        assert len(snap_after_compat_fail.meter_readings) == len(
            snap_before_compat_fail.meter_readings
        )
        assert len(snap_after_compat_fail.audit_logs) == len(snap_before_compat_fail.audit_logs)
        assert snap_after_compat_fail.import_previews == snap_before_compat_fail.import_previews

        commit_replay_later = client.post(
            f"/api/v1/imports/{preview_data['id']}/commit",
            json={},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": str(commit_key),
            },
        )
        assert commit_replay_later.status_code == 200
        assert commit_replay_later.json() == result_body

        race_csv = f"meter_id,measured_at,value\n{meter_id},2026-01-21T10:00:00Z,50\n".encode()
        race_prev = _preview_upload(client, filename="race.csv", content=race_csv).json()
        r_conflict = client.post(
            "/api/v1/readings",
            json={
                "meter_id": str(meter_id),
                "measured_at": "2026-01-18T10:00:00Z",
                "value": "70",
                "source": "manual",
                "quality": "actual",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert r_conflict.status_code == 201
        stale_commit = client.post(
            f"/api/v1/imports/{race_prev['id']}/commit",
            json={},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": str(uuid4()),
            },
        )
        assert stale_commit.status_code == 409
        assert stale_commit.json()["error"]["code"] == "IMPORT_STALE"

        scope_csv = f"meter_id,measured_at,value\n{meter_id},2026-01-25T10:00:00Z,80\n".encode()
        scope_prev = _preview_upload(client, filename="scope.csv", content=scope_csv).json()
        other_branch = next(
            b
            for b in snap.branches
            if b.archived_at is None and b.id not in (branch_id, clean_branch_id)
        )
        user_path = f"/api/v1/users/{employee.id}"
        user_etag = admin_client.get(user_path).headers["etag"]
        patch_user = admin_client.patch(
            user_path,
            json={"branch_ids": [str(other_branch.id)]},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": user_etag},
        )
        assert patch_user.status_code == 200
        login_as_user(client, employee.id)
        scope_stale_commit = client.post(
            f"/api/v1/imports/{scope_prev['id']}/commit",
            json={},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": str(uuid4()),
            },
        )
        assert scope_stale_commit.status_code == 409
        assert scope_stale_commit.json()["error"]["code"] == "IMPORT_STALE"

    restarted_app, _clock2, _uow2 = build_imports_test_app(
        test_settings,
        clock=clock,
        seed_initial=False,
    )
    with TestClient(restarted_app) as restarted_client:
        login_as_user(restarted_client, admin.id)
        readings_resp = restarted_client.get(f"/api/v1/readings?meter_id={meter_id}&limit=10")
        assert readings_resp.status_code == 200
        items = readings_resp.json()["items"]
        imported_items = [item for item in items if item["source"] == "import"]
        assert len(imported_items) == 2
        assert {item["value"] for item in imported_items} == {"10.25", "25.5"}
        assert all(item["quality"] == "actual" for item in imported_items)
