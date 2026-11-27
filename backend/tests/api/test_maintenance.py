import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import jsonschema
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from legacy_seed.config import DEFAULT_AS_OF_ISO
from legacy_seed.generator import build_seed_snapshot

from app.api.auth import router as auth_router
from app.api.errors import register_domain_exception_handlers
from app.api.routes.branches import router as branches_router
from app.api.routes.catalogs import router as catalogs_router
from app.api.routes.custom_fields import router as custom_fields_router
from app.api.routes.maintenance import router as maintenance_router
from app.config import Settings
from app.domain.clock import ensure_utc
from app.domain.common import CustomFieldEntityType, RoleCode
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


def _load_openapi_spec() -> dict[str, Any]:
    with OPENAPI_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def assert_matches_openapi(schema_name: str, payload: Any) -> None:
    spec = _load_openapi_spec()
    schema = {"$ref": f"#/components/schemas/{schema_name}", **spec}
    validator_cls = jsonschema.validators.validator_for(spec)
    validator_cls(schema).validate(payload)


def build_maintenance_test_app(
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
        maintenance_router,
    ):
        app.include_router(router)
    return app, active_clock, uow, scenario_ids


def login_as_user(client: TestClient, user_id: UUID) -> None:
    resp = client.post(
        "/api/v1/auth/demo-session",
        json={"user_id": str(user_id)},
        headers={"Origin": ALLOWED_ORIGIN},
    )
    assert resp.status_code == 200


def login_as_role(client: TestClient, uow: JsonUnitOfWork, role_code: RoleCode) -> UUID:
    snapshot = uow.read_snapshot()
    target = next(item for item in snapshot.users if item.role_code == role_code)
    login_as_user(client, target.id)
    return target.id


