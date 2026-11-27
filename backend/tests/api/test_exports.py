import csv
import io
import json
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import unquote
from uuid import UUID, uuid4

import jsonschema
import openpyxl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from legacy_seed.config import DEFAULT_AS_OF_ISO
from legacy_seed.generator import build_seed_snapshot

from app.api.auth import router as auth_router
from app.api.errors import register_domain_exception_handlers
from app.api.routes.branches import router as branches_router
from app.api.routes.exports import router as exports_router
from app.api.routes.maintenance import router as maintenance_router
from app.api.routes.resources import router as resources_router
from app.config import Settings
from app.domain.access_scope import AccessScope
from app.domain.clock import ensure_utc
from app.domain.common import (
    HeatingKind,
    ReadSnapshot,
    RoleCode,
    TaskRecord,
    TaskStatus,
)
from app.domain.reporting import ReportColumn, ReportDataset, ReportQuery, ReportTable
from app.main import create_app
from app.storage.json_uow import JsonUnitOfWork

pytestmark = pytest.mark.api

PROJECT_ROOT = Path(__file__).resolve().parents[3]
OPENAPI_PATH = PROJECT_ROOT / "contracts" / "openapi.json"
ALLOWED_ORIGIN = "http://127.0.0.1:5173"


class MutableClock:
    def __init__(self, initial_time: datetime) -> None:
        self.current_time = ensure_utc(initial_time)

    def now(self) -> datetime:
        return self.current_time

    def advance(self, **kwargs: int) -> datetime:
        self.current_time = self.current_time + timedelta(**kwargs)
        return self.current_time


class FakeReportingService:
    def __init__(self, row_count_override: int | None = None) -> None:
        self.calls: list[tuple[ReportDataset, ReportQuery, AccessScope]] = []
        self.row_count_override = row_count_override

    def build(
        self,
        dataset: ReportDataset,
        query: ReportQuery,
        scope: AccessScope,
        snapshot: ReadSnapshot,
    ) -> ReportTable:
        self.calls.append((dataset, query, scope))
        columns = [
            ReportColumn(key="branch_id", label="ID отделения", kind="text"),
            ReportColumn(key="postal_code", label="Индекс", kind="text"),
            ReportColumn(key="branch_name", label="Название", kind="text"),
            ReportColumn(key="delta_pct", label="Отклонение, %", kind="decimal"),
            ReportColumn(key="rank", label="Ранг", kind="integer"),
            ReportColumn(key="is_leader", label="Лидер", kind="boolean"),
        ]
        if self.row_count_override is not None:
            rows: list[dict[str, str | int | bool | None]] = [
                {
                    "branch_id": str(uuid4()),
                    "postal_code": f"0{idx:05d}",
                    "branch_name": f"Branch {idx}",
                    "delta_pct": "-1.25",
                    "rank": idx + 1,
                    "is_leader": idx % 2 == 0,
                }
                for idx in range(self.row_count_override)
            ]
            return ReportTable(
                columns=columns,
                rows=rows,
                source_revision=snapshot.revision,
                metadata={"dataset": dataset},
            )

        scoped_branches = [
            b
            for b in snapshot.branches
            if b.archived_at is None and scope.allows_branch_id(b.id)
        ]
        rows = []
        for idx, branch in enumerate(scoped_branches):
            if idx == 0:
                delta_val: str | None = "-15.75"
                name_val = "=CMD|'/C calc'!A0"
            elif idx == 1:
                delta_val = None
                name_val = "@SUM(A1:A2)"
            else:
                delta_val = "4.5"
                name_val = branch.address
            rows.append(
                {
                    "branch_id": str(branch.id),
                    "postal_code": "012345" if idx == 0 else branch.postal_code,
                    "branch_name": name_val,
                    "delta_pct": delta_val,
                    "rank": idx + 1,
                    "is_leader": idx == 0,
                }
            )
        return ReportTable(
            columns=columns,
            rows=rows,
            source_revision=snapshot.revision,
            metadata={"dataset": dataset, "month": query.month},
        )


