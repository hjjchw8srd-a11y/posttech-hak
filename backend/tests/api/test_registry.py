import json
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import jsonschema
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from tests.credential_helpers import login_for, provision_profile

from app.api.auth import router as auth_router
from app.api.errors import register_domain_exception_handlers
from app.api.routes.branches import router as branches_router
from app.api.routes.catalogs import router as catalogs_router
from app.api.routes.custom_fields import router as custom_fields_router
from app.api.routes.media import router as media_router
from app.api.routes.users import router as users_router
from app.config import Settings
from app.domain.clock import ensure_utc
from app.domain.common import (
    HeatingKind,
    NetworkRecord,
    RoleCode,
    TaskStatus,
)
from app.main import create_app
from app.seed.config import DEFAULT_AS_OF_ISO
from app.seed.generator import build_seed_snapshot
from app.storage.json_uow import JsonUnitOfWork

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


def load_openapi_spec() -> dict[str, Any]:
    with OPENAPI_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def assert_matches_openapi(schema_name: str, payload: Any) -> None:
    spec = load_openapi_spec()
    schema = {"$ref": f"#/components/schemas/{schema_name}", **spec}
    validator_cls = jsonschema.validators.validator_for(spec)
    validator_cls(schema).validate(payload)


def build_registry_test_app(
    settings: Settings,
    *,
    clock: MutableClock | None = None,
    seed_initial: bool = True,
) -> tuple[FastAPI, MutableClock, JsonUnitOfWork, dict[str, str]]:
    default_time = datetime.fromisoformat(DEFAULT_AS_OF_ISO.replace("Z", "+00:00"))
    active_clock = clock or MutableClock(default_time)
    assert settings.state_file is not None
    uow = JsonUnitOfWork(settings.state_file, clock=active_clock)
    scenario_ids: dict[str, str] = {}
    if seed_initial:
        snapshot, manifest = build_seed_snapshot(as_of=active_clock.now())
        uow.write_initial_snapshot(snapshot)
        scenario_ids = manifest.scenario_ids
    app = create_app(settings)
    app.state.clock = active_clock
    register_domain_exception_handlers(app)
    for router in (
        auth_router,
        branches_router,
        catalogs_router,
        custom_fields_router,
        users_router,
        media_router,
    ):
        app.include_router(router)
    return app, active_clock, uow, scenario_ids


def login_as_role(
    client: TestClient,
    uow: JsonUnitOfWork,
    role_code: RoleCode,
    index: int = 0,
) -> UUID:
    snapshot = uow.read_snapshot()
    matches = [item for item in snapshot.users if item.role_code == role_code]
    target = matches[index]
    resp = login_for(client, str(target.id), {"Origin": ALLOWED_ORIGIN})
    assert resp.status_code == 200
    return target.id


