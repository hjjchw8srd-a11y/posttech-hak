import json
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import jsonschema
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.auth import router as auth_router
from app.api.errors import register_domain_exception_handlers
from app.api.routes.branches import router as branches_router
from app.api.routes.catalogs import router as catalogs_router
from app.api.routes.custom_fields import router as custom_fields_router
from app.api.routes.media import router as media_router
from app.api.routes.users import router as users_router
from app.config import Settings
from app.domain.access_scope import AccessScope
from app.domain.clock import ensure_utc
from app.domain.common import (
    HeatingKind,
    ImportPreviewRecord,
    ImportPreviewState,
    RoleCode,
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
    resp = client.post(
        "/api/v1/auth/demo-session",
        json={"user_id": str(target.id)},
        headers={"Origin": ALLOWED_ORIGIN},
    )
    assert resp.status_code == 200
    return target.id


def test_responsibility_assignment_preserves_permissions_and_audits(
    test_settings: Settings,
) -> None:
    from app.domain.access_scope import build_access_scope

    app, _, uow, _ = build_registry_test_app(test_settings)
    before = uow.read_snapshot()
    employee = next(user for user in before.users if user.role_code == RoleCode.EMPLOYEE)
    branch_id = employee.branch_ids[0]
    original_scope = build_access_scope(employee, before)
    with TestClient(app) as client:
        manager_id = login_as_role(client, uow, RoleCode.MANAGER)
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


def test_responsibility_rejects_ineligible_inactive_and_multiple_users(
    test_settings: Settings,
) -> None:
    app, _, uow, _ = build_registry_test_app(test_settings)
    snapshot = uow.read_snapshot()
    employee = next(user for user in snapshot.users if user.role_code == RoleCode.EMPLOYEE)
    outside = next(branch for branch in snapshot.branches if branch.id not in employee.branch_ids)
    with TestClient(app) as client:
        admin = login_as_role(client, uow, RoleCode.ADMIN)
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
        regional_id = login_as_role(client, uow, RoleCode.REGIONAL_MANAGER)
        regional = next(user for user in snapshot.users if user.id == regional_id)
        settlements = {item.id: item for item in snapshot.settlements}
        foreign = next(
            b
            for b in snapshot.branches
            if settlements[b.settlement_id].region_id not in regional.region_ids
        )
        assert client.get(f"/api/v1/branches/{foreign.id}/responsible-users").status_code == 404


def test_branches_crud_filters_sort_pagination_and_restart_persistence(
    test_settings: Settings,
) -> None:
    app, _, uow, _ = build_registry_test_app(test_settings)
    snap = uow.read_snapshot()
    settlement = snap.settlements[0]
    branch_type = snap.branch_types[0]
    maint_west = next(u for u in snap.users if u.role_code == RoleCode.MAINTENANCE and u.region_ids)
    other_region = next(r for r in snap.regions if r.id != settlement.region_id)
    foreign_settlement = next(s for s in snap.settlements if s.region_id == other_region.id)

    with TestClient(app) as client:
        assert client.get("/api/v1/branches").status_code == 401
        login_as_role(client, uow, RoleCode.MANAGER)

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
        assert blocked_archive.status_code == 409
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
    west_reg = next(u for u in snap.users if u.role_code == RoleCode.REGIONAL_MANAGER)
    west_settlements = [s for s in snap.settlements if s.region_id in set(west_reg.region_ids)]
    east_settlement = next(
        s for s in snap.settlements if s.region_id not in set(west_reg.region_ids)
    )
    east_branch = next(b for b in snap.branches if b.settlement_id == east_settlement.id)
    east_maint = next(
        u
        for u in snap.users
        if u.role_code == RoleCode.MAINTENANCE
        and not set(u.region_ids).intersection(set(west_reg.region_ids))
    )
    employee = next(u for u in snap.users if u.role_code == RoleCode.EMPLOYEE)
    req_def = next(
        d for d in snap.custom_field_definitions if d.entity_type.value == "branch" and d.required
    )

    with TestClient(app) as client:
        login_as_role(client, uow, RoleCode.REGIONAL_MANAGER)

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

        out_of_scope_tz = client.patch(
            f"/api/v1/branches/{east_branch.id}",
            json={"timezone": "Asia/Vladivostok"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{east_branch.version}"'},
        )
        assert out_of_scope_tz.status_code == 404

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

        bad_user_assign = client.patch(
            f"/api/v1/branches/{fresh_id}",
            json={"responsible_user_ids": [str(east_maint.id)]},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert bad_user_assign.status_code == 422

        bad_emp_assign = client.patch(
            f"/api/v1/branches/{fresh_id}",
            json={"responsible_user_ids": [str(employee.id)]},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert bad_emp_assign.status_code == 422

        forbidden_move = client.patch(
            f"/api/v1/branches/{fresh_id}",
            json={"settlement_id": str(east_settlement.id)},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert forbidden_move.status_code == 404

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
            login_as_role(admin_client, uow, RoleCode.ADMIN)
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
    maint = next(u for u in snap.users if u.role_code == RoleCode.MAINTENANCE)
    own_branch_id = employee.branch_ids[0]
    maint_branch_id = next(
        b.id
        for b in snap.branches
        if any(
            s.id == b.settlement_id and s.region_id in set(maint.region_ids)
            for s in snap.settlements
        )
    )
    foreign_branch = next(
        b
        for b in snap.branches
        if b.id != own_branch_id
        and any(
            s.id == b.settlement_id and s.region_id not in set(maint.region_ids)
            for s in snap.settlements
        )
    )
    foreign_eq = next(e for e in snap.equipment if e.branch_id == foreign_branch.id)
    eq_linked_to_meter = next(
        e for e in snap.equipment if any(m.equipment_id == e.id for m in snap.meters)
    )

    with TestClient(app) as emp_client, TestClient(app) as maint_client:
        login_as_role(emp_client, uow, RoleCode.EMPLOYEE)
        login_as_role(maint_client, uow, RoleCode.MAINTENANCE)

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

        assert (
            maint_client.post(
                "/api/v1/branches",
                json={
                    "postal_code": "177777",
                    "settlement_id": str(snap.settlements[0].id),
                    "branch_type_id": str(snap.branch_types[0].id),
                    "address": "Запрещённое создание",
                    "area_m2": "100",
                    "floors": 1,
                    "weekly_open_hours": "40",
                    "timezone": "Europe/Moscow",
                    "schedule": [],
                    "responsible_user_ids": [],
                    "heating_kind": HeatingKind.CENTRAL.value,
                },
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            ).status_code
            == 403
        )
        assert (
            maint_client.post(
                "/api/v1/equipment",
                json={
                    "branch_id": str(foreign_branch.id),
                    "name": "Чужое оборудование",
                    "equipment_type_id": str(snap.equipment_types[0].id),
                    "serial_number": None,
                    "installed_on": None,
                },
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            ).status_code
            == 404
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

        eq_branch = next(b for b in snap.branches if b.id == eq_linked_to_meter.branch_id)
        if any(
            s.id == eq_branch.settlement_id and s.region_id in set(maint.region_ids)
            for s in snap.settlements
        ):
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


def test_catalogs_crud_archive_history_and_used_resource_type_lock(
    test_settings: Settings,
) -> None:
    app, _, uow, _ = build_registry_test_app(test_settings)
    snap = uow.read_snapshot()
    used_res = snap.resource_types[0]

    with TestClient(app) as mgr_client, TestClient(app) as admin_client:
        login_as_role(mgr_client, uow, RoleCode.MANAGER)
        login_as_role(admin_client, uow, RoleCode.ADMIN)

        assert (
            mgr_client.post(
                "/api/v1/catalogs/branch-types",
                json={"code": "mini", "name": "Мини", "active": True},
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            ).status_code
            == 403
        )

        bt_resp = admin_client.post(
            "/api/v1/catalogs/branch-types",
            json={"code": "kiosk", "name": "Почтовый киоск", "active": True},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert bt_resp.status_code == 201
        assert_matches_openapi("BranchType", bt_resp.json())
        bt_id = bt_resp.json()["id"]

        branch_resp = admin_client.post(
            "/api/v1/branches",
            json={
                "postal_code": "176666",
                "settlement_id": str(snap.settlements[0].id),
                "branch_type_id": bt_id,
                "address": "Тверь, киоск",
                "area_m2": "40",
                "floors": 1,
                "weekly_open_hours": "40",
                "timezone": "Europe/Moscow",
                "schedule": [],
                "responsible_user_ids": [],
                "heating_kind": HeatingKind.ELECTRIC.value,
                "custom_values": [
                    {
                        "definition_id": str(
                            next(
                                d.id
                                for d in snap.custom_field_definitions
                                if d.entity_type.value == "branch" and d.required
                            )
                        ),
                        "value": False,
                    }
                ],
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert branch_resp.status_code == 201
        branch_id = branch_resp.json()["id"]

        assert (
            admin_client.delete(
                f"/api/v1/catalogs/branch-types/{bt_id}",
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
            ).status_code
            == 204
        )
        assert admin_client.get(f"/api/v1/branches/{branch_id}").status_code == 200
        archived_ref_branch = admin_client.post(
            "/api/v1/branches",
            json={
                "postal_code": "176667",
                "settlement_id": str(snap.settlements[0].id),
                "branch_type_id": bt_id,
                "address": "Тверь, отказ",
                "area_m2": "40",
                "floors": 1,
                "weekly_open_hours": "40",
                "timezone": "Europe/Moscow",
                "schedule": [],
                "responsible_user_ids": [],
                "heating_kind": HeatingKind.ELECTRIC.value,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert archived_ref_branch.status_code == 409

        locked_unit = admin_client.patch(
            f"/api/v1/catalogs/resource-types/{used_res.id}",
            json={"unit": "m3"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{used_res.version}"'},
        )
        assert locked_unit.status_code == 409

        allowed_label = admin_client.patch(
            f"/api/v1/catalogs/resource-types/{used_res.id}",
            json={"name": "Электроэнергия (уточн.)"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{used_res.version}"'},
        )
        assert allowed_label.status_code == 200

        unused_res = admin_client.post(
            "/api/v1/catalogs/resource-types",
            json={
                "code": "steam",
                "name": "Пар",
                "unit": "custom",
                "unit_label": "Гкал",
                "analytic_kind": "custom",
                "active": True,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert unused_res.status_code == 201
        unused_id = unused_res.json()["id"]
        assert (
            admin_client.patch(
                f"/api/v1/catalogs/resource-types/{unused_id}",
                json={"unit": "gcal"},
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
            ).status_code
            == 200
        )

        bad_mt = admin_client.post(
            "/api/v1/catalogs/maintenance-types",
            json={
                "code": "bad",
                "name": "Ноль",
                "active": True,
                "default_interval_days": 0,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert bad_mt.status_code == 422

        contractor = admin_client.post(
            "/api/v1/catalogs/contractors",
            json={"name": "ООО Тест Подряд", "contact_label": "Контакт"},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert contractor.status_code == 201
        assert_matches_openapi("Contractor", contractor.json())
        contractors_list = admin_client.get("/api/v1/catalogs/contractors?sort=-name")
        assert contractors_list.status_code == 200
        assert_matches_openapi("ContractorList", contractors_list.json())


def test_users_roles_audit_last_admin_guard_and_scope_session_invalidation(
    test_settings: Settings,
) -> None:
    app, clock, uow, _ = build_registry_test_app(test_settings)
    snap = uow.read_snapshot()
    employee = next(u for u in snap.users if u.role_code == RoleCode.EMPLOYEE)
    admin = next(u for u in snap.users if u.role_code == RoleCode.ADMIN)
    second_branch_id = snap.branches[1].id

    emp_scope = AccessScope(
        user_id=employee.id,
        role_code=RoleCode.EMPLOYEE,
        scope_revision=employee.version,
        is_global=False,
        allowed_region_ids=frozenset(),
        allowed_branch_ids=frozenset(employee.branch_ids),
        primary_branch_id=employee.branch_ids[0],
    )
    now = clock.now()
    preview_id = uuid4()
    with uow.transaction() as tx:
        tx.import_previews.add(
            ImportPreviewRecord(
                id=preview_id,
                version=1,
                created_at=now,
                updated_at=now,
                archived_at=None,
                owner_id=employee.id,
                scope_revision=employee.version,
                file_hash="hash-1",
                normalized_rows=({"row": 1},),
                errors=(),
                expires_at=now + timedelta(minutes=30),
                state=ImportPreviewState.VALIDATED,
                result=None,
            ),
            emp_scope,
        )
        tx.commit()

    with (
        TestClient(app) as emp_client,
        TestClient(app) as mgr_client,
        TestClient(app) as admin_client,
    ):
        login_as_role(emp_client, uow, RoleCode.EMPLOYEE)
        login_as_role(mgr_client, uow, RoleCode.MANAGER)
        login_as_role(admin_client, uow, RoleCode.ADMIN)

        roles_resp = emp_client.get("/api/v1/roles")
        assert roles_resp.status_code == 200
        assert_matches_openapi("RoleList", roles_resp.json())
        assert roles_resp.json()["total"] == 5

        assert mgr_client.get("/api/v1/users").status_code == 403
        assert mgr_client.get("/api/v1/audit").status_code == 403

        bad_user = admin_client.post(
            "/api/v1/users",
            json={
                "display_name": "Невалидный",
                "role_code": "employee",
                "branch_ids": [],
                "region_ids": [],
                "active": True,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert bad_user.status_code == 422

        self_demote = admin_client.patch(
            f"/api/v1/users/{admin.id}",
            json={"role_code": "manager"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{admin.version}"'},
        )
        assert self_demote.status_code == 409

        self_deactivate = admin_client.patch(
            f"/api/v1/users/{admin.id}",
            json={"active": False},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{admin.version}"'},
        )
        assert self_deactivate.status_code == 409

        self_delete = admin_client.delete(
            f"/api/v1/users/{admin.id}",
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{admin.version}"'},
        )
        assert self_delete.status_code == 409

        second_admin = admin_client.post(
            "/api/v1/users",
            json={
                "display_name": "Второй администратор",
                "role_code": "admin",
                "branch_ids": [],
                "region_ids": [],
                "active": True,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert second_admin.status_code == 201
        second_admin_id = second_admin.json()["id"]

        assert (
            admin_client.delete(
                f"/api/v1/users/{second_admin_id}",
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
            ).status_code
            == 204
        )

        clock.advance(minutes=1)
        scope_patch = admin_client.patch(
            f"/api/v1/users/{employee.id}",
            json={"branch_ids": [str(second_branch_id)]},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{employee.version}"'},
        )
        assert scope_patch.status_code == 200
        assert scope_patch.headers["etag"] == '"2"'

        assert emp_client.get("/api/v1/auth/me").status_code == 401
        assert mgr_client.get("/api/v1/auth/me").status_code == 200

        after_snap = uow.read_snapshot()
        expired_preview = next(p for p in after_snap.import_previews if p.id == preview_id)
        assert expired_preview.expires_at == clock.now()

        audit_resp = admin_client.get(f"/api/v1/audit?entity_id={employee.id}&sort=-timestamp")
        assert audit_resp.status_code == 200
        audit_body = audit_resp.json()
        assert_matches_openapi("AuditList", audit_body)
        assert audit_body["total"] >= 1
        assert "token_hash" not in json.dumps(audit_body)