def _load_openapi_spec() -> dict[str, Any]:
    with OPENAPI_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def assert_matches_openapi(schema_name: str, payload: Any) -> None:
    spec = _load_openapi_spec()
    schema = {"$ref": f"#/components/schemas/{schema_name}", **spec}
    validator_cls = jsonschema.validators.validator_for(spec)
    validator_cls(schema).validate(payload)


def build_exports_test_app(
    settings: Settings,
    *,
    reporting_service: Any = None,
) -> tuple[FastAPI, MutableClock, JsonUnitOfWork]:
    default_time = datetime.fromisoformat(DEFAULT_AS_OF_ISO.replace("Z", "+00:00"))
    active_clock = MutableClock(default_time)
    assert settings.state_file is not None
    uow = JsonUnitOfWork(settings.state_file, clock=active_clock)
    snapshot, _ = build_seed_snapshot(as_of=active_clock.now())
    uow.write_initial_snapshot(snapshot)
    app = create_app(settings)
    app.state.clock = active_clock
    app.state.reporting_service = reporting_service
    register_domain_exception_handlers(app)
    for router in (
        auth_router,
        branches_router,
        resources_router,
        maintenance_router,
        exports_router,
    ):
        app.include_router(router)
    return app, active_clock, uow


def login_as_user(client: TestClient, user_id: UUID) -> None:
    resp = client.post(
        "/api/v1/auth/demo-session",
        json={"user_id": str(user_id)},
        headers={"Origin": ALLOWED_ORIGIN},
    )
    assert resp.status_code == 200


def _parse_csv_response(content: bytes) -> list[list[str]]:
    assert content.startswith(b"\xef\xbb\xbf")
    text = content.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(text), delimiter=","))


def test_exports_auth_validation_pagination_forbidden_and_missing_reporting(
    test_settings: Settings,
) -> None:
    app, _clock, uow = build_exports_test_app(test_settings, reporting_service=None)
    snap = uow.read_snapshot()
    manager = next(u for u in snap.users if u.role_code == RoleCode.MANAGER)
    elec = next(rt for rt in snap.resource_types if rt.code == "electricity")
    branch = next(b for b in snap.branches if b.archived_at is None)
    region = snap.regions[0]
    other_region_settlement = next(
        s for s in snap.settlements if s.region_id != region.id
    )

    with TestClient(app) as client:
        unauth = client.get("/api/v1/exports/branches?format=csv")
        assert unauth.status_code == 401
        assert_matches_openapi("Error", unauth.json())

        login_as_user(client, manager.id)

        with_limit = client.get("/api/v1/exports/branches?format=csv&limit=10")
        assert with_limit.status_code == 422
        assert with_limit.json()["error"]["code"] == "PAGINATION_NOT_ALLOWED"
        assert_matches_openapi("Error", with_limit.json())

        with_offset = client.get("/api/v1/exports/branches?format=xlsx&offset=0")
        assert with_offset.status_code == 422
        assert with_offset.json()["error"]["code"] == "PAGINATION_NOT_ALLOWED"

        bad_sort = client.get("/api/v1/exports/branches?format=csv&sort=not_allowed")
        assert bad_sort.status_code == 422

        missing_month = client.get("/api/v1/exports/consumption?format=csv")
        assert missing_month.status_code == 422
        assert missing_month.json()["error"]["code"] == "MISSING_MONTH"

        incomplete_lb = client.get(
            "/api/v1/exports/leaderboard?format=csv&month=2026-01&level=country"
        )
        assert incomplete_lb.status_code == 422
        assert incomplete_lb.json()["error"]["code"] == "MISSING_RANK_PARAMS"

        missing_region = client.get(
            f"/api/v1/exports/leaderboard?format=csv&month=2026-01&level=region"
            f"&resource_id={elec.code}&metric=intensity_area&cohort_branch_id={branch.id}"
        )
        assert missing_region.status_code == 422
        assert missing_region.json()["error"]["code"] == "MISSING_REGION_ID"

        missing_city = client.get(
            f"/api/v1/exports/leaderboard?format=csv&month=2026-01&level=city"
            f"&resource_id={elec.code}&metric=intensity_area&cohort_branch_id={branch.id}"
        )
        assert missing_city.status_code == 422
        assert missing_city.json()["error"]["code"] == "MISSING_SETTLEMENT_ID"

        mismatch_geo = client.get(
            f"/api/v1/exports/leaderboard?format=csv&month=2026-01&level=city"
            f"&resource_id={elec.code}&metric=intensity_area&cohort_branch_id={branch.id}"
            f"&region_id={region.id}&settlement_id={other_region_settlement.id}"
        )
        assert mismatch_geo.status_code == 422
        assert mismatch_geo.json()["error"]["code"] == "INCOMPATIBLE_GEOGRAPHY"

        unwired_consumption = client.get("/api/v1/exports/consumption?format=csv&month=2026-01")
        assert unwired_consumption.status_code == 503
        assert unwired_consumption.json()["error"]["code"] == "REPORTING_UNAVAILABLE"
        assert_matches_openapi("Error", unwired_consumption.json())

        unwired_lb = client.get(
            f"/api/v1/exports/leaderboard?format=xlsx&month=2026-01&level=country"
            f"&resource_id={elec.code}&metric=intensity_area&cohort_branch_id={branch.id}"
        )
        assert unwired_lb.status_code == 503