def test_branches_crud_filters_sort_pagination_and_restart_persistence(
    test_settings: Settings,
) -> None:
    app, _, uow, _ = build_registry_test_app(test_settings)
    snap = uow.read_snapshot()
    settlement = snap.settlements[0]
    branch_type = snap.branch_types[0]
    maint_west = next(u for u in snap.users if u.role_code == RoleCode.NETWORK_OWNER)
    other_region = next(r for r in snap.regions if r.id != settlement.region_id)
    foreign_settlement = next(s for s in snap.settlements if s.region_id == other_region.id)

    with TestClient(app) as client:
        assert client.get("/api/v1/branches").status_code == 401
        login_as_role(client, uow, RoleCode.NETWORK_OWNER)

        regions_resp = client.get("/api/v1/regions?sort=-name")
        assert regions_resp.status_code == 200
        assert_matches_openapi("RegionList", regions_resp.json())
        assert regions_resp.json()["total"] == len(snap.regions)

        settlements_resp = client.get(f"/api/v1/settlements?region_id={settlement.region_id}")
        assert settlements_resp.status_code == 200
        assert_matches_openapi("SettlementList", settlements_resp.json())
        assert all(
            item["region_id"] == str(settlement.region_id)
            for item in settlements_resp.json()["items"]
        )

        bad_sort = client.get("/api/v1/branches?sort=unknown_field")
        assert bad_sort.status_code == 422
        assert_matches_openapi("Error", bad_sort.json())

        incompat = client.get(
            f"/api/v1/branches?region_id={settlement.region_id}&settlement_id={foreign_settlement.id}"
        )
        assert incompat.status_code == 422
        assert incompat.json()["error"]["code"] == "INCOMPATIBLE_GEOGRAPHY"

        page_resp = client.get("/api/v1/branches?limit=5&offset=5&sort=-area_m2")
        assert page_resp.status_code == 200
        page_body = page_resp.json()
        assert_matches_openapi("BranchList", page_body)
        assert page_body["total"] == len(snap.branches)
        assert len(page_body["items"]) == 5
        areas = [Decimal(item["area_m2"]) for item in page_body["items"]]
        assert areas == sorted(areas, reverse=True)

        create_payload = {
            "postal_code": "179999",
            "settlement_id": str(settlement.id),
            "branch_type_id": str(branch_type.id),
            "address": "  Тверь, ул. Тестовая, д. 99  ",
            "area_m2": "175.5",
            "heated_area_m2": "30",
            "placement_type": "embedded",
            "floors": 2,
            "weekly_open_hours": "44",
            "timezone": "Europe/Moscow",
            "schedule": [{"weekday": 1, "open": "09:00", "close": "18:00"}],
            "responsible_user_ids": [str(maint_west.id)],
            "heating_kind": HeatingKind.CENTRAL.value,
            "custom_values": [
                {
                    "definition_id": str(
                        next(
                            d.id
                            for d in snap.custom_field_definitions
                            if d.entity_type.value == "branch" and d.required
                        )
                    ),
                    "value": True,
                }
            ],
        }

        no_idemp = client.post(
            "/api/v1/branches",
            json=create_payload,
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert no_idemp.status_code == 422

        bad_decimal = client.post(
            "/api/v1/branches",
            json={**create_payload, "area_m2": 175.5},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert bad_decimal.status_code == 422

        bad_tz = client.post(
            "/api/v1/branches",
            json={**create_payload, "timezone": "Mars/Olympus"},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert bad_tz.status_code == 422

        idemp_key = str(uuid4())
        created_resp = client.post(
            "/api/v1/branches",
            json=create_payload,
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": idemp_key},
        )
        assert created_resp.status_code == 201
        created_body = created_resp.json()
        assert_matches_openapi("Branch", created_body)
        assert created_resp.headers["etag"] == '"1"'
        assert created_body["address"] == "Тверь, ул. Тестовая, д. 99"
        branch_id = created_body["id"]

        replay_resp = client.post(
            "/api/v1/branches",
            json=create_payload,
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": idemp_key},
        )
        assert replay_resp.status_code == 201
        assert replay_resp.json()["id"] == branch_id

        conflict_idemp = client.post(
            "/api/v1/branches",
            json={**create_payload, "postal_code": "179998"},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": idemp_key},
        )
        assert conflict_idemp.status_code == 409

        dup_zip = client.post(
            "/api/v1/branches",
            json=create_payload,
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert dup_zip.status_code == 409

        missing_if_match = client.patch(
            f"/api/v1/branches/{branch_id}",
            json={"address": "Новый адрес"},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert missing_if_match.status_code == 428

        bad_if_match = client.patch(
            f"/api/v1/branches/{branch_id}",
            json={"address": "Новый адрес"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": "1"},
        )
        assert bad_if_match.status_code == 422

        empty_patch = client.patch(
            f"/api/v1/branches/{branch_id}",
            json={},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert empty_patch.status_code == 422

        body_version_patch = client.patch(
            f"/api/v1/branches/{branch_id}",
            json={"version": 1, "address": "Новый адрес"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert body_version_patch.status_code == 422

        patched = client.patch(
            f"/api/v1/branches/{branch_id}",
            json={"address": "Тверь, ул. Обновлённая, д. 10"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert patched.status_code == 200
        assert patched.headers["etag"] == '"2"'
        assert_matches_openapi("Branch", patched.json())

        stale = client.patch(
            f"/api/v1/branches/{branch_id}",
            json={"address": "Устаревшее обновление"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert stale.status_code == 412
        assert_matches_openapi("Error", stale.json())

        seeded_with_meter = snap.branches[0]
        blocked_archive = client.delete(
            f"/api/v1/branches/{seeded_with_meter.id}",
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{seeded_with_meter.version}"'},
        )
        assert blocked_archive.status_code == 403
        assert_matches_openapi("Error", blocked_archive.json())

        raw_token = client.cookies.get(test_settings.session_cookie_name)

    restarted_app, _, _, _ = build_registry_test_app(test_settings, seed_initial=False)
    with TestClient(restarted_app) as restarted_client:
        restarted_client.cookies.set(test_settings.session_cookie_name, raw_token or "")
        got = restarted_client.get(f"/api/v1/branches/{branch_id}")
        assert got.status_code == 200
        assert got.json()["address"] == "Тверь, ул. Обновлённая, д. 10"
        assert got.headers["etag"] == '"2"'

        searched = restarted_client.get("/api/v1/branches?q=179999")
        assert searched.status_code == 200
        assert searched.json()["total"] == 1
        assert searched.json()["items"][0]["id"] == branch_id

        archived = restarted_client.delete(
            f"/api/v1/branches/{branch_id}",
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"2"'},
        )
        assert archived.status_code == 204
        assert restarted_client.get(f"/api/v1/branches/{branch_id}").status_code == 404


def test_branch_history_dimension_lock_and_fk_move_scope(test_settings: Settings) -> None:
    app, _, uow, _ = build_registry_test_app(test_settings)
    snap = uow.read_snapshot()
    branch_with_readings = snap.branches[0]
    west_settlements = list(snap.settlements)
    employee = next(u for u in snap.users if u.role_code == RoleCode.EMPLOYEE)
    req_def = next(
        d for d in snap.custom_field_definitions if d.entity_type.value == "branch" and d.required
    )

    with TestClient(app) as client:
        login_as_role(client, uow, RoleCode.NETWORK_OWNER)

        assert test_settings.state_file is not None
        before_bytes = test_settings.state_file.read_bytes()
        before_snap = uow.read_snapshot()

        for locked_patch in (
            {"area_m2": "999"},
            {"weekly_open_hours": "60"},
            {"branch_type_id": str(snap.branch_types[1].id)},
            {"heating_kind": HeatingKind.ELECTRIC.value},
            {"settlement_id": str(west_settlements[1].id)},
            {"timezone": "Asia/Vladivostok"},
        ):
            resp = client.patch(
                f"/api/v1/branches/{branch_with_readings.id}",
                json=locked_patch,
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
            )
            assert resp.status_code == 409
            assert resp.json()["error"]["code"] == "HISTORICAL_DIMENSION_LOCKED"
            assert_matches_openapi("Error", resp.json())

        assert test_settings.state_file.read_bytes() == before_bytes
        after_locked_snap = uow.read_snapshot()
        assert after_locked_snap.revision == before_snap.revision
        assert len(after_locked_snap.audit_logs) == len(before_snap.audit_logs)
        unchanged_branch = next(
            b for b in after_locked_snap.branches if b.id == branch_with_readings.id
        )
        assert unchanged_branch.version == branch_with_readings.version
        assert unchanged_branch.timezone == branch_with_readings.timezone

        unchanged_dim = client.patch(
            f"/api/v1/branches/{branch_with_readings.id}",
            json={
                "area_m2": str(branch_with_readings.area_m2),
                "timezone": branch_with_readings.timezone,
                "address": "Тверь, ул. Разрешённая, д. 5",
            },
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert unchanged_dim.status_code == 200
        assert unchanged_dim.headers["etag"] == '"2"'

        same_tz_only = client.patch(
            f"/api/v1/branches/{branch_with_readings.id}",
            json={"timezone": branch_with_readings.timezone},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"2"'},
        )
        assert same_tz_only.status_code == 200
        assert same_tz_only.headers["etag"] == '"3"'

        fresh_branch_resp = client.post(
            "/api/v1/branches",
            json={
                "postal_code": "178888",
                "settlement_id": str(west_settlements[0].id),
                "branch_type_id": str(snap.branch_types[0].id),
                "address": "Тверь, новое отделение",
                "area_m2": "110",
                "heated_area_m2": "30",
                "placement_type": "embedded",
                "floors": 1,
                "weekly_open_hours": "40",
                "timezone": "Europe/Moscow",
                "schedule": [{"weekday": 1, "open": "09:00", "close": "17:00"}],
                "responsible_user_ids": [],
                "heating_kind": HeatingKind.CENTRAL.value,
                "custom_values": [{"definition_id": str(req_def.id), "value": True}],
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert fresh_branch_resp.status_code == 201
        fresh_id = fresh_branch_resp.json()["id"]

        bad_emp_assign = client.patch(
            f"/api/v1/branches/{fresh_id}",
            json={"responsible_user_ids": [str(employee.id)]},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert bad_emp_assign.status_code == 422

        invalid_tz_patch = client.patch(
            f"/api/v1/branches/{fresh_id}",
            json={"timezone": "Mars/Olympus"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert invalid_tz_patch.status_code == 422

        allowed_move = client.patch(
            f"/api/v1/branches/{fresh_id}",
            json={
                "settlement_id": str(west_settlements[1].id),
                "timezone": "Asia/Vladivostok",
            },
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert allowed_move.status_code == 200
        assert allowed_move.json()["settlement_id"] == str(west_settlements[1].id)
        assert allowed_move.json()["timezone"] == "Asia/Vladivostok"

        with TestClient(app) as admin_client:
            login_as_role(admin_client, uow, RoleCode.NETWORK_OWNER)
            admin_locked = admin_client.patch(
                f"/api/v1/branches/{branch_with_readings.id}",
                json={"timezone": "Asia/Vladivostok"},
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"3"'},
            )
            assert admin_locked.status_code == 409
            assert admin_locked.json()["error"]["code"] == "HISTORICAL_DIMENSION_LOCKED"


def test_branches_and_equipment_rbac_and_scope_isolation(test_settings: Settings) -> None:
    app, _, uow, _ = build_registry_test_app(test_settings)
    snap = uow.read_snapshot()
    employee = next(u for u in snap.users if u.role_code == RoleCode.EMPLOYEE)
    own_branch_id = employee.branch_ids[0]
    maint_branch_id = own_branch_id
    foreign_branch = next(b for b in snap.branches if b.id != own_branch_id)
    foreign_eq = next(e for e in snap.equipment if e.branch_id == foreign_branch.id)
    eq_linked_to_meter = next(
        e for e in snap.equipment if any(m.equipment_id == e.id for m in snap.meters)
    )

    with TestClient(app) as emp_client, TestClient(app) as maint_client:
        login_as_role(emp_client, uow, RoleCode.EMPLOYEE)
        login_as_role(maint_client, uow, RoleCode.NETWORK_OWNER)

        emp_branches = emp_client.get("/api/v1/branches")
        assert emp_branches.status_code == 200
        assert emp_branches.json()["total"] == 1
        assert emp_branches.json()["items"][0]["id"] == str(own_branch_id)
        assert emp_client.get(f"/api/v1/branches/{foreign_branch.id}").status_code == 404
        assert emp_client.get(f"/api/v1/equipment/{foreign_eq.id}").status_code == 404
        assert (
            emp_client.post(
                "/api/v1/equipment",
                json={
                    "branch_id": str(own_branch_id),
                    "name": "Насос",
                    "equipment_type_id": str(snap.equipment_types[0].id),
                    "serial_number": None,
                    "installed_on": None,
                },
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            ).status_code
            == 403
        )

        created_eq = maint_client.post(
            "/api/v1/equipment",
            json={
                "branch_id": str(maint_branch_id),
                "name": "  Датчик температуры  ",
                "equipment_type_id": str(snap.equipment_types[0].id),
                "serial_number": "SN-100",
                "installed_on": "2026-09-01",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert created_eq.status_code == 201
        eq_body = created_eq.json()
        assert_matches_openapi("Equipment", eq_body)
        assert eq_body["name"] == "Датчик температуры"
        eq_id = eq_body["id"]

        patched_eq = maint_client.patch(
            f"/api/v1/equipment/{eq_id}",
            json={"serial_number": None, "installed_on": None},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert patched_eq.status_code == 200
        assert patched_eq.json()["serial_number"] is None
        assert patched_eq.json()["installed_on"] is None

        blocked_eq = maint_client.delete(
            f"/api/v1/equipment/{eq_linked_to_meter.id}",
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{eq_linked_to_meter.version}"'},
        )
        assert blocked_eq.status_code == 409

        del_eq = maint_client.delete(
            f"/api/v1/equipment/{eq_id}",
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"2"'},
        )
        assert del_eq.status_code == 204
        assert maint_client.get(f"/api/v1/equipment/{eq_id}").status_code == 404


@pytest.mark.parametrize("role", [RoleCode.EMPLOYEE, RoleCode.NETWORK_OWNER])
def test_shared_catalogs_and_audit_are_protected(test_settings: Settings, role: RoleCode) -> None:
    app, _, uow, _ = build_registry_test_app(test_settings)
    with TestClient(app) as client:
        login_as_role(client, uow, role)
        assert client.get("/api/v1/catalogs/branch-types").status_code == 200
        assert client.get("/api/v1/audit").status_code == 403
        assert (
            client.post(
                "/api/v1/catalogs/branch-types",
                json={"code": "test", "name": "Проверка доступа", "active": True},
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/custom-fields",
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
                json={
                    "entity_type": "branch",
                    "key": "test_only",
                    "name": "Проверка доступа",
                    "value_type": "text",
                    "unit": None,
                    "required": False,
                    "options": [],
                },
            ).status_code
            == 403
        )


def test_equipment_presets_extend_old_snapshots_without_changing_records(
    test_settings: Settings,
) -> None:
    from app.seed.equipment_types import EQUIPMENT_TYPE_PRESETS, ensure_equipment_types

    _, clock, uow, _ = build_registry_test_app(test_settings, seed_initial=False)
    snapshot, _ = build_seed_snapshot(as_of=clock.now())
    legacy = replace(snapshot, equipment_types=snapshot.equipment_types[:4])
    uow.write_initial_snapshot(legacy)
    ensure_equipment_types(uow, clock.now())
    expanded = uow.read_snapshot()
    assert {item.code for item in expanded.equipment_types} == {
        code for code, _ in EQUIPMENT_TYPE_PRESETS
    }
    assert expanded.users == legacy.users
    assert expanded.branches == legacy.branches
    assert expanded.equipment == legacy.equipment
    assert expanded.meter_readings == legacy.meter_readings
    assert expanded.equipment_types[:4] == legacy.equipment_types
    ensure_equipment_types(uow, clock.now())
    assert uow.read_snapshot() == expanded


def test_branch_search_matches_region_city_and_street_without_scope_leaks(
    test_settings: Settings,
) -> None:
    app, _, uow, _ = build_registry_test_app(test_settings)
    snapshot = uow.read_snapshot()
    employee = next(item for item in snapshot.users if item.role_code == RoleCode.EMPLOYEE)
    branch = next(item for item in snapshot.branches if item.id == employee.primary_branch_id)
    city = next(item for item in snapshot.settlements if item.id == branch.settlement_id)
    region = next(item for item in snapshot.regions if item.id == city.region_id)
    other_city = next(item for item in snapshot.settlements if item.region_id != region.id)
    with TestClient(app) as client:
        login_as_role(client, uow, RoleCode.NETWORK_OWNER)
        found = client.get("/api/v1/branches", params={"q": region.name, "limit": 100})
        assert found.status_code == 200
        expected = {
            str(item.id)
            for item in snapshot.branches
            if any(
                s.id == item.settlement_id and s.region_id == region.id
                for s in snapshot.settlements
            )
        }
        assert {item["id"] for item in found.json()["items"]} == expected
        login_as_role(client, uow, RoleCode.EMPLOYEE)
        for query in (city.name, region.name, "Демонстрационная"):
            response = client.get("/api/v1/branches", params={"q": query})
            assert response.status_code == 200
            assert [item["id"] for item in response.json()["items"]] == [str(branch.id)]
        assert client.get("/api/v1/branches", params={"q": other_city.name}).json()["items"] == []


def test_responsibility_assignment_preserves_permissions_and_audits(
    test_settings: Settings,
) -> None:
    from app.domain.access_scope import build_access_scope

    app, _, uow, _ = build_registry_test_app(test_settings)
    before = uow.read_snapshot()
    employee = next(user for user in before.users if user.role_code == RoleCode.EMPLOYEE)
    branch_id = employee.branch_ids[0]
    with TestClient(app) as client:
        manager_id = login_as_role(client, uow, RoleCode.NETWORK_OWNER)
        employee = provision_profile(client, employee.id)
        before = uow.read_snapshot()
        original_scope = build_access_scope(employee, before)
        path = f"/api/v1/branches/{branch_id}"
        options = client.get(path + "/responsible-users")
        assert options.status_code == 200
        assert str(employee.id) in {row["id"] for row in options.json()["candidates"]}
        branch = client.get(path).json()
        cleared = client.patch(
            path,
            json={"responsible_user_ids": []},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": f'"{branch["version"]}"',
            },
        )
        assert cleared.status_code == 200
        version = cleared.json()["version"]
        changed = client.patch(
            path,
            json={"responsible_user_ids": [str(employee.id)]},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": f'"{version}"',
            },
        )
        assert changed.status_code == 200
        assert changed.json()["responsible_user_ids"] == [str(employee.id)]
        stale = client.patch(
            path,
            json={"responsible_user_ids": []},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": f'"{version}"',
            },
        )
        assert stale.status_code == 412
        after = uow.read_snapshot()
        assert after.users == before.users
        assert build_access_scope(employee, after) == original_scope
        audit = next(row for row in reversed(after.audit_logs) if row.action == "branch.update")
        assert audit.actor_id == manager_id
        assert list(audit.before["responsible_user_ids"]) == []
        assert list(audit.after["responsible_user_ids"]) == [str(employee.id)]
        login_as_role(client, uow, RoleCode.EMPLOYEE)
        view = client.get(path + "/responsible-users").json()
        assert view["candidates"] == []
        assert view["current"][0]["display_name"] == employee.display_name
        assert (
            client.patch(
                path,
                json={"responsible_user_ids": []},
                headers={
                    "Origin": ALLOWED_ORIGIN,
                    "If-Match": changed.headers["ETag"],
                },
            ).status_code
            == 403
        )
        outside = next(item.id for item in before.branches if item.id not in employee.branch_ids)
        assert client.get(f"/api/v1/branches/{outside}/responsible-users").status_code == 404
    assert JsonUnitOfWork(test_settings.state_file).read_snapshot().users == before.users


def test_responsibility_and_photo_metadata_are_isolated_between_networks(
    test_settings: Settings,
) -> None:
    from tests.api.test_media import make_png_bytes

    app, clock, uow, _ = build_registry_test_app(test_settings, seed_initial=False)
    snapshot, _ = build_seed_snapshot(as_of=clock.now())
    employee, owner = snapshot.users
    foreign_branch = next(b for b in snapshot.branches if b.id != employee.primary_branch_id)
    other_network = NetworkRecord(uuid4(), "Вторая тестовая сеть")
    other_owner = replace(owner, id=uuid4(), network_id=other_network.id)
    uow.write_initial_snapshot(
        replace(
            snapshot,
            users=(*snapshot.users, other_owner),
            networks=(*snapshot.networks, other_network),
            branches=tuple(
                replace(b, network_id=other_network.id, responsible_user_ids=(other_owner.id,))
                if b.id == foreign_branch.id
                else b
                for b in snapshot.branches
            ),
        )
    )
    with TestClient(app) as own_client, TestClient(app) as other_client:
        login_as_role(own_client, uow, RoleCode.NETWORK_OWNER)
        login_as_role(other_client, uow, RoleCode.NETWORK_OWNER, index=1)
        before = uow.read_snapshot()
        own_path = f"/api/v1/branches/{employee.primary_branch_id}"
        foreign_path = f"/api/v1/branches/{foreign_branch.id}"
        assert own_client.get(foreign_path + "/responsible-users").status_code == 404
        assert other_client.get(own_path + "/responsible-users").status_code == 404
        options = own_client.get(own_path + "/responsible-users").json()
        assert {row["id"] for row in options["candidates"]} == {
            str(employee.id),
            str(owner.id),
        }
        branch = own_client.get(own_path).json()
        forbidden = own_client.patch(
            own_path,
            json={"responsible_user_ids": [str(other_owner.id)]},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{branch["version"]}"'},
        )
        assert forbidden.status_code == 422
        assert uow.read_snapshot().users == before.users
        photo = other_client.post(
            foreign_path + "/photos",
            files={"file": ("foreign.png", make_png_bytes(), "image/png")},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert photo.status_code == 201
        photo_path = f"/api/v1/photos/{photo.json()['id']}"
        assert own_client.get(photo_path + "/metadata").status_code == 404
        assert own_client.get(photo_path).status_code == 404
        assert (
            own_client.delete(
                photo_path,
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
            ).status_code
            == 404
        )
        assert other_client.get(photo_path + "/metadata").status_code == 200


def test_responsibility_rejects_ineligible_inactive_and_multiple_users(
    test_settings: Settings,
) -> None:
    app, _, uow, _ = build_registry_test_app(test_settings)
    snapshot = uow.read_snapshot()
    employee = next(user for user in snapshot.users if user.role_code == RoleCode.EMPLOYEE)
    outside = next(branch for branch in snapshot.branches if branch.id not in employee.branch_ids)
    with TestClient(app) as client:
        admin = login_as_role(client, uow, RoleCode.NETWORK_OWNER)
        path = f"/api/v1/branches/{outside.id}"
        branch = client.get(path).json()
        options = client.get(path + "/responsible-users").json()
        assert str(employee.id) not in {row["id"] for row in options["candidates"]}
        for ids in [[str(employee.id)], [str(uuid4())], [str(admin), str(employee.id)]]:
            response = client.patch(
                path,
                json={"responsible_user_ids": ids},
                headers={
                    "Origin": ALLOWED_ORIGIN,
                    "If-Match": f'"{branch["version"]}"',
                },
            )
            assert response.status_code == 422
        disabled = client.patch(
            f"/api/v1/users/{employee.id}",
            json={"active": False},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": f'"{employee.version}"',
            },
        )
        assert disabled.status_code == 200
        own_path = f"/api/v1/branches/{employee.branch_ids[0]}"
        own = client.get(own_path).json()
        assert str(employee.id) not in {
            row["id"] for row in client.get(own_path + "/responsible-users").json()["candidates"]
        }
        assert (
            client.patch(
                own_path,
                json={"responsible_user_ids": [str(employee.id)]},
                headers={
                    "Origin": ALLOWED_ORIGIN,
                    "If-Match": f'"{own["version"]}"',
                },
            ).status_code
            == 422
        )


def branch_creation_payload(snapshot: Any, postal_code: str = "179996") -> dict[str, Any]:
    return {
        "postal_code": postal_code,
        "settlement_id": str(snapshot.settlements[0].id),
        "branch_type_id": str(snapshot.branch_types[0].id),
        "address": "Синтетическое тестовое ОПС, ул. Проверочная, 1",
        "area_m2": "120",
        "heated_area_m2": "100",
        "placement_type": "embedded",
        "floors": 1,
        "weekly_open_hours": "40",
        "timezone": "Europe/Moscow",
        "schedule": [
            {"weekday": day, "open": "09:00", "close": "17:00"} for day in range(1, 6)
        ],
        "responsible_user_ids": [],
        "heating_kind": "central",
        "custom_values": [
            {"definition_id": str(field.id), "value": True}
            for field in snapshot.custom_field_definitions
            if field.entity_type.value == "branch" and field.required
        ],
    }


def test_only_creator_owner_can_archive_branch_and_creator_cannot_be_forged(
    test_settings: Settings,
) -> None:
    app, _, uow, _ = build_registry_test_app(test_settings)
    snapshot = uow.read_snapshot()
    owner = next(user for user in snapshot.users if user.role_code == RoleCode.NETWORK_OWNER)
    other_owner = replace(owner, id=uuid4(), display_name="Второй руководитель той же сети")
    uow.write_initial_snapshot(
        replace(snapshot, users=(*snapshot.users, other_owner)), allow_overwrite=True
    )
    payload = branch_creation_payload(snapshot)
    headers = {"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())}
    with TestClient(app) as client, TestClient(app) as second:
        owner_id = login_as_role(client, uow, RoleCode.NETWORK_OWNER)
        login_as_role(second, uow, RoleCode.NETWORK_OWNER, index=1)
        forged = client.post(
            "/api/v1/branches",
            json=payload | {"created_by_user_id": str(other_owner.id)},
            headers=headers,
        )
        assert forged.status_code == 422
        created = client.post("/api/v1/branches", json=payload, headers=headers)
        assert created.status_code == 201, created.text
        branch_id = created.json()["id"]
        assert created.json()["created_by_user_id"] == str(owner_id)
        path = f"/api/v1/branches/{branch_id}"
        replayed = client.post("/api/v1/branches", json=payload, headers=headers)
        assert replayed.json() == created.json()
        assert second.get(path).status_code == 200
        before = uow.read_snapshot()
        denied = second.delete(path, headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'})
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "BRANCH_DELETE_NOT_CREATOR"
        assert uow.read_snapshot() == before
        forged_patch = client.patch(
            path,
            json={"created_by_user_id": str(other_owner.id)},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert forged_patch.status_code == 422
        reassigned = client.patch(
            path,
            json={"responsible_user_ids": [str(other_owner.id)]},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert reassigned.status_code == 200
        assert reassigned.json()["created_by_user_id"] == str(owner_id)
        assert (
            second.delete(path, headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"2"'}).status_code
            == 403
        )
        assert (
            client.delete(path, headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'}).status_code
            == 412
        )
        assert (
            client.delete(path, headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"2"'}).status_code
            == 204
        )
        assert client.get(path).status_code == 404
        assert client.get("/api/v1/branches?q=179996").json()["total"] == 0
        archived = next(
            branch for branch in uow.read_snapshot().branches if str(branch.id) == branch_id
        )
        assert archived.archived_at is not None
        assert archived.created_by_user_id == owner_id
        assert uow.read_snapshot().users == before.users
        login_as_role(client, uow, RoleCode.EMPLOYEE)
        assert client.post("/api/v1/branches", json=payload, headers=headers).status_code == 403
        assert (
            client.delete(path, headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"3"'}).status_code
            == 403
        )


def test_legacy_branch_creator_comes_from_creation_audit_after_restart(
    test_settings: Settings,
) -> None:
    app, _, uow, _ = build_registry_test_app(test_settings)
    payload = branch_creation_payload(uow.read_snapshot(), "179995")
    with TestClient(app) as client:
        owner_id = login_as_role(client, uow, RoleCode.NETWORK_OWNER)
        created = client.post(
            "/api/v1/branches",
            json=payload,
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert created.status_code == 201
        branch_id = created.json()["id"]
    assert test_settings.state_file is not None
    raw = json.loads(test_settings.state_file.read_text(encoding="utf-8"))
    for branch in raw["collections"]["branches"]:
        branch.pop("created_by_user_id", None)
    test_settings.state_file.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    app, _, uow, _ = build_registry_test_app(test_settings, seed_initial=False)
    with TestClient(app) as client:
        login_as_role(client, uow, RoleCode.NETWORK_OWNER)
        assert client.get(f"/api/v1/branches/{branch_id}").json()["created_by_user_id"] == str(
            owner_id
        )
        assert client.get("/api/v1/branches?q=179995").json()["items"][0][
            "created_by_user_id"
        ] == str(owner_id)
        assert (
            client.delete(
                f"/api/v1/branches/{branch_id}",
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
            ).status_code
            == 204
        )


@pytest.mark.parametrize("dependency", ["meter", "task"])
def test_creator_cannot_archive_ops_with_active_dependencies(
    test_settings: Settings, dependency: str
) -> None:
    app, _, uow, _ = build_registry_test_app(test_settings)
    with TestClient(app) as client:
        login_as_role(client, uow, RoleCode.NETWORK_OWNER)
        created = client.post(
            "/api/v1/branches",
            json=branch_creation_payload(uow.read_snapshot()),
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert created.status_code == 201
        branch_id = UUID(created.json()["id"])
        snapshot = uow.read_snapshot()
        if dependency == "meter":
            meter = replace(
                snapshot.meters[0],
                id=uuid4(),
                branch_id=branch_id,
                retired_at=None,
                equipment_id=None,
                replacement_of_id=None,
                archived_at=None,
            )
            snapshot = replace(snapshot, meters=(*snapshot.meters, meter))
        else:
            task = replace(
                snapshot.maintenance_tasks[0],
                id=uuid4(),
                branch_id=branch_id,
                status=TaskStatus.PLANNED,
                series_id=None,
                recurrence_days=None,
                archived_at=None,
            )
            snapshot = replace(snapshot, maintenance_tasks=(*snapshot.maintenance_tasks, task))
        uow.write_initial_snapshot(snapshot, allow_overwrite=True)
        denied = client.delete(
            f"/api/v1/branches/{branch_id}", headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'}
        )
        assert denied.status_code == 409
        assert denied.json()["error"]["code"] == (
            "BRANCH_HAS_ACTIVE_METERS" if dependency == "meter" else "BRANCH_HAS_ACTIVE_TASKS"
        )
        assert uow.read_snapshot() == snapshot