def test_tasks_crud_filters_calendar_custom_values_and_restart(
    test_settings: Settings,
) -> None:
    app, clock, uow, _ = build_maintenance_test_app(test_settings)
    snap = uow.read_snapshot()
    settlement_region = {s.id: s.region_id for s in snap.settlements}
    maint = next(u for u in snap.users if u.role_code == RoleCode.MAINTENANCE and u.region_ids)
    branch = next(
        b for b in snap.branches if settlement_region[b.settlement_id] in maint.region_ids
    )
    other_in_scope_region = next(
        rid for rid in maint.region_ids if rid != settlement_region[branch.settlement_id]
    )
    other_in_scope_settlement = next(
        s for s in snap.settlements if s.region_id == other_in_scope_region
    )
    other_region = next(r for r in snap.regions if r.id not in maint.region_ids)
    foreign_settlement = next(s for s in snap.settlements if s.region_id == other_region.id)
    foreign_maint = next(
        u
        for u in snap.users
        if u.role_code == RoleCode.MAINTENANCE
        and settlement_region[branch.settlement_id] not in u.region_ids
    )
    mt = next(m for m in snap.maintenance_types if m.active and m.archived_at is None)
    contractor = next(c for c in snap.contractors if c.archived_at is None)
    task_cf_def = next(
        d
        for d in snap.custom_field_definitions
        if d.entity_type == CustomFieldEntityType.TASK and d.archived_at is None
    )

    with TestClient(app) as client:
        assert client.get("/api/v1/tasks").status_code == 401
        assert client.get("/api/v1/notifications").status_code == 401

        login_as_user(client, maint.id)

        bad_sort = client.get("/api/v1/tasks?sort=unknown")
        assert bad_sort.status_code == 422
        assert_matches_openapi("Error", bad_sort.json())

        bad_range = client.get(
            "/api/v1/tasks?from=2026-12-01T00:00:00Z&to=2026-11-01T00:00:00Z"
        )
        assert bad_range.status_code == 422

        incompat = client.get(
            f"/api/v1/tasks?region_id={settlement_region[branch.settlement_id]}"
            f"&settlement_id={other_in_scope_settlement.id}"
        )
        assert incompat.status_code == 422
        assert incompat.json()["error"]["code"] == "INCOMPATIBLE_GEOGRAPHY"
        assert (
            client.get(f"/api/v1/tasks?settlement_id={foreign_settlement.id}").status_code == 404
        )

        base_payload = {
            "branch_id": str(branch.id),
            "maintenance_type_id": str(mt.id),
            "title": "  Проверка вводного автомата  ",
            "assigned_user_id": str(maint.id),
            "contractor_id": str(contractor.id),
            "due_at": "2026-12-01T22:00:00Z",
            "status": "planned",
            "recurrence_days": 30,
            "custom_values": [{"definition_id": str(task_cf_def.id), "value": True}],
        }

        bad_completed = client.post(
            "/api/v1/tasks",
            json={**base_payload, "status": "completed"},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert bad_completed.status_code == 422

        bad_recurrence = client.post(
            "/api/v1/tasks",
            json={**base_payload, "recurrence_days": 0},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert bad_recurrence.status_code == 422

        bad_assignee = client.post(
            "/api/v1/tasks",
            json={**base_payload, "assigned_user_id": str(foreign_maint.id)},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert bad_assignee.status_code == 422
        assert bad_assignee.json()["error"]["code"] == "USER_OUT_OF_SCOPE"

        idem_key = str(uuid4())
        created = client.post(
            "/api/v1/tasks",
            json=base_payload,
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": idem_key},
        )
        assert created.status_code == 201
        assert created.headers["ETag"] == '"1"'
        task_body = created.json()
        assert_matches_openapi("Task", task_body)
        assert task_body["title"] == "Проверка вводного автомата"
        assert task_body["occurrence_date"] == "2026-12-02"
        assert task_body["series_id"] is not None
        task_id = task_body["id"]

        replay = client.post(
            "/api/v1/tasks",
            json=base_payload,
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": idem_key},
        )
        assert replay.status_code == 201
        assert replay.json()["id"] == task_id

        idem_conflict = client.post(
            "/api/v1/tasks",
            json={**base_payload, "title": "Другая работа"},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": idem_key},
        )
        assert idem_conflict.status_code == 409

        cf_vals = client.get(f"/api/v1/tasks/{task_id}/custom-values")
        assert cf_vals.status_code == 200
        assert cf_vals.json()["values"][0]["value"] is True

        calendar_list = client.get(
            f"/api/v1/tasks?branch_id={branch.id}&status=planned"
            "&from=2026-12-01T22:00:00Z&to=2026-12-03T00:00:00Z"
            f"&contractor_id={contractor.id}&sort=-due_at"
        )
        assert calendar_list.status_code == 200
        assert_matches_openapi("TaskList", calendar_list.json())
        assert [item["id"] for item in calendar_list.json()["items"]] == [task_id]

        half_open_excl = client.get(
            f"/api/v1/tasks?branch_id={branch.id}"
            "&from=2026-11-30T00:00:00Z&to=2026-12-01T22:00:00Z"
        )
        assert half_open_excl.status_code == 200
        assert all(item["id"] != task_id for item in half_open_excl.json()["items"])

        assert (
            client.patch(
                f"/api/v1/tasks/{task_id}",
                json={"status": "in_progress"},
                headers={"Origin": ALLOWED_ORIGIN},
            ).status_code
            == 428
        )
        assert (
            client.patch(
                f"/api/v1/tasks/{task_id}",
                json={"status": "in_progress"},
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"99"'},
            ).status_code
            == 412
        )
        assert (
            client.patch(
                f"/api/v1/tasks/{task_id}",
                json={"status": "completed"},
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
            ).status_code
            == 422
        )

        patched = client.patch(
            f"/api/v1/tasks/{task_id}",
            json={"status": "in_progress", "contractor_id": None, "title": "В работе"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert patched.status_code == 200
        assert patched.headers["ETag"] == '"2"'
        assert patched.json()["contractor_id"] is None

        cancel_payload = {
            **base_payload,
            "title": "Отменяемая работа",
            "due_at": "2026-12-10T09:00:00Z",
            "recurrence_days": None,
            "custom_values": [],
        }
        cancelled_id = client.post(
            "/api/v1/tasks",
            json=cancel_payload,
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        ).json()["id"]
        cancelled = client.patch(
            f"/api/v1/tasks/{cancelled_id}",
            json={"status": "cancelled"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert cancelled.status_code == 200
        reopen = client.patch(
            f"/api/v1/tasks/{cancelled_id}",
            json={"status": "planned"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"2"'},
        )
        assert reopen.status_code == 409
        assert reopen.json()["error"]["code"] == "TASK_ALREADY_CLOSED"

        to_archive_id = client.post(
            "/api/v1/tasks",
            json={**cancel_payload, "title": "Архивируемая работа"},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        ).json()["id"]
        deleted = client.delete(
            f"/api/v1/tasks/{to_archive_id}",
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert deleted.status_code == 204
        assert client.get(f"/api/v1/tasks/{to_archive_id}").status_code == 404

    restarted_app, _, _, _ = build_maintenance_test_app(
        test_settings, clock=clock, seed_initial=False
    )
    with TestClient(restarted_app) as client2:
        login_as_user(client2, maint.id)
        persisted = client2.get(f"/api/v1/tasks/{task_id}")
        assert persisted.status_code == 200
        assert persisted.json()["status"] == "in_progress"
        assert persisted.json()["title"] == "В работе"
        assert client2.get(f"/api/v1/tasks/{to_archive_id}").status_code == 404


def test_complete_task_idempotency_logs_and_recurrence_lifecycle(
    test_settings: Settings,
) -> None:
    app, clock, uow, _ = build_maintenance_test_app(test_settings)
    snap = uow.read_snapshot()
    maint = next(u for u in snap.users if u.role_code == RoleCode.MAINTENANCE and u.region_ids)
    settlement_region = {s.id: s.region_id for s in snap.settlements}
    branch = next(
        b for b in snap.branches if settlement_region[b.settlement_id] in maint.region_ids
    )
    mt = next(m for m in snap.maintenance_types if m.active and m.archived_at is None)
    task_cf_def = next(
        d
        for d in snap.custom_field_definitions
        if d.entity_type == CustomFieldEntityType.TASK and d.archived_at is None
    )

    with TestClient(app) as client:
        login_as_user(client, maint.id)
        created = client.post(
            "/api/v1/tasks",
            json={
                "branch_id": str(branch.id),
                "maintenance_type_id": str(mt.id),
                "title": "Регламентное ТО узла",
                "assigned_user_id": str(maint.id),
                "contractor_id": None,
                "due_at": "2026-11-25T09:00:00Z",
                "status": "planned",
                "recurrence_days": 30,
                "custom_values": [{"definition_id": str(task_cf_def.id), "value": True}],
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert created.status_code == 201
        task_id = created.json()["id"]
        series_id = created.json()["series_id"]

        empty_logs = client.get(f"/api/v1/tasks/{task_id}/logs")
        assert empty_logs.status_code == 200
        assert_matches_openapi("MaintenanceLogList", empty_logs.json())
        assert empty_logs.json()["total"] == 0

        complete_payload = {
            "performed_at": "2026-11-26T10:00:00Z",
            "note": "Узел осмотрен, протянуты контакты.",
            "outcome": "Исправно",
        }
        stale_complete = client.post(
            f"/api/v1/tasks/{task_id}/complete",
            json=complete_payload,
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"99"',
                "Idempotency-Key": str(uuid4()),
            },
        )
        assert stale_complete.status_code == 412

        complete_key = str(uuid4())
        done_resp = client.post(
            f"/api/v1/tasks/{task_id}/complete",
            json=complete_payload,
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": complete_key,
            },
        )
        assert done_resp.status_code == 200
        assert done_resp.headers["ETag"] == '"2"'
        assert_matches_openapi("Task", done_resp.json())
        assert done_resp.json()["status"] == "completed"

        replay_done = client.post(
            f"/api/v1/tasks/{task_id}/complete",
            json=complete_payload,
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": complete_key,
            },
        )
        assert replay_done.status_code == 200
        assert replay_done.headers["ETag"] == '"2"'
        assert replay_done.json()["status"] == "completed"

        for etag in ('"1"', '"2"'):
            repeat_new_key = client.post(
                f"/api/v1/tasks/{task_id}/complete",
                json=complete_payload,
                headers={
                    "Origin": ALLOWED_ORIGIN,
                    "If-Match": etag,
                    "Idempotency-Key": str(uuid4()),
                },
            )
            assert repeat_new_key.status_code == 409
            assert repeat_new_key.json()["error"]["code"] == "TASK_ALREADY_CLOSED"

        patch_completed = client.patch(
            f"/api/v1/tasks/{task_id}",
            json={"status": "planned"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"2"'},
        )
        assert patch_completed.status_code == 409

        archive_completed = client.delete(
            f"/api/v1/tasks/{task_id}",
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"2"'},
        )
        assert archive_completed.status_code == 409

        logs_resp = client.get(f"/api/v1/tasks/{task_id}/logs")
        assert logs_resp.status_code == 200
        assert_matches_openapi("MaintenanceLogList", logs_resp.json())
        assert logs_resp.json()["total"] == 1
        assert logs_resp.json()["items"][0]["performed_at"] == "2026-11-26T10:00:00Z"
        assert logs_resp.json()["items"][0]["author_user_id"] == str(maint.id)

        all_branch_tasks = client.get(
            f"/api/v1/tasks?branch_id={branch.id}&status=planned&limit=100"
        ).json()["items"]
        series_next = [item for item in all_branch_tasks if item["series_id"] == series_id]
        assert len(series_next) == 1
        next_task = series_next[0]
        assert next_task["occurrence_date"] == "2026-12-25"
        assert next_task["due_at"] == "2026-12-25T09:00:00Z"

        next_cf = client.get(f"/api/v1/tasks/{next_task['id']}/custom-values")
        assert next_cf.status_code == 200
        assert next_cf.json()["values"][0]["value"] is True

    restarted_app, _, _, _ = build_maintenance_test_app(
        test_settings, clock=clock, seed_initial=False
    )
    with TestClient(restarted_app) as client2:
        login_as_user(client2, maint.id)
        assert client2.get(f"/api/v1/tasks/{task_id}").json()["status"] == "completed"
        assert client2.get(f"/api/v1/tasks/{task_id}/logs").json()["total"] == 1
        assert client2.get(f"/api/v1/tasks/{next_task['id']}").status_code == 200


def test_notifications_clock_overdue_dedupe_read_and_closure(
    test_settings: Settings,
) -> None:
    app, clock, uow, scenario_ids = build_maintenance_test_app(test_settings)
    snap = uow.read_snapshot()
    maint = next(u for u in snap.users if u.role_code == RoleCode.MAINTENANCE and u.region_ids)
    settlement_region = {s.id: s.region_id for s in snap.settlements}
    branch = next(
        b for b in snap.branches if settlement_region[b.settlement_id] in maint.region_ids
    )
    mt = next(m for m in snap.maintenance_types if m.active and m.archived_at is None)
    overdue_verif_id = scenario_ids["overdue_verification"]
    completed_seed_task = next(
        t for t in snap.maintenance_tasks if t.status.value == "completed"
    )

    with TestClient(app) as client:
        login_as_user(client, maint.id)

        due_in_10d = client.post(
            "/api/v1/tasks",
            json={
                "branch_id": str(branch.id),
                "maintenance_type_id": str(mt.id),
                "title": "Плановая работа через 10 дней",
                "assigned_user_id": str(maint.id),
                "contractor_id": None,
                "due_at": (clock.now() + timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": "planned",
                "recurrence_days": None,
                "custom_values": [],
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert due_in_10d.status_code == 201
        tracked_task_id = due_in_10d.json()["id"]

        closed_past = client.post(
            "/api/v1/tasks",
            json={
                "branch_id": str(branch.id),
                "maintenance_type_id": str(mt.id),
                "title": "Отменённая просроченная",
                "assigned_user_id": str(maint.id),
                "contractor_id": None,
                "due_at": (clock.now() - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": "cancelled",
                "recurrence_days": None,
                "custom_values": [],
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert closed_past.status_code == 201
        cancelled_past_id = closed_past.json()["id"]

        first_notif = client.get("/api/v1/notifications?limit=100")
        assert first_notif.status_code == 200
        assert_matches_openapi("NotificationList", first_notif.json())
        items_1 = first_notif.json()["items"]
        assert any(
            item["task_id"] == overdue_verif_id and item["kind"] == "overdue"
            for item in items_1
        )
        assert all(item["task_id"] != tracked_task_id for item in items_1)
        assert all(item["task_id"] != cancelled_past_id for item in items_1)
        assert all(item["task_id"] != str(completed_seed_task.id) for item in items_1)
        allowed_branches = {
            b.id
            for b in snap.branches
            if settlement_region[b.settlement_id] in maint.region_ids
        }
        task_branch = {t.id: t.branch_id for t in snap.maintenance_tasks}
        for item in items_1:
            if UUID(item["task_id"]) in task_branch:
                assert task_branch[UUID(item["task_id"])] in allowed_branches

        second_notif = client.get("/api/v1/notifications?limit=100")
        assert second_notif.status_code == 200
        assert [i["id"] for i in second_notif.json()["items"]] == [i["id"] for i in items_1]

        clock.advance(days=4)
        login_as_user(client, maint.id)
        at_due_window = client.get("/api/v1/notifications?limit=100")
        assert at_due_window.status_code == 200
        due_notifs = [
            item
            for item in at_due_window.json()["items"]
            if item["task_id"] == tracked_task_id
        ]
        assert len(due_notifs) == 1
        assert due_notifs[0]["kind"] == "due"

        clock.advance(days=7)
        login_as_user(client, maint.id)
        at_overdue = client.get("/api/v1/notifications?limit=100")
        assert at_overdue.status_code == 200
        tracked_notifs = [
            item for item in at_overdue.json()["items"] if item["task_id"] == tracked_task_id
        ]
        assert {item["kind"] for item in tracked_notifs} == {"due", "overdue"}

        at_overdue_repeat = client.get("/api/v1/notifications?limit=100")
        assert len(at_overdue_repeat.json()["items"]) == len(at_overdue.json()["items"])

        overdue_notif = next(item for item in tracked_notifs if item["kind"] == "overdue")
        assert overdue_notif["read_at"] is None
        read_key = str(uuid4())
        read_resp = client.post(
            f"/api/v1/notifications/{overdue_notif['id']}/read",
            json={},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": read_key,
            },
        )
        assert read_resp.status_code == 200
        assert read_resp.headers["ETag"] == '"2"'
        assert_matches_openapi("Notification", read_resp.json())
        assert read_resp.json()["read_at"] is not None

        read_replay = client.post(
            f"/api/v1/notifications/{overdue_notif['id']}/read",
            json={},
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": read_key,
            },
        )
        assert read_replay.status_code == 200
        assert read_replay.headers["ETag"] == '"2"'

        done = client.post(
            f"/api/v1/tasks/{tracked_task_id}/complete",
            json={
                "performed_at": clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                "note": "Выполнено после напоминания",
                "outcome": "Готово",
            },
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": str(uuid4()),
            },
        )
        assert done.status_code == 200

        after_complete = client.get("/api/v1/notifications?limit=100").json()["items"]
        tracked_after = [item for item in after_complete if item["task_id"] == tracked_task_id]
        assert all(item["read_at"] is not None for item in tracked_after)


def test_rbac_employee_assigned_only_foreign_scope_and_archived_catalog(
    test_settings: Settings,
) -> None:
    app, _, uow, _ = build_maintenance_test_app(test_settings)
    snap = uow.read_snapshot()
    employee = next(u for u in snap.users if u.role_code == RoleCode.EMPLOYEE and u.branch_ids)
    own_branch_id = employee.branch_ids[0]
    settlement_region = {s.id: s.region_id for s in snap.settlements}
    own_branch = next(b for b in snap.branches if b.id == own_branch_id)
    own_region_id = settlement_region[own_branch.settlement_id]
    reg_mgr = next(
        u
        for u in snap.users
        if u.role_code == RoleCode.REGIONAL_MANAGER and own_region_id in u.region_ids
    )
    maint_in_scope = next(
        u
        for u in snap.users
        if u.role_code == RoleCode.MAINTENANCE and own_region_id in u.region_ids
    )
    foreign_branch = next(
        b for b in snap.branches if settlement_region[b.settlement_id] not in reg_mgr.region_ids
    )
    mt = next(m for m in snap.maintenance_types if m.active and m.archived_at is None)

    with TestClient(app) as client:
        login_as_role(client, uow, RoleCode.MANAGER)
        emp_task_resp = client.post(
            "/api/v1/tasks",
            json={
                "branch_id": str(own_branch_id),
                "maintenance_type_id": str(mt.id),
                "title": "Задача для сотрудника",
                "assigned_user_id": str(employee.id),
                "contractor_id": None,
                "due_at": "2026-11-28T09:00:00Z",
                "status": "planned",
                "recurrence_days": None,
                "custom_values": [],
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert emp_task_resp.status_code == 201
        emp_task_id = emp_task_resp.json()["id"]

        other_own_task_resp = client.post(
            "/api/v1/tasks",
            json={
                "branch_id": str(own_branch_id),
                "maintenance_type_id": str(mt.id),
                "title": "Задача для инженера в том же отделении",
                "assigned_user_id": str(maint_in_scope.id),
                "contractor_id": None,
                "due_at": "2026-11-28T10:00:00Z",
                "status": "planned",
                "recurrence_days": None,
                "custom_values": [],
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert other_own_task_resp.status_code == 201
        other_own_task_id = other_own_task_resp.json()["id"]

        foreign_task_resp = client.post(
            "/api/v1/tasks",
            json={
                "branch_id": str(foreign_branch.id),
                "maintenance_type_id": str(mt.id),
                "title": "Задача в чужом регионе",
                "assigned_user_id": str(
                    next(u.id for u in snap.users if u.role_code == RoleCode.MANAGER)
                ),
                "contractor_id": None,
                "due_at": "2026-11-28T11:00:00Z",
                "status": "planned",
                "recurrence_days": None,
                "custom_values": [],
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert foreign_task_resp.status_code == 201
        foreign_task_id = foreign_task_resp.json()["id"]

        login_as_user(client, maint_in_scope.id)
        maint_notifs = client.get("/api/v1/notifications?limit=100").json()["items"]
        maint_notif_id = next(
            i["id"] for i in maint_notifs if i["task_id"] == other_own_task_id
        )

        login_as_user(client, employee.id)
        assert (
            client.post(
                "/api/v1/tasks",
                json={
                    "branch_id": str(own_branch_id),
                    "maintenance_type_id": str(mt.id),
                    "title": "Запрещено сотруднику",
                    "assigned_user_id": str(employee.id),
                    "contractor_id": None,
                    "due_at": "2026-12-01T09:00:00Z",
                    "status": "planned",
                    "recurrence_days": None,
                    "custom_values": [],
                },
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            ).status_code
            == 403
        )
        assert (
            client.patch(
                f"/api/v1/tasks/{emp_task_id}",
                json={"title": "Запрещено"},
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
            ).status_code
            == 403
        )

        emp_tasks = client.get(f"/api/v1/tasks?branch_id={own_branch_id}&limit=100").json()
        emp_task_ids = {item["id"] for item in emp_tasks["items"]}
        assert emp_task_id in emp_task_ids
        assert other_own_task_id in emp_task_ids
        assert all(item["branch_id"] == str(own_branch_id) for item in emp_tasks["items"])
        assert all(item["id"] != foreign_task_id for item in emp_tasks["items"])

        assigned_filter = client.get(
            f"/api/v1/tasks?assigned_user_id={maint_in_scope.id}&limit=100"
        ).json()
        assert any(item["id"] == other_own_task_id for item in assigned_filter["items"])
        assert client.get(f"/api/v1/tasks/{other_own_task_id}").status_code == 200
        other_empty_logs = client.get(f"/api/v1/tasks/{other_own_task_id}/logs")
        assert other_empty_logs.status_code == 200
        assert other_empty_logs.json()["total"] == 0
        assert (
            client.post(
                f"/api/v1/tasks/{other_own_task_id}/complete",
                json={
                    "performed_at": "2026-11-26T12:00:00Z",
                    "note": "Попытка подмены",
                    "outcome": "Отказ",
                },
                headers={
                    "Origin": ALLOWED_ORIGIN,
                    "If-Match": '"1"',
                    "Idempotency-Key": str(uuid4()),
                },
            ).status_code
            == 403
        )

        assert client.get(f"/api/v1/tasks/{foreign_task_id}").status_code == 404
        assert client.get(f"/api/v1/tasks/{foreign_task_id}/logs").status_code == 404
        assert (
            client.post(
                f"/api/v1/tasks/{foreign_task_id}/complete",
                json={
                    "performed_at": "2026-11-26T12:00:00Z",
                    "note": "Чужое отделение",
                    "outcome": "Отказ",
                },
                headers={
                    "Origin": ALLOWED_ORIGIN,
                    "If-Match": '"1"',
                    "Idempotency-Key": str(uuid4()),
                },
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/v1/notifications/{maint_notif_id}/read",
                json={},
                headers={
                    "Origin": ALLOWED_ORIGIN,
                    "If-Match": '"1"',
                    "Idempotency-Key": str(uuid4()),
                },
            ).status_code
            == 404
        )

        emp_notifs = client.get("/api/v1/notifications?limit=100").json()["items"]
        assert any(item["task_id"] == emp_task_id for item in emp_notifs)
        assert all(item["task_id"] != other_own_task_id for item in emp_notifs)
        assert all(item["task_id"] != foreign_task_id for item in emp_notifs)

        login_as_user(client, maint_in_scope.id)
        assert (
            client.post(
                f"/api/v1/tasks/{other_own_task_id}/complete",
                json={
                    "performed_at": "2026-11-26T12:15:00Z",
                    "note": "Выполнено инженером",
                    "outcome": "Готово",
                },
                headers={
                    "Origin": ALLOWED_ORIGIN,
                    "If-Match": '"1"',
                    "Idempotency-Key": str(uuid4()),
                },
            ).status_code
            == 200
        )
        login_as_user(client, employee.id)
        other_filled_logs = client.get(f"/api/v1/tasks/{other_own_task_id}/logs")
        assert other_filled_logs.status_code == 200
        assert other_filled_logs.json()["total"] == 1

        login_as_role(client, uow, RoleCode.ADMIN)
        assert (
            client.delete(
                f"/api/v1/catalogs/maintenance-types/{mt.id}",
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{mt.version}"'},
            ).status_code
            == 204
        )
        assert (
            client.post(
                "/api/v1/tasks",
                json={
                    "branch_id": str(own_branch_id),
                    "maintenance_type_id": str(mt.id),
                    "title": "Архивный тип работ",
                    "assigned_user_id": str(employee.id),
                    "contractor_id": None,
                    "due_at": "2026-12-05T09:00:00Z",
                    "status": "planned",
                    "recurrence_days": None,
                    "custom_values": [],
                },
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            ).status_code
            == 409
        )

        login_as_user(client, employee.id)
        emp_complete = client.post(
            f"/api/v1/tasks/{emp_task_id}/complete",
            json={
                "performed_at": "2026-11-26T12:00:00Z",
                "note": "Выполнено сотрудником",
                "outcome": "Готово",
            },
            headers={
                "Origin": ALLOWED_ORIGIN,
                "If-Match": '"1"',
                "Idempotency-Key": str(uuid4()),
            },
        )
        assert emp_complete.status_code == 200
        assert client.get(f"/api/v1/tasks/{emp_task_id}/logs").json()["total"] == 1

        login_as_user(client, reg_mgr.id)
        assert client.get(f"/api/v1/tasks/{foreign_task_id}").status_code == 404
        assert (
            client.patch(
                f"/api/v1/tasks/{foreign_task_id}",
                json={"title": "Чужой"},
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
            ).status_code
            == 404
        )
        assert (
            client.get(f"/api/v1/tasks/{foreign_task_id}/logs").status_code == 404
        )