def test_exports_scope_isolation_filter_parity_formula_protection_and_formats(
    test_settings: Settings,
) -> None:
    fake_reporting = FakeReportingService()
    app, _clock, uow = build_exports_test_app(test_settings, reporting_service=fake_reporting)
    snap = uow.read_snapshot()
    manager = next(u for u in snap.users if u.role_code == RoleCode.MANAGER)
    employee = next(u for u in snap.users if u.role_code == RoleCode.EMPLOYEE)
    owned_branch = next(b for b in snap.branches if b.id == employee.branch_ids[0])
    foreign_branch = next(
        b for b in snap.branches if b.archived_at is None and b.id not in employee.branch_ids
    )
    maint_type = snap.maintenance_types[0]

    mutated_branches = tuple(
        replace(b, address="=EVIL_ADDR(1,2)") if b.id == owned_branch.id else b
        for b in snap.branches
    )
    now_utc = snap.generated_at
    injected_tasks = tuple(
        TaskRecord(
            id=uuid4(),
            version=1,
            created_at=now_utc,
            updated_at=now_utc,
            archived_at=None,
            branch_id=owned_branch.id,
            maintenance_type_id=maint_type.id,
            title=prefix,
            assigned_user_id=employee.id,
            contractor_id=None,
            due_at=now_utc + timedelta(days=idx + 1),
            status=TaskStatus.PLANNED,
            recurrence_days=30 if idx == 0 else None,
            series_id=uuid4() if idx == 0 else None,
            occurrence_date=(now_utc + timedelta(days=idx + 1)).date(),
        )
        for idx, prefix in enumerate(
            ("+EVIL_TASK", "-2+3", "@EXEC", "\tTAB_TASK", "\rCR_TASK", "\nLF_TASK")
        )
    )
    uow.write_initial_snapshot(
        replace(
            snap,
            branches=mutated_branches,
            maintenance_tasks=snap.maintenance_tasks + injected_tasks,
        ),
        allow_overwrite=True,
    )

    with TestClient(app) as client:
        login_as_user(client, employee.id)

        branches_csv = client.get("/api/v1/exports/branches?format=csv&sort=-postal_code")
        assert branches_csv.status_code == 200
        assert branches_csv.headers["content-type"].startswith("text/csv")
        assert branches_csv.headers["cache-control"] == "private, no-store"
        assert branches_csv.headers["x-content-type-options"] == "nosniff"
        cd = branches_csv.headers["content-disposition"]
        assert cd.startswith('attachment; filename="pochta-branches.csv"')
        assert "filename*=UTF-8''" in cd
        assert "отделения" in unquote(cd.split("filename*=UTF-8''", 1)[1])

        csv_rows = _parse_csv_response(branches_csv.content)
        assert len(csv_rows) == len(employee.branch_ids) + 1
        exported_branch_ids = {row[0] for row in csv_rows[1:]}
        assert str(owned_branch.id) in exported_branch_ids
        assert str(foreign_branch.id) not in exported_branch_ids
        owned_csv_row = next(row for row in csv_rows[1:] if row[0] == str(owned_branch.id))
        assert owned_csv_row[2] == "'=EVIL_ADDR(1,2)"

        tasks_xlsx = client.get("/api/v1/exports/tasks?format=xlsx&status=planned")
        assert tasks_xlsx.status_code == 200
        assert (
            tasks_xlsx.headers["content-type"]
            == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        with zipfile.ZipFile(io.BytesIO(tasks_xlsx.content), "r") as zf:
            xml_texts: list[str] = []
            sheet_ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
            for name in zf.namelist():
                if not name.endswith(".xml"):
                    continue
                root = ET.fromstring(zf.read(name))
                if name.startswith("xl/worksheets/"):
                    assert not root.findall(f".//{sheet_ns}f")
                for elem in root.iter():
                    if (elem.tag.endswith("}t") or elem.tag == "t") and elem.text is not None:
                        xml_texts.append(elem.text)
            assert any(t in ("'\rCR_TASK", "'\nCR_TASK") for t in xml_texts)
            assert any(t in ("'\nLF_TASK", "'\r\nLF_TASK") for t in xml_texts)

        wb = openpyxl.load_workbook(io.BytesIO(tasks_xlsx.content), data_only=False)
        try:
            ws = wb.active
            assert ws is not None
            xlsx_rows = list(ws.iter_rows(values_only=False))
            assert len(xlsx_rows) >= 6
            titles = {str(r[3].value) for r in xlsx_rows[1:]}
            assert "'+EVIL_TASK" in titles
            assert "'-2+3" in titles
            assert "'@EXEC" in titles
            assert "'\tTAB_TASK" in titles
            assert any(t in ("'\nLF_TASK", "'\r\nLF_TASK") for t in titles)
            assert any(t in ("'\rCR_TASK", "'\nCR_TASK") for t in titles)
            for r in xlsx_rows[1:]:
                assert r[0].data_type == "s"
                assert r[2].data_type == "s"
                assert r[3].data_type == "s"
                if r[3].value == "'+EVIL_TASK":
                    assert r[8].value == 30
        finally:
            wb.close()

        tasks_csv = client.get("/api/v1/exports/tasks?format=csv&status=planned")
        assert tasks_csv.status_code == 200
        assert b"'\rCR_TASK" in tasks_csv.content
        assert b"'\nLF_TASK" in tasks_csv.content
        tasks_csv_rows = _parse_csv_response(tasks_csv.content)
        csv_titles = {row[3] for row in tasks_csv_rows[1:]}
        assert "'\rCR_TASK" in csv_titles
        assert "'\nLF_TASK" in csv_titles
        assert "'+EVIL_TASK" in csv_titles
        assert "'-2+3" in csv_titles
        assert "'@EXEC" in csv_titles
        assert "'\tTAB_TASK" in csv_titles

        readings_list = client.get("/api/v1/readings?sort=-measured_at&limit=100").json()
        readings_csv = client.get("/api/v1/exports/readings?format=csv&sort=-measured_at")
        assert readings_csv.status_code == 200
        r_rows = _parse_csv_response(readings_csv.content)
        assert len(r_rows) == readings_list["total"] + 1
        assert [row[0] for row in r_rows[1:]] == [item["id"] for item in readings_list["items"]]

        lb_xlsx = client.get(
            f"/api/v1/exports/leaderboard?format=xlsx&month=2026-01&level=country"
            f"&resource_id=electricity&metric=deviation_pct&cohort_branch_id={owned_branch.id}"
            f"&direction=attention"
        )
        assert lb_xlsx.status_code == 200
        assert len(fake_reporting.calls) == 1
        called_dataset, called_query, called_scope = fake_reporting.calls[0]
        assert called_dataset == "leaderboard"
        assert called_query.month == "2026-01"
        assert called_query.direction == "attention"
        assert called_scope.user_id == employee.id

        lb_wb = openpyxl.load_workbook(io.BytesIO(lb_xlsx.content), data_only=False)
        try:
            lb_ws = lb_wb.active
            assert lb_ws is not None
            lb_rows = list(lb_ws.iter_rows(values_only=False))
            assert len(lb_rows) == len(employee.branch_ids) + 1
            data_row = lb_rows[1]
            assert data_row[1].data_type == "s"
            assert data_row[1].value == "012345"
            assert data_row[2].value == "'=CMD|'/C calc'!A0"
            assert data_row[2].data_type == "s"
            assert data_row[3].value == -15.75
            assert data_row[3].data_type == "n"
            assert data_row[4].value == 1
            assert isinstance(data_row[5].value, bool)
        finally:
            lb_wb.close()

        lb_csv = client.get("/api/v1/exports/consumption?format=csv&month=2026-01")
        assert lb_csv.status_code == 200
        c_rows = _parse_csv_response(lb_csv.content)
        assert c_rows[1][2] == "'=CMD|'/C calc'!A0"
        assert c_rows[1][3] == "-15.75"

        login_as_user(client, manager.id)
        manager_csv = client.get("/api/v1/exports/consumption?format=csv&month=2026-01")
        assert manager_csv.status_code == 200
        mgr_rows = _parse_csv_response(manager_csv.content)
        assert mgr_rows[2][2] == "'@SUM(A1:A2)"
        assert mgr_rows[2][3] == ""


def test_exports_over_100_rows_without_pagination_and_10000_row_limit(
    test_settings: Settings,
) -> None:
    app, _clock, uow = build_exports_test_app(
        test_settings,
        reporting_service=FakeReportingService(row_count_override=10_001),
    )
    snap = uow.read_snapshot()
    manager = next(u for u in snap.users if u.role_code == RoleCode.MANAGER)
    settlement = snap.settlements[0]
    branch_type = snap.branch_types[0]
    maint = next(u for u in snap.users if u.role_code == RoleCode.MAINTENANCE and u.region_ids)

    base_branch = next(b for b in snap.branches if b.archived_at is None)
    if len([b for b in snap.branches if b.archived_at is None]) <= 100:
        required_needed = 105 - len([b for b in snap.branches if b.archived_at is None])
        extra_branches = []
        for idx in range(required_needed):
            extra_branches.append(
                replace(
                    base_branch,
                    id=uuid4(),
                    postal_code=f"99{idx:04d}",
                    address=f"Улица Тестовая {idx}",
                    settlement_id=settlement.id,
                    branch_type_id=branch_type.id,
                    responsible_user_ids=(maint.id,),
                    heating_kind=HeatingKind.CENTRAL,
                    photo_ids=(),
                )
            )
        uow.write_initial_snapshot(
            replace(snap, branches=snap.branches + tuple(extra_branches)),
            allow_overwrite=True,
        )

    with TestClient(app) as client:
        login_as_user(client, manager.id)

        limit_resp = client.get("/api/v1/exports/consumption?format=csv&month=2026-01")
        assert limit_resp.status_code == 422
        assert limit_resp.json()["error"]["code"] == "EXPORT_LIMIT"
        assert_matches_openapi("Error", limit_resp.json())

        all_branches_csv = client.get("/api/v1/exports/branches?format=csv")
        assert all_branches_csv.status_code == 200
        rows = _parse_csv_response(all_branches_csv.content)
        assert len(rows) >= 106
