import csv
import io
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.domain.calculations import calculate_delta
from app.domain.clock import FixedClock, parse_utc_datetime
from app.main import create_app
from app.seed.config import DEFAULT_AS_OF_ISO, DEFAULT_SEED
from app.seed.generator import build_seed_snapshot
from app.storage.json_uow import JsonUnitOfWork

ALLOWED_ORIGIN = "http://127.0.0.1:5173"
AS_OF = parse_utc_datetime(DEFAULT_AS_OF_ISO)


def _headers(*, idempotency: bool = True, etag: str | None = None) -> dict[str, str]:
    headers = {"Origin": ALLOWED_ORIGIN}
    if idempotency:
        headers["Idempotency-Key"] = str(uuid4())
    if etag is not None:
        headers["If-Match"] = etag
    return headers


def _seed_app(test_settings: Settings) -> tuple[Any, dict[str, str]]:
    assert test_settings.state_file is not None
    snapshot, manifest = build_seed_snapshot(seed=DEFAULT_SEED, as_of=AS_OF)
    uow = JsonUnitOfWork(test_settings.state_file, clock=FixedClock(AS_OF))
    uow.write_initial_snapshot(snapshot)
    app = create_app(test_settings)
    app.state.clock = FixedClock(AS_OF)
    return app, manifest.scenario_ids


def _login_role(client: TestClient, role_code: str) -> dict[str, Any]:
    users = client.get("/api/v1/auth/demo-users").json()["items"]
    account = next(item for item in users if item["role_code"] == role_code)
    resp = client.post(
        "/api/v1/auth/demo-session",
        json={"user_id": account["id"]},
        headers=_headers(idempotency=False),
    )
    assert resp.status_code == 200
    return resp.json()["user"]


def _login_user_id(client: TestClient, user_id: str) -> None:
    resp = client.post(
        "/api/v1/auth/demo-session",
        json={"user_id": user_id},
        headers=_headers(idempotency=False),
    )
    assert resp.status_code == 200


def _required_branch_custom_values(client: TestClient) -> list[dict[str, Any]]:
    defs = client.get("/api/v1/custom-fields?entity_type=branch&limit=100&offset=0").json()["items"]
    defaults: dict[str, Any] = {
        "boolean": True,
        "text": "ok",
        "number": "1",
        "date": "2026-10-01",
    }
    return [
        {"definition_id": item["id"], "value": defaults[item["value_type"]]}
        for item in defs
        if item["required"] and item["archived_at"] is None
    ]


