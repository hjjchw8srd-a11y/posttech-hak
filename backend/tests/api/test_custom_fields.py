from uuid import uuid4

from fastapi.testclient import TestClient
from tests.api.test_registry import (
    ALLOWED_ORIGIN,
    assert_matches_openapi,
    build_registry_test_app,
    login_as_role,
)

from app.config import Settings
from app.domain.common import RoleCode


def test_custom_field_definitions_and_all_four_types_persist_across_restart(
    test_settings: Settings,
) -> None:
    app, _, uow, _ = build_registry_test_app(test_settings)
    snap = uow.read_snapshot()
    branch = snap.branches[0]

    with TestClient(app) as mgr_client, TestClient(app) as admin_client:
        login_as_role(mgr_client, uow, RoleCode.MANAGER)
        login_as_role(admin_client, uow, RoleCode.ADMIN)

        assert (
            mgr_client.post(
                "/api/v1/custom-fields",
                json={
                    "entity_type": "branch",
                    "key": "forbidden_key",
                    "label": "Запрещено",
                    "value_type": "text",
                    "required": False,
                    "active": True,
                },
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            ).status_code
            == 403
        )

        defs_to_create = [
            ("custom_text", "Заметка", "text"),
            ("custom_number", "Потребление базы", "number"),
            ("custom_date", "Дата проверки", "date"),
            ("custom_bool", "Есть солнечные панели", "boolean"),
        ]
        created_ids: dict[str, str] = {}
        for key, label, value_type in defs_to_create:
            resp = admin_client.post(
                "/api/v1/custom-fields",
                json={
                    "entity_type": "branch",
                    "key": key,
                    "label": label,
                    "value_type": value_type,
                    "required": False,
                    "active": True,
                },
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            )
            assert resp.status_code == 201
            assert_matches_openapi("CustomField", resp.json())
            assert resp.headers["etag"] == '"1"'
            created_ids[value_type] = resp.json()["id"]

        dup_resp = admin_client.post(
            "/api/v1/custom-fields",
            json={
                "entity_type": "branch",
                "key": "custom_text",
                "label": "Дубль",
                "value_type": "text",
                "required": False,
                "active": True,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert dup_resp.status_code == 409

        listed = mgr_client.get("/api/v1/custom-fields?entity_type=branch&sort=label")
        assert listed.status_code == 200
        assert_matches_openapi("CustomFieldList", listed.json())
        returned_keys = {item["key"] for item in listed.json()["items"]}
        assert {"custom_text", "custom_number", "custom_date", "custom_bool"} <= returned_keys

        for field_type, bad_value in (
            ("number", "not-a-number"),
            ("date", "20261015"),
            ("date", "2026-02-30"),
            ("boolean", "true"),
            ("text", True),
            ("text", "   "),
        ):
            bad_put = mgr_client.put(
                f"/api/v1/branches/{branch.id}/custom-values",
                json={"values": [{"definition_id": created_ids[field_type], "value": bad_value}]},
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{branch.version}"'},
            )
            assert bad_put.status_code == 422

        valid_put = mgr_client.put(
            f"/api/v1/branches/{branch.id}/custom-values",
            json={
                "values": [
                    {"definition_id": created_ids["text"], "value": "  Утеплён фасад  "},
                    {"definition_id": created_ids["number"], "value": "123.45"},
                    {"definition_id": created_ids["date"], "value": "2026-10-15"},
                    {"definition_id": created_ids["boolean"], "value": False},
                ]
            },
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{branch.version}"'},
        )
        assert valid_put.status_code == 200
        assert valid_put.headers["etag"] == '"2"'
        assert_matches_openapi("Branch", valid_put.json())

        raw_token = mgr_client.cookies.get(test_settings.session_cookie_name)

    restarted_app, _, _, _ = build_registry_test_app(test_settings, seed_initial=False)
    with TestClient(restarted_app) as restarted_client:
        restarted_client.cookies.set(test_settings.session_cookie_name, raw_token or "")
        values_resp = restarted_client.get(f"/api/v1/branches/{branch.id}/custom-values")
        assert values_resp.status_code == 200
        assert_matches_openapi("CustomValues", values_resp.json())
        by_def = {item["definition_id"]: item["value"] for item in values_resp.json()["values"]}
        assert by_def[created_ids["text"]] == "Утеплён фасад"
        assert by_def[created_ids["number"]] == "123.45"
        assert by_def[created_ids["date"]] == "2026-10-15"
        assert by_def[created_ids["boolean"]] is False


def test_custom_values_partial_replace_null_delete_and_required_guards(
    test_settings: Settings,
) -> None:
    app, _, uow, scenario_ids = build_registry_test_app(test_settings)
    snap = uow.read_snapshot()
    incomplete_branch_id = scenario_ids["custom_required_field"]
    note_def = next(d for d in snap.custom_field_definitions if d.key == "building_owner_note")
    led_def = next(d for d in snap.custom_field_definitions if d.key == "led_share_pct")
    req_def = next(d for d in snap.custom_field_definitions if d.key == "has_smart_thermostat")

    with TestClient(app) as admin_client:
        login_as_role(admin_client, uow, RoleCode.ADMIN)

        assert admin_client.get(f"/api/v1/branches/{incomplete_branch_id}").status_code == 200

        blocked_patch = admin_client.patch(
            f"/api/v1/branches/{incomplete_branch_id}",
            json={"address": "Рыбинск, обновлённый"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert blocked_patch.status_code == 422
        assert blocked_patch.json()["error"]["code"] == "REQUIRED_CUSTOM_FIELD_MISSING"

        partial_put = admin_client.put(
            f"/api/v1/branches/{incomplete_branch_id}/custom-values",
            json={"values": [{"definition_id": str(note_def.id), "value": "Обновлено"}]},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert partial_put.status_code == 200
        assert partial_put.headers["etag"] == '"2"'

        erase_required = admin_client.put(
            f"/api/v1/branches/{snap.branches[0].id}/custom-values",
            json={"values": [{"definition_id": str(req_def.id), "value": None}]},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert erase_required.status_code == 422

        erase_optional = admin_client.put(
            f"/api/v1/branches/{incomplete_branch_id}/custom-values",
            json={"values": [{"definition_id": str(note_def.id), "value": None}]},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"2"'},
        )
        assert erase_optional.status_code == 200
        vals_after_delete = admin_client.get(
            f"/api/v1/branches/{incomplete_branch_id}/custom-values"
        ).json()["values"]
        assert all(item["definition_id"] != str(note_def.id) for item in vals_after_delete)
        assert any(item["definition_id"] == str(led_def.id) for item in vals_after_delete)
        assert len(vals_after_delete) == 2

        fixed_patch = admin_client.patch(
            f"/api/v1/branches/{incomplete_branch_id}",
            json={
                "address": "Рыбинск, завершено",
                "custom_values": [{"definition_id": str(req_def.id), "value": True}],
            },
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"3"'},
        )
        assert fixed_patch.status_code == 200
        assert fixed_patch.headers["etag"] == '"4"'

        eq_req = admin_client.post(
            "/api/v1/custom-fields",
            json={
                "entity_type": "equipment",
                "key": "eq_req_check",
                "label": "Обязательный параметр",
                "value_type": "text",
                "required": True,
                "active": True,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert eq_req.status_code == 201
        eq_req_id = eq_req.json()["id"]

        eq_missing = admin_client.post(
            "/api/v1/equipment",
            json={
                "branch_id": str(snap.branches[0].id),
                "name": "Щит",
                "equipment_type_id": str(snap.equipment_types[0].id),
                "serial_number": None,
                "installed_on": None,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert eq_missing.status_code == 422

        eq_ok = admin_client.post(
            "/api/v1/equipment",
            json={
                "branch_id": str(snap.branches[0].id),
                "name": "Щит",
                "equipment_type_id": str(snap.equipment_types[0].id),
                "serial_number": None,
                "installed_on": None,
                "custom_values": [{"definition_id": eq_req_id, "value": "Проверено"}],
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert eq_ok.status_code == 201


def test_custom_field_type_lock_foreign_entity_and_archival_history(
    test_settings: Settings,
) -> None:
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
    maint_eq = next(e for e in snap.equipment if e.branch_id == maint_branch_id)
    maint_task = next(
        t
        for t in snap.maintenance_tasks
        if any(
            s.id == next(b for b in snap.branches if b.id == t.branch_id).settlement_id
            and s.region_id in set(maint.region_ids)
            for s in snap.settlements
        )
    )
    foreign_eq = next(
        e
        for e in snap.equipment
        if not any(
            s.id == next(b for b in snap.branches if b.id == e.branch_id).settlement_id
            and s.region_id in set(maint.region_ids)
            for s in snap.settlements
        )
    )
    branch_def = next(d for d in snap.custom_field_definitions if d.key == "building_owner_note")
    eq_def = next(d for d in snap.custom_field_definitions if d.entity_type.value == "equipment")
    task_def = next(d for d in snap.custom_field_definitions if d.entity_type.value == "task")

    with (
        TestClient(app) as emp_client,
        TestClient(app) as maint_client,
        TestClient(app) as admin_client,
    ):
        login_as_role(emp_client, uow, RoleCode.EMPLOYEE)
        login_as_role(maint_client, uow, RoleCode.MAINTENANCE)
        login_as_role(admin_client, uow, RoleCode.ADMIN)

        assert (
            emp_client.put(
                f"/api/v1/branches/{own_branch_id}/custom-values",
                json={"values": [{"definition_id": str(branch_def.id), "value": "Запрещено"}]},
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
            ).status_code
            == 403
        )
        assert (
            maint_client.put(
                f"/api/v1/branches/{maint_branch_id}/custom-values",
                json={"values": [{"definition_id": str(branch_def.id), "value": "Запрещено"}]},
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
            ).status_code
            == 403
        )
        assert (
            maint_client.put(
                f"/api/v1/equipment/{foreign_eq.id}/custom-values",
                json={"values": [{"definition_id": str(eq_def.id), "value": "5"}]},
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
            ).status_code
            == 404
        )
        assert (
            maint_client.put(
                f"/api/v1/equipment/{maint_eq.id}/custom-values",
                json={"values": [{"definition_id": str(branch_def.id), "value": "Чужой тип"}]},
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{maint_eq.version}"'},
            ).status_code
            == 422
        )

        assert (
            maint_client.put(
                f"/api/v1/equipment/{maint_eq.id}/custom-values",
                json={"values": [{"definition_id": str(eq_def.id), "value": "15.2"}]},
                headers={"Origin": ALLOWED_ORIGIN},
            ).status_code
            == 428
        )
        assert (
            maint_client.put(
                f"/api/v1/equipment/{maint_eq.id}/custom-values",
                json={"values": [{"definition_id": str(eq_def.id), "value": "15.2"}]},
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"99"'},
            ).status_code
            == 412
        )

        eq_put = maint_client.put(
            f"/api/v1/equipment/{maint_eq.id}/custom-values",
            json={"values": [{"definition_id": str(eq_def.id), "value": "15.2"}]},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{maint_eq.version}"'},
        )
        assert eq_put.status_code == 200
        assert eq_put.headers["etag"] == '"2"'

        task_put = maint_client.put(
            f"/api/v1/tasks/{maint_task.id}/custom-values",
            json={"values": [{"definition_id": str(task_def.id), "value": False}]},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{maint_task.version}"'},
        )
        assert task_put.status_code == 200
        assert_matches_openapi("Task", task_put.json())
        assert maint_client.get(f"/api/v1/tasks/{maint_task.id}/custom-values").status_code == 200

        locked_type = admin_client.patch(
            f"/api/v1/custom-fields/{eq_def.id}",
            json={"value_type": "text"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{eq_def.version}"'},
        )
        assert locked_type.status_code == 409

        assert (
            admin_client.delete(
                f"/api/v1/custom-fields/{eq_def.id}",
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{eq_def.version}"'},
            ).status_code
            == 204
        )
        after_archive = uow.read_snapshot()
        assert any(v.definition_id == eq_def.id for v in after_archive.custom_field_values)
        assert (
            maint_client.put(
                f"/api/v1/equipment/{maint_eq.id}/custom-values",
                json={"values": [{"definition_id": str(eq_def.id), "value": "99"}]},
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"2"'},
            ).status_code
            == 409
        )