def _create_branch(
    client: TestClient,
    *,
    settlement_id: str,
    branch_type_id: str,
    postal_code: str,
    custom_values: list[dict[str, Any]],
    area_m2: str = "100",
    weekly_open_hours: str = "40",
    timezone: str = "UTC",
    responsible_user_ids: list[str] | None = None,
) -> dict[str, Any]:
    resp = client.post(
        "/api/v1/branches",
        json={
            "postal_code": postal_code,
            "settlement_id": settlement_id,
            "branch_type_id": branch_type_id,
            "address": f"ул. Приёмочная, {postal_code}",
            "area_m2": area_m2,
            "floors": 1,
            "weekly_open_hours": weekly_open_hours,
            "timezone": timezone,
            "schedule": [{"weekday": 1, "open": "09:00", "close": "18:00"}],
            "responsible_user_ids": responsible_user_ids or [],
            "heating_kind": "central",
            "custom_values": custom_values,
        },
        headers=_headers(),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_meter(
    client: TestClient,
    *,
    branch_id: str,
    resource_type_id: str,
    multiplier: str = "1",
    installed_at: str = "2026-08-01T00:00:00Z",
    retired_at: str | None = None,
    replacement_of_id: str | None = None,
    serial_number: str | None = None,
) -> dict[str, Any]:
    resp = client.post(
        "/api/v1/meters",
        json={
            "branch_id": branch_id,
            "resource_type_id": resource_type_id,
            "serial_number": serial_number or f"M-{uuid4().hex[:8]}",
            "multiplier": multiplier,
            "installed_at": installed_at,
            "retired_at": retired_at,
            "initial_value": "0",
            "replacement_of_id": replacement_of_id,
            "equipment_id": None,
        },
        headers=_headers(),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_reading(
    client: TestClient,
    *,
    meter_id: str,
    measured_at: str,
    value: str,
    quality: str = "actual",
) -> dict[str, Any]:
    resp = client.post(
        "/api/v1/readings",
        json={
            "meter_id": meter_id,
            "measured_at": measured_at,
            "value": value,
            "source": "manual",
            "quality": quality,
        },
        headers=_headers(),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_tariff(
    client: TestClient,
    *,
    branch_id: str,
    resource_type_id: str,
    valid_from: str,
    valid_to: str | None,
    price_per_unit: str,
) -> dict[str, Any]:
    resp = client.post(
        "/api/v1/tariffs",
        json={
            "branch_id": branch_id,
            "resource_type_id": resource_type_id,
            "valid_from": valid_from,
            "valid_to": valid_to,
            "price_per_unit": price_per_unit,
            "currency": "RUB",
        },
        headers=_headers(),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _set_visitors(
    client: TestClient,
    *,
    branch_id: str,
    month: str,
    visitors: int,
) -> None:
    resp = client.post(
        "/api/v1/visitors",
        json={"branch_id": branch_id, "month": month, "visitors": visitors},
        headers=_headers(),
    )
    assert resp.status_code == 201, resp.text


@pytest.mark.contract
def test_acceptance_calculation_control_examples_and_historical_lock(
    test_settings: Settings,
) -> None:
    app, _ = _seed_app(test_settings)
    with TestClient(app) as client:
        admin = _login_role(client, "admin")
        settlements = client.get("/api/v1/settlements?limit=100&offset=0").json()["items"]
        settlement_id = settlements[0]["id"]
        res_items = client.get("/api/v1/catalogs/resource-types?limit=100&offset=0").json()["items"]
        resources = {r["code"]: r["id"] for r in res_items}
        elec_id = resources["electricity"]
        water_id = resources["water"]
        req_custom_values = _required_branch_custom_values(client)

        iso_type = client.post(
            "/api/v1/catalogs/branch-types",
            json={"code": f"acc_{uuid4().hex[:6]}", "name": "Приёмочный тип", "active": True},
            headers=_headers(),
        )
        assert iso_type.status_code == 201
        branch_type_id = iso_type.json()["id"]

        b_ctrl = _create_branch(
            client,
            settlement_id=settlement_id,
            branch_type_id=branch_type_id,
            postal_code="910001",
            custom_values=req_custom_values,
            area_m2="100",
            responsible_user_ids=[admin["id"]],
        )
        m_ctrl = _create_meter(
            client,
            branch_id=b_ctrl["id"],
            resource_type_id=elec_id,
            multiplier="2",
            installed_at="2026-09-01T00:00:00Z",
        )
        _create_tariff(
            client,
            branch_id=b_ctrl["id"],
            resource_type_id=elec_id,
            valid_from="2026-09-01T00:00:00Z",
            valid_to=None,
            price_per_unit="6",
        )
        _create_reading(
            client, meter_id=m_ctrl["id"], measured_at="2026-09-01T00:00:00Z", value="1000"
        )
        _create_reading(
            client, meter_id=m_ctrl["id"], measured_at="2026-10-01T00:00:00Z", value="1000"
        )
        _create_reading(
            client, meter_id=m_ctrl["id"], measured_at="2026-11-01T00:00:00Z", value="1250"
        )
        m_water = _create_meter(
            client,
            branch_id=b_ctrl["id"],
            resource_type_id=water_id,
            multiplier="1",
            installed_at="2026-10-01T00:00:00Z",
        )
        _create_tariff(
            client,
            branch_id=b_ctrl["id"],
            resource_type_id=water_id,
            valid_from="2026-10-01T00:00:00Z",
            valid_to=None,
            price_per_unit="10",
        )
        _create_reading(
            client, meter_id=m_water["id"], measured_at="2026-10-01T00:00:00Z", value="10"
        )
        _create_reading(
            client, meter_id=m_water["id"], measured_at="2026-11-01T00:00:00Z", value="20"
        )
        _set_visitors(client, branch_id=b_ctrl["id"], month="2026-10", visitors=0)

        ctrl_cons = client.get(
            f"/api/v1/analytics/consumption?branch_id={b_ctrl['id']}&month=2026-10"
        ).json()["items"]
        elec_row = next(r for r in ctrl_cons if r["resource_id"] == elec_id)
        water_row = next(r for r in ctrl_cons if r["resource_id"] == water_id)
        assert Decimal(elec_row["quantity"]) == Decimal("500")
        assert Decimal(elec_row["cost_rub"]) == Decimal("3000.00")
        assert Decimal(elec_row["intensity_area"]) == Decimal("5")
        assert water_row["intensity_visitors"] is None
        assert water_row["reason"] == "zero_visitors"

        dash_prev_zero = client.get(
            f"/api/v1/analytics/dashboard?branch_id={b_ctrl['id']}&month=2026-10"
        ).json()
        assert Decimal(dash_prev_zero["total_cost_rub"]) == Decimal("3100.00")
        assert calculate_delta(Decimal("500"), Decimal("0")) == (Decimal("500"), None)

        locked_patch = client.patch(
            f"/api/v1/branches/{b_ctrl['id']}",
            json={"area_m2": "120"},
            headers=_headers(etag=f'"{b_ctrl["version"]}"'),
        )
        assert locked_patch.status_code == 409
        assert locked_patch.json()["error"]["code"] == "HISTORICAL_DIMENSION_LOCKED"

        b_split = _create_branch(
            client,
            settlement_id=settlement_id,
            branch_type_id=branch_type_id,
            postal_code="910002",
            custom_values=req_custom_values,
        )
        m_split = _create_meter(
            client,
            branch_id=b_split["id"],
            resource_type_id=elec_id,
            installed_at="2026-10-01T00:00:00Z",
        )
        _create_tariff(
            client,
            branch_id=b_split["id"],
            resource_type_id=elec_id,
            valid_from="2026-10-01T00:00:00Z",
            valid_to="2026-10-16T00:00:00Z",
            price_per_unit="5",
        )
        _create_tariff(
            client,
            branch_id=b_split["id"],
            resource_type_id=elec_id,
            valid_from="2026-10-16T00:00:00Z",
            valid_to=None,
            price_per_unit="6",
        )
        _create_reading(
            client, meter_id=m_split["id"], measured_at="2026-10-01T00:00:00Z", value="100"
        )
        _create_reading(
            client, meter_id=m_split["id"], measured_at="2026-11-01T00:00:00Z", value="200"
        )
        no_bnd = client.get(
            f"/api/v1/analytics/consumption?branch_id={b_split['id']}&month=2026-10"
        ).json()["items"][0]
        assert Decimal(no_bnd["quantity"]) == Decimal("100")
        assert no_bnd["cost_rub"] is None
        assert no_bnd["reason"] == "tariff_boundary_reading_missing"

        incomplete_dash = client.get(
            f"/api/v1/analytics/dashboard?branch_id={b_split['id']}&month=2026-10"
        ).json()
        assert incomplete_dash["total_cost_rub"] is None

        _create_reading(
            client, meter_id=m_split["id"], measured_at="2026-10-16T00:00:00Z", value="160"
        )
        with_bnd = client.get(
            f"/api/v1/analytics/consumption?branch_id={b_split['id']}&month=2026-10"
        ).json()["items"][0]
        assert Decimal(with_bnd["quantity"]) == Decimal("100")
        assert Decimal(with_bnd["cost_rub"]) == Decimal("540.00")

        b_repl = _create_branch(
            client,
            settlement_id=settlement_id,
            branch_type_id=branch_type_id,
            postal_code="910003",
            custom_values=req_custom_values,
        )
        m_old = _create_meter(
            client,
            branch_id=b_repl["id"],
            resource_type_id=elec_id,
            installed_at="2026-10-01T00:00:00Z",
        )
        _create_reading(
            client, meter_id=m_old["id"], measured_at="2026-10-01T00:00:00Z", value="900"
        )
        _create_reading(
            client, meter_id=m_old["id"], measured_at="2026-10-15T00:00:00Z", value="1000"
        )
        retire_old = client.patch(
            f"/api/v1/meters/{m_old['id']}",
            json={"retired_at": "2026-10-15T00:00:00Z"},
            headers=_headers(etag=f'"{m_old["version"]}"'),
        )
        assert retire_old.status_code == 200
        m_new = _create_meter(
            client,
            branch_id=b_repl["id"],
            resource_type_id=elec_id,
            installed_at="2026-10-15T00:00:00Z",
            replacement_of_id=m_old["id"],
        )
        _create_tariff(
            client,
            branch_id=b_repl["id"],
            resource_type_id=elec_id,
            valid_from="2026-10-01T00:00:00Z",
            valid_to=None,
            price_per_unit="1",
        )
        _create_reading(
            client, meter_id=m_new["id"], measured_at="2026-10-15T00:00:00Z", value="0"
        )
        _create_reading(
            client, meter_id=m_new["id"], measured_at="2026-11-01T00:00:00Z", value="50"
        )
        decrease_resp = client.post(
            "/api/v1/readings",
            json={
                "meter_id": m_new["id"],
                "measured_at": "2026-11-02T00:00:00Z",
                "value": "10",
                "source": "manual",
                "quality": "actual",
            },
            headers=_headers(),
        )
        assert decrease_resp.status_code == 422
        assert decrease_resp.json()["error"]["code"] == "READING_DECREASE"
        repl_row = client.get(
            f"/api/v1/analytics/consumption?branch_id={b_repl['id']}&month=2026-10"
        ).json()["items"][0]
        assert Decimal(repl_row["quantity"]) == Decimal("150")

        b_round = _create_branch(
            client,
            settlement_id=settlement_id,
            branch_type_id=branch_type_id,
            postal_code="910004",
            custom_values=req_custom_values,
        )
        m_round = _create_meter(
            client,
            branch_id=b_round["id"],
            resource_type_id=elec_id,
            installed_at="2026-10-01T00:00:00Z",
        )
        _create_tariff(
            client,
            branch_id=b_round["id"],
            resource_type_id=elec_id,
            valid_from="2026-10-01T00:00:00Z",
            valid_to="2026-10-15T00:00:00Z",
            price_per_unit="0.005",
        )
        _create_tariff(
            client,
            branch_id=b_round["id"],
            resource_type_id=elec_id,
            valid_from="2026-10-15T00:00:00Z",
            valid_to=None,
            price_per_unit="0.005",
        )
        _create_reading(
            client, meter_id=m_round["id"], measured_at="2026-10-01T00:00:00Z", value="0"
        )
        _create_reading(
            client, meter_id=m_round["id"], measured_at="2026-10-15T00:00:00Z", value="1"
        )
        _create_reading(
            client, meter_id=m_round["id"], measured_at="2026-11-01T00:00:00Z", value="2"
        )
        round_row = client.get(
            f"/api/v1/analytics/consumption?branch_id={b_round['id']}&month=2026-10"
        ).json()["items"][0]
        assert round_row["cost_rub"] == "0.02"

        peer_type = client.post(
            "/api/v1/catalogs/branch-types",
            json={"code": f"peer_{uuid4().hex[:6]}", "name": "Группа аномалий", "active": True},
            headers=_headers(),
        ).json()["id"]
        for idx in range(5):
            pb = _create_branch(
                client,
                settlement_id=settlement_id,
                branch_type_id=peer_type,
                postal_code=f"92000{idx}",
                custom_values=req_custom_values,
                area_m2="100",
            )
            pm = _create_meter(
                client,
                branch_id=pb["id"],
                resource_type_id=elec_id,
                installed_at="2026-10-01T00:00:00Z",
            )
            _create_tariff(
                client,
                branch_id=pb["id"],
                resource_type_id=elec_id,
                valid_from="2026-10-01T00:00:00Z",
                valid_to=None,
                price_per_unit="6",
            )
            _create_reading(
                client, meter_id=pm["id"], measured_at="2026-10-01T00:00:00Z", value="0"
            )
            _create_reading(
                client, meter_id=pm["id"], measured_at="2026-11-01T00:00:00Z", value="1000"
            )

        b_exact20 = _create_branch(
            client,
            settlement_id=settlement_id,
            branch_type_id=peer_type,
            postal_code="920010",
            custom_values=req_custom_values,
            area_m2="100",
        )
        m_exact20 = _create_meter(
            client,
            branch_id=b_exact20["id"],
            resource_type_id=elec_id,
            installed_at="2026-10-01T00:00:00Z",
        )
        _create_tariff(
            client,
            branch_id=b_exact20["id"],
            resource_type_id=elec_id,
            valid_from="2026-10-01T00:00:00Z",
            valid_to=None,
            price_per_unit="6",
        )
        _create_reading(
            client, meter_id=m_exact20["id"], measured_at="2026-10-01T00:00:00Z", value="0"
        )
        _create_reading(
            client, meter_id=m_exact20["id"], measured_at="2026-11-01T00:00:00Z", value="1200"
        )
        exact_anoms = client.get(
            f"/api/v1/analytics/anomalies?branch_id={b_exact20['id']}&month=2026-10"
        ).json()["items"]
        assert exact_anoms == []

        b_anom = _create_branch(
            client,
            settlement_id=settlement_id,
            branch_type_id=peer_type,
            postal_code="920011",
            custom_values=req_custom_values,
            area_m2="100",
        )
        m_anom = _create_meter(
            client,
            branch_id=b_anom["id"],
            resource_type_id=elec_id,
            installed_at="2026-10-01T00:00:00Z",
        )
        _create_tariff(
            client,
            branch_id=b_anom["id"],
            resource_type_id=elec_id,
            valid_from="2026-10-01T00:00:00Z",
            valid_to=None,
            price_per_unit="6",
        )
        _create_reading(
            client, meter_id=m_anom["id"], measured_at="2026-10-01T00:00:00Z", value="0"
        )
        _create_reading(
            client, meter_id=m_anom["id"], measured_at="2026-11-01T00:00:00Z", value="1250"
        )
        recs = client.get(
            f"/api/v1/analytics/recommendations?branch_id={b_anom['id']}&month=2026-10"
        ).json()["items"]
        assert len(recs) == 1
        assert Decimal(recs[0]["expected"]) == Decimal("1000")
        assert Decimal(recs[0]["deviation_pct"]) == Decimal("25")
        assert Decimal(recs[0]["potential_saving_rub"]) == Decimal("1500.00")


@pytest.mark.contract
def test_acceptance_five_roles_scope_negatives_import_and_exports(
    test_settings: Settings,
) -> None:
    app, _ = _seed_app(test_settings)
    with TestClient(app) as client:
        unauth_catalog = client.post(
            "/api/v1/catalogs/branch-types",
            json={"code": "x", "name": "x"},
        )
        assert unauth_catalog.status_code == 403

        admin = _login_role(client, "admin")
        all_branches = client.get("/api/v1/branches?limit=100&offset=0").json()
        assert all_branches["total"] == 64
        all_users = client.get("/api/v1/users?limit=100&offset=0").json()["items"]
        all_regions = client.get("/api/v1/regions?limit=100&offset=0").json()["items"]
        emp_user = next(u for u in all_users if u["role_code"] == "employee")
        maint_user = next(u for u in all_users if u["role_code"] == "maintenance")
        reg_user = next(u for u in all_users if u["role_code"] == "regional_manager")
        mgr_user = next(u for u in all_users if u["role_code"] == "manager")

        emp_branch_id = emp_user["branch_ids"][0]
        foreign_branch = next(b for b in all_branches["items"] if b["id"] != emp_branch_id)
        foreign_meter = client.get(
            f"/api/v1/meters?branch_id={foreign_branch['id']}&limit=10&offset=0"
        ).json()["items"][0]
        own_meter = client.get(
            f"/api/v1/meters?branch_id={emp_branch_id}&limit=10&offset=0"
        ).json()["items"][0]

        _login_user_id(client, mgr_user["id"])
        assert client.get("/api/v1/branches?limit=100&offset=0").json()["total"] == 64
        assert (
            client.post(
                "/api/v1/catalogs/branch-types",
                json={"code": "z", "name": "z", "active": True},
                headers=_headers(),
            ).status_code
            == 403
        )

        _login_user_id(client, maint_user["id"])
        maint_branches = client.get("/api/v1/branches?limit=100&offset=0").json()
        assert 0 < maint_branches["total"] < 64
        maint_branch_id = maint_branches["items"][0]["id"]
        assert (
            client.patch(
                f"/api/v1/branches/{maint_branch_id}",
                json={"address": "Запрещено"},
                headers=_headers(etag=f'"{maint_branches["items"][0]["version"]}"'),
            ).status_code
            == 403
        )

        _login_user_id(client, reg_user["id"])
        reg_branches = client.get("/api/v1/branches?limit=100&offset=0").json()
        assert 0 < reg_branches["total"] < 64
        foreign_region = next(r for r in all_regions if r["id"] not in reg_user["region_ids"])
        assert (
            client.get(
                f"/api/v1/branches?region_id={foreign_region['id']}&limit=10&offset=0"
            ).status_code
            == 404
        )

        _login_user_id(client, emp_user["id"])
        emp_branches = client.get("/api/v1/branches?limit=100&offset=0").json()
        assert emp_branches["total"] == len(emp_user["branch_ids"])
        assert client.get(f"/api/v1/branches/{foreign_branch['id']}").status_code == 404
        assert client.get(f"/api/v1/meters?branch_id={foreign_branch['id']}").status_code == 404
        assert (
            client.get(
                f"/api/v1/exports/readings?format=csv&branch_id={foreign_branch['id']}"
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/api/v1/tariffs",
                json={
                    "branch_id": emp_branch_id,
                    "resource_type_id": own_meter["resource_type_id"],
                    "valid_from": "2027-01-01T00:00:00Z",
                    "valid_to": None,
                    "price_per_unit": "5",
                    "currency": "RUB",
                },
                headers=_headers(),
            ).status_code
            == 403
        )

        bad_origin_reading = client.post(
            "/api/v1/readings",
            json={
                "meter_id": own_meter["id"],
                "measured_at": "2026-11-24T12:00:00Z",
                "value": "99999999",
                "source": "manual",
                "quality": "actual",
            },
            headers={"Origin": "https://evil.example", "Idempotency-Key": str(uuid4())},
        )
        assert bad_origin_reading.status_code == 403

        own_readings = client.get(
            f"/api/v1/readings?meter_id={own_meter['id']}&sort=-measured_at&limit=5&offset=0"
        ).json()
        latest_val = Decimal(own_readings["items"][0]["value"])
        total_before_preview = own_readings["total"]

        invalid_csv = (
            "meter_id,measured_at,value\n"
            f"{foreign_meter['id']},2026-11-24T10:00:00Z,10\n"
        ).encode()
        bad_preview = client.post(
            "/api/v1/imports/readings/preview",
            files={"file": ("bad.csv", invalid_csv, "text/csv")},
            headers=_headers(),
        )
        assert bad_preview.status_code == 201
        assert bad_preview.json()["valid_count"] == 0
        assert len(bad_preview.json()["errors"]) >= 1
        assert (
            client.post(
                f"/api/v1/imports/{bad_preview.json()['id']}/commit",
                json={},
                headers=_headers(etag=f'"{bad_preview.json()["version"]}"'),
            ).status_code
            == 422
        )

        next_import_val = latest_val + Decimal("5")
        valid_csv = (
            "meter_id,measured_at,value\n"
            f"{own_meter['id']},2026-11-24T10:00:00Z,{next_import_val}\n"
        ).encode()
        stale_preview = client.post(
            "/api/v1/imports/readings/preview",
            files={"file": ("ok.csv", valid_csv, "text/csv")},
            headers=_headers(),
        )
        assert stale_preview.status_code == 201
        assert (
            client.get(
                f"/api/v1/readings?meter_id={own_meter['id']}&sort=-measured_at&limit=5&offset=0"
            ).json()["total"]
            == total_before_preview
        )

        concurrent_manual = client.post(
            "/api/v1/readings",
            json={
                "meter_id": own_meter["id"],
                "measured_at": "2026-11-24T09:00:00Z",
                "value": str(latest_val + Decimal("2")),
                "source": "manual",
                "quality": "actual",
            },
            headers=_headers(),
        )
        assert concurrent_manual.status_code == 201
        stale_commit = client.post(
            f"/api/v1/imports/{stale_preview.json()['id']}/commit",
            json={},
            headers=_headers(etag=f'"{stale_preview.json()["version"]}"'),
        )
        assert stale_commit.status_code == 409

        _login_user_id(client, admin["id"])
        self_demote = client.patch(
            f"/api/v1/users/{admin['id']}",
            json={"role_code": "manager"},
            headers=_headers(etag=f'"{admin["version"]}"'),
        )
        assert self_demote.status_code == 409

        target_reg = client.get(f"/api/v1/users/{reg_user['id']}").json()
        _login_user_id(client, reg_user["id"])
        reg_cookies = dict(client.cookies)
        _login_user_id(client, admin["id"])
        updated_reg = client.patch(
            f"/api/v1/users/{target_reg['id']}",
            json={"region_ids": target_reg["region_ids"][:1]},
            headers=_headers(etag=f'"{target_reg["version"]}"'),
        )
        assert updated_reg.status_code == 200

        with TestClient(app) as invalidated_client:
            invalidated_client.cookies.update(reg_cookies)
            assert invalidated_client.get("/api/v1/auth/me").status_code == 401


@pytest.mark.contract
def test_acceptance_leaderboard_three_levels_ties_exports_and_restart(
    test_settings: Settings,
) -> None:
    app, scenario_ids = _seed_app(test_settings)
    with TestClient(app) as client:
        _login_role(client, "admin")
        regions = client.get("/api/v1/regions?limit=100&offset=0").json()["items"]
        settlements = client.get("/api/v1/settlements?limit=100&offset=0").json()["items"]
        res_items = client.get("/api/v1/catalogs/resource-types?limit=100&offset=0").json()["items"]
        elec_id = next(r["id"] for r in res_items if r["code"] == "electricity")
        req_custom_values = _required_branch_custom_values(client)

        tie_branch_id = scenario_ids["tie_scores"]
        settlements_by_id = {item["id"]: item for item in settlements}
        for level in ("country", "region", "city"):
            tie_branch = client.get(f"/api/v1/branches/{tie_branch_id}").json()
            tie_region_id = settlements_by_id[tie_branch["settlement_id"]]["region_id"]
            params = (
                f"level={level}&month=2026-10&resource_id={elec_id}"
                f"&metric=intensity_area&cohort_branch_id={tie_branch_id}&limit=50&offset=0"
            )
            if level in ("region", "city"):
                params += f"&region_id={tie_region_id}"
            if level == "city":
                params += f"&settlement_id={tie_branch['settlement_id']}"
            resp = client.get(f"/api/v1/leaderboard?{params}")
            assert resp.status_code == 200
            if level == "country":
                payload = resp.json()
                assert payload["status"] == "complete"
                assert payload["my_entry"] is None
                assert payload["my_entry_reason"] in ("no_primary_branch", "not_in_cohort")
                assert payload["rows"][0]["previous_rank"] is None
                assert payload["rows"][0]["history_reason"] == "not_comparable_history"
                ranks = [row["rank"] for row in payload["rows"]]
                assert ranks == list(range(1, len(ranks) + 1))
                scores = [row["score"] for row in payload["rows"]]
                assert any(scores.count(score) > 1 for score in scores)

                att = client.get(
                    f"/api/v1/leaderboard?{params}&direction=attention"
                ).json()
                att_scores = [Decimal(r["score"]) for r in att["rows"]]
                assert att_scores == sorted(att_scores, reverse=True)
                assert att["rows"][0]["rank"] >= att["rows"][-1]["rank"]

                base_params = (
                    f"level={level}&month=2026-10&resource_id={elec_id}"
                    f"&metric=intensity_area&cohort_branch_id={tie_branch_id}"
                )
                csv_resp = client.get(f"/api/v1/exports/leaderboard?format=csv&{base_params}")
                assert csv_resp.status_code == 200
                csv_rows = list(csv.DictReader(io.StringIO(csv_resp.content.decode("utf-8-sig"))))
                assert len(csv_rows) == len(payload["rows"])

                xlsx_resp = client.get(f"/api/v1/exports/leaderboard?format=xlsx&{base_params}")
                assert xlsx_resp.status_code == 200
                wb = openpyxl.load_workbook(io.BytesIO(xlsx_resp.content))
                ws = wb.active
                assert ws is not None
                assert ws.max_row == len(payload["rows"]) + 1

        wrong_region = next(r for r in regions if r["id"] != settlements[0]["region_id"])
        mismatch_city = client.get(
            f"/api/v1/leaderboard?level=city&month=2026-10&resource_id={elec_id}"
            f"&metric=intensity_area&cohort_branch_id={tie_branch_id}"
            f"&region_id={wrong_region['id']}&settlement_id={settlements[0]['id']}"
        )
        assert mismatch_city.status_code == 422

        insuff_branch_id = scenario_ids["insufficient_cohort"]
        insuff = client.get(
            f"/api/v1/leaderboard?level=country&month=2026-10&resource_id={elec_id}"
            f"&metric=intensity_area&cohort_branch_id={insuff_branch_id}"
        )
        assert insuff.status_code == 200
        assert insuff.json()["status"] == "insufficient"

        emp = _login_role(client, "employee")
        emp_lb = client.get(
            f"/api/v1/leaderboard?level=country&month=2026-10&resource_id={elec_id}"
            f"&metric=intensity_area&cohort_branch_id={emp['branch_ids'][0]}"
        )
        assert emp_lb.status_code == 200
        assert emp_lb.json()["status"] == "insufficient"

        _login_role(client, "admin")
        branch_types = client.get("/api/v1/catalogs/branch-types?limit=10&offset=0").json()["items"]
        created_branch = _create_branch(
            client,
            settlement_id=settlements[0]["id"],
            branch_type_id=branch_types[0]["id"],
            postal_code="999001",
            custom_values=req_custom_values,
        )
        persisted_id = created_branch["id"]

    restarted = create_app(test_settings)
    with TestClient(restarted) as restarted_client:
        _login_role(restarted_client, "admin")
        after = restarted_client.get(f"/api/v1/branches/{persisted_id}")
        assert after.status_code == 200
        assert after.json()["postal_code"] == "999001"


@pytest.mark.contract
def test_acceptance_two_process_concurrent_writers_no_lost_update(
    temp_data_dir: Path,
) -> None:
    state_file = temp_data_dir / "demo-state.json"
    snapshot, _ = build_seed_snapshot(seed=DEFAULT_SEED, as_of=AS_OF)
    uow = JsonUnitOfWork(state_file, clock=FixedClock(AS_OF))
    uow.write_initial_snapshot(snapshot)
    target_id = snapshot.branches[0].id

    worker_code = (
        "import sys\n"
        "from dataclasses import replace\n"
        "from pathlib import Path\n"
        "from uuid import UUID\n"
        "from app.domain.access_scope import build_access_scope\n"
        "from app.domain.clock import FixedClock, parse_utc_datetime\n"
        "from app.domain.common import StaleVersionError, StorageBusyError\n"
        "from app.storage.json_uow import JsonUnitOfWork\n"
        "state_file = Path(sys.argv[1])\n"
        "branch_id = UUID(sys.argv[2])\n"
        "marker = sys.argv[3]\n"
        "clock = FixedClock(parse_utc_datetime('2026-11-25T09:00:00Z'))\n"
        "uow = JsonUnitOfWork(state_file, clock=clock)\n"
        "snap = uow.read_snapshot()\n"
        "admin = next(u for u in snap.users if u.role_code.value == 'admin')\n"
        "scope = build_access_scope(admin, snap)\n"
        "target = next(b for b in snap.branches if b.id == branch_id)\n"
        "expected = {('branches', branch_id): target.version}\n"
        "try:\n"
        "    with uow.transaction(expected_versions=expected) as tx:\n"
        "        tx.branches.update(\n"
        "            replace(target, address=marker),\n"
        "            scope,\n"
        "            expected_version=target.version,\n"
        "        )\n"
        "    print('COMMITTED:' + marker)\n"
        "except (StaleVersionError, StorageBusyError) as exc:\n"
        "    print('CONFLICT:' + type(exc).__name__)\n"
    )

    backend_dir = str(Path(__file__).resolve().parents[2])
    env = {"PYTHONPATH": backend_dir, "PYTHONIOENCODING": "utf-8"}
    p1 = subprocess.Popen(
        [sys.executable, "-c", worker_code, str(state_file), str(target_id), "Address-A"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=env,
    )
    p2 = subprocess.Popen(
        [sys.executable, "-c", worker_code, str(state_file), str(target_id), "Address-B"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=env,
    )
    out1, err1 = p1.communicate(timeout=30)
    out2, err2 = p2.communicate(timeout=30)
    assert p1.returncode == 0, err1
    assert p2.returncode == 0, err2

    outcomes = [out1.strip(), out2.strip()]
    committed = [o for o in outcomes if o.startswith("COMMITTED:")]
    assert len(committed) in (1, 2)
    reloaded = JsonUnitOfWork(state_file, clock=FixedClock(AS_OF)).read_snapshot()
    final_branch = next(b for b in reloaded.branches if b.id == target_id)
    assert final_branch.address == committed[-1].split(":", 1)[1]
    assert final_branch.version == 1 + len(committed)
