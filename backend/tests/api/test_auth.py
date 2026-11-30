import json
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import jsonschema
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.auth import router as auth_router
from app.api.errors import register_domain_exception_handlers
from app.config import Settings
from app.domain.access import invalidate_user_sessions_and_previews
from app.domain.access_scope import AccessScope
from app.domain.clock import ensure_utc
from app.domain.common import (
    ImportPreviewRecord,
    ImportPreviewState,
    LegacyRoleCode,
    NetworkRecord,
    RoleCode,
    SessionRecord,
)
from app.main import create_app
from app.seed.config import DEFAULT_AS_OF_ISO
from app.seed.generator import build_seed_snapshot
from app.services.auth import LOGIN_RATE_LIMIT, hash_session_token
from app.storage.codec import encode_snapshot_bytes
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


def build_seeded_test_app(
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
    app.include_router(auth_router)
    return app, active_clock, uow


def find_user_by_role(uow: JsonUnitOfWork, role_code: RoleCode) -> UUID:
    snapshot = uow.read_snapshot()
    return next(item.id for item in snapshot.users if item.role_code == role_code)


def test_demo_users_and_login_session_lifecycle(test_settings: Settings) -> None:
    app, _, uow = build_seeded_test_app(test_settings)
    snapshot = uow.read_snapshot()
    first_user = snapshot.users[0]
    inactive_user = replace(
        first_user,
        id=uuid4(),
        display_name="Отключённый сотрудник",
        active=False,
    )
    admin_scope = AccessScope(
        user_id=first_user.id,
        role_code=None,
        scope_revision=1,
        is_global=True,
        allowed_region_ids=frozenset(),
        allowed_branch_ids=frozenset(),
        primary_branch_id=None,
    )
    with uow.transaction() as tx:
        tx.users.add(inactive_user, admin_scope)
        tx.commit()

    with TestClient(app) as client:
        demo_users_resp = client.get("/api/v1/auth/demo-users")
        assert demo_users_resp.status_code == 200
        demo_users_body = demo_users_resp.json()
        assert_matches_openapi("DemoUsers", demo_users_body)
        returned_ids = {item["id"] for item in demo_users_body["items"]}
        assert {item["role_code"] for item in demo_users_body["items"]} == {
            "employee",
            "network_owner",
            "engineer",
        }
        assert len(returned_ids) == len(snapshot.users)
        assert str(inactive_user.id) not in returned_ids

        login_resp = client.post(
            "/api/v1/auth/demo-session",
            json={"user_id": str(first_user.id)},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert login_resp.status_code == 200
        login_body = login_resp.json()
        assert_matches_openapi("Session", login_body)
        assert login_body["user"]["id"] == str(first_user.id)
        assert login_body["expires_at"].endswith("Z")

        set_cookie_header = login_resp.headers.get("set-cookie", "")
        assert test_settings.session_cookie_name in set_cookie_header
        assert "HttpOnly" in set_cookie_header
        assert "SameSite=strict" in set_cookie_header or "SameSite=Strict" in set_cookie_header
        assert "Path=/" in set_cookie_header
        raw_token = client.cookies.get(test_settings.session_cookie_name)
        assert raw_token is not None and len(raw_token) >= 32

        me_resp = client.get("/api/v1/auth/me")
        assert me_resp.status_code == 200
        me_body = me_resp.json()
        assert_matches_openapi("User", me_body)
        assert me_body["id"] == str(first_user.id)
        assert me_resp.headers["etag"] == f'"{first_user.version}"'

        persisted = uow.read_snapshot()
        assert len(persisted.sessions) == 1
        stored_session = persisted.sessions[0]
        assert stored_session.token_hash == hash_session_token(raw_token)
        assert stored_session.token_hash != raw_token

        assert len(persisted.audit_logs) == 1
        audit_entry = persisted.audit_logs[0]
        assert audit_entry.actor_id == first_user.id
        assert audit_entry.action == "auth.demo_session.create"
        serialized_audit = json.dumps(
            {
                "before": dict(audit_entry.before) if audit_entry.before else None,
                "after": dict(audit_entry.after) if audit_entry.after else None,
            }
        )
        assert raw_token not in serialized_audit
        assert stored_session.token_hash not in serialized_audit

    restarted_app, _, _ = build_seeded_test_app(test_settings, seed_initial=False)
    with TestClient(restarted_app) as restarted_client:
        restarted_client.cookies.set(test_settings.session_cookie_name, raw_token)
        restarted_me = restarted_client.get("/api/v1/auth/me")
        assert restarted_me.status_code == 200
        assert restarted_me.json()["id"] == str(first_user.id)

        logout_resp = restarted_client.delete(
            "/api/v1/auth/session",
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert logout_resp.status_code == 204
        delete_cookie_header = logout_resp.headers.get("set-cookie", "")
        assert test_settings.session_cookie_name in delete_cookie_header
        assert "Max-Age=0" in delete_cookie_header

        restarted_client.cookies.set(test_settings.session_cookie_name, raw_token)
        after_logout_me = restarted_client.get("/api/v1/auth/me")
        assert after_logout_me.status_code == 401
        assert_matches_openapi("Error", after_logout_me.json())


def test_demo_engineer_is_scoped_and_stays_archived_after_restart(
    test_settings: Settings,
) -> None:
    _, clock, uow = build_seeded_test_app(test_settings.model_copy(update={"demo_mode": False}))
    assert all(user.role_code != RoleCode.ENGINEER for user in uow.read_snapshot().users)

    app = create_app(test_settings)
    app.state.clock = clock
    engineer_id = find_user_by_role(uow, RoleCode.ENGINEER)
    owner_id = find_user_by_role(uow, RoleCode.NETWORK_OWNER)
    employee = next(
        user for user in uow.read_snapshot().users if user.role_code == RoleCode.EMPLOYEE
    )
    origin = {"Origin": ALLOWED_ORIGIN}
    with TestClient(app) as engineer_client, TestClient(app) as owner_client:
        for client, user_id in ((engineer_client, engineer_id), (owner_client, owner_id)):
            assert client.post(
                "/api/v1/auth/demo-session", json={"user_id": str(user_id)}, headers=origin
            ).status_code == 200
        response = engineer_client.get("/api/v1/branches")
        assert response.status_code == 200
        assert [row["id"] for row in response.json()["items"]] == [str(employee.primary_branch_id)]
        archived = owner_client.delete(
            f"/api/v1/users/{engineer_id}", headers={**origin, "If-Match": '"1"'}
        )
        assert archived.status_code == 204

    archived_snapshot = uow.read_snapshot()
    with TestClient(create_app(test_settings)) as client:
        demo_users = client.get("/api/v1/auth/demo-users").json()["items"]
        assert all(user["role_code"] != "engineer" for user in demo_users)
    assert uow.read_snapshot().revision == archived_snapshot.revision


def test_session_rejection_for_missing_invalid_expired_and_inactive_user(
    test_settings: Settings,
) -> None:
    app, clock, uow = build_seeded_test_app(test_settings)
    employee_id = find_user_by_role(uow, RoleCode.EMPLOYEE)

    with TestClient(app) as client:
        missing_resp = client.get("/api/v1/auth/me")
        assert missing_resp.status_code == 401
        assert_matches_openapi("Error", missing_resp.json())

        client.cookies.set(test_settings.session_cookie_name, "forged-token-value")
        invalid_resp = client.get("/api/v1/auth/me")
        assert invalid_resp.status_code == 401
        assert_matches_openapi("Error", invalid_resp.json())
        client.cookies.clear()

        login_resp = client.post(
            "/api/v1/auth/demo-session",
            json={"user_id": str(employee_id)},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert login_resp.status_code == 200

        clock.advance(hours=test_settings.session_ttl_hours, seconds=1)
        expired_resp = client.get("/api/v1/auth/me")
        assert expired_resp.status_code == 401
        assert_matches_openapi("Error", expired_resp.json())

        second_login = client.post(
            "/api/v1/auth/demo-session",
            json={"user_id": str(employee_id)},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert second_login.status_code == 200
        assert client.get("/api/v1/auth/me").status_code == 200

        snapshot = uow.read_snapshot()
        target_user = next(item for item in snapshot.users if item.id == employee_id)
        admin_scope = AccessScope(
            user_id=employee_id,
            role_code=None,
            scope_revision=target_user.version,
            is_global=True,
            allowed_region_ids=frozenset(),
            allowed_branch_ids=frozenset(),
            primary_branch_id=None,
        )
        with uow.transaction() as tx:
            tx.users.update(
                replace(target_user, active=False, updated_at=clock.now()),
                admin_scope,
                expected_version=target_user.version,
            )
            tx.commit()

        inactive_me = client.get("/api/v1/auth/me")
        assert inactive_me.status_code == 401
        assert_matches_openapi("Error", inactive_me.json())


def test_demo_mode_disabled_non_loopback_origin_guard_and_unknown_user(
    test_settings: Settings,
) -> None:
    app, _, uow = build_seeded_test_app(test_settings)
    employee_id = find_user_by_role(uow, RoleCode.EMPLOYEE)

    with TestClient(app) as client:
        no_origin_resp = client.post(
            "/api/v1/auth/demo-session",
            json={"user_id": str(employee_id)},
        )
        assert no_origin_resp.status_code == 403
        no_origin_body = no_origin_resp.json()
        assert_matches_openapi("Error", no_origin_body)
        assert no_origin_body["error"]["code"] == "ORIGIN_FORBIDDEN"

        unknown_resp = client.post(
            "/api/v1/auth/demo-session",
            json={"user_id": str(uuid4())},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert unknown_resp.status_code == 404
        assert_matches_openapi("Error", unknown_resp.json())

        spoofed_body_resp = client.post(
            "/api/v1/auth/demo-session",
            json={"user_id": str(employee_id), "actor_id": str(uuid4())},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert spoofed_body_resp.status_code == 422

    with TestClient(app, client=("192.0.2.15", 55100)) as remote_client:
        remote_list = remote_client.get("/api/v1/auth/demo-users")
        assert remote_list.status_code == 403
        assert remote_list.json()["error"]["code"] == "LOOPBACK_ONLY"
        assert_matches_openapi("Error", remote_list.json())

        remote_login = remote_client.post(
            "/api/v1/auth/demo-session",
            json={"user_id": str(employee_id)},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert remote_login.status_code == 403
        assert remote_login.json()["error"]["code"] == "LOOPBACK_ONLY"
        assert_matches_openapi("Error", remote_login.json())

    disabled_settings = test_settings.model_copy(update={"demo_mode": False})
    disabled_app, _, _ = build_seeded_test_app(disabled_settings, seed_initial=False)
    with TestClient(disabled_app) as disabled_client:
        disabled_list = disabled_client.get("/api/v1/auth/demo-users")
        assert disabled_list.status_code == 403
        assert disabled_list.json()["error"]["code"] == "DEMO_DISABLED"
        assert_matches_openapi("Error", disabled_list.json())

        disabled_login = disabled_client.post(
            "/api/v1/auth/demo-session",
            json={"user_id": str(employee_id)},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert disabled_login.status_code == 403
        assert disabled_login.json()["error"]["code"] == "DEMO_DISABLED"
        assert_matches_openapi("Error", disabled_login.json())


def test_login_rate_limit_enforces_30_per_minute_per_ip(test_settings: Settings) -> None:
    app, clock, uow = build_seeded_test_app(test_settings)
    employee_id = find_user_by_role(uow, RoleCode.EMPLOYEE)

    with TestClient(app) as client:
        for _ in range(LOGIN_RATE_LIMIT):
            resp = client.post(
                "/api/v1/auth/demo-session",
                json={"user_id": str(employee_id)},
                headers={"Origin": ALLOWED_ORIGIN},
            )
            assert resp.status_code == 200

        limited_resp = client.post(
            "/api/v1/auth/demo-session",
            json={"user_id": str(employee_id)},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert limited_resp.status_code == 429
        assert int(limited_resp.headers["retry-after"]) >= 1
        limited_body = limited_resp.json()
        assert_matches_openapi("Error", limited_body)
        assert limited_body["error"]["code"] == "RATE_LIMITED"

        clock.advance(seconds=61)
        recovered_resp = client.post(
            "/api/v1/auth/demo-session",
            json={"user_id": str(employee_id)},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert recovered_resp.status_code == 200


def test_scope_change_invalidates_user_sessions_and_validated_previews(
    test_settings: Settings,
) -> None:
    app, clock, uow = build_seeded_test_app(test_settings)
    target_user_id = find_user_by_role(uow, RoleCode.EMPLOYEE)
    other_user_id = find_user_by_role(uow, RoleCode.NETWORK_OWNER)

    with TestClient(app) as target_client, TestClient(app) as other_client:
        target_login = target_client.post(
            "/api/v1/auth/demo-session",
            json={"user_id": str(target_user_id)},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert target_login.status_code == 200
        other_login = other_client.post(
            "/api/v1/auth/demo-session",
            json={"user_id": str(other_user_id)},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert other_login.status_code == 200

        snap = uow.read_snapshot()
        target_user = next(item for item in snap.users if item.id == target_user_id)
        validated_preview_id = uuid4()
        committed_preview_id = uuid4()
        now = clock.now()
        target_scope = AccessScope(
            user_id=target_user.id,
            role_code=target_user.role_code,
            scope_revision=target_user.version,
            is_global=False,
            allowed_region_ids=frozenset(target_user.region_ids),
            allowed_branch_ids=frozenset(target_user.branch_ids),
            primary_branch_id=target_user.branch_ids[0] if target_user.branch_ids else None,
        )
        with uow.transaction() as tx:
            tx.import_previews.add(
                ImportPreviewRecord(
                    id=validated_preview_id,
                    version=1,
                    created_at=now,
                    updated_at=now,
                    archived_at=None,
                    owner_id=target_user.id,
                    scope_revision=target_user.version,
                    file_hash="hash-validated",
                    normalized_rows=({"row": 1},),
                    errors=(),
                    expires_at=now + timedelta(minutes=30),
                    state=ImportPreviewState.VALIDATED,
                    result=None,
                ),
                target_scope,
            )
            tx.import_previews.add(
                ImportPreviewRecord(
                    id=committed_preview_id,
                    version=1,
                    created_at=now,
                    updated_at=now,
                    archived_at=None,
                    owner_id=target_user.id,
                    scope_revision=target_user.version,
                    file_hash="hash-committed",
                    normalized_rows=({"row": 1},),
                    errors=(),
                    expires_at=now + timedelta(minutes=30),
                    state=ImportPreviewState.COMMITTED,
                    result={"created": 1},
                ),
                target_scope,
            )
            tx.commit()

        clock.advance(minutes=1)
        invalidation_time = clock.now()
        admin_scope = AccessScope(
            user_id=other_user_id,
            role_code=None,
            scope_revision=1,
            is_global=True,
            allowed_region_ids=frozenset(),
            allowed_branch_ids=frozenset(),
            primary_branch_id=None,
        )
        with uow.transaction() as tx:
            updated_user = replace(
                target_user,
                version=target_user.version,
                updated_at=invalidation_time,
            )
            tx.users.update(updated_user, admin_scope, expected_version=target_user.version)
            invalidate_user_sessions_and_previews(tx, target_user.id, invalidation_time)
            tx.commit()

        assert target_client.get("/api/v1/auth/me").status_code == 401
        assert other_client.get("/api/v1/auth/me").status_code == 200

        re_login = target_client.post(
            "/api/v1/auth/demo-session",
            json={"user_id": str(target_user.id)},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert re_login.status_code == 200
        me_after = target_client.get("/api/v1/auth/me")
        assert me_after.status_code == 200
        assert me_after.json()["version"] == target_user.version + 1
        assert me_after.headers["etag"] == f'"{target_user.version + 1}"'

        final_snap = uow.read_snapshot()
        validated_after = next(
            item for item in final_snap.import_previews if item.id == validated_preview_id
        )
        committed_after = next(
            item for item in final_snap.import_previews if item.id == committed_preview_id
        )
        assert validated_after.expires_at == invalidation_time
        assert committed_after.expires_at > invalidation_time


def test_owner_access_and_employee_assignment_are_limited_to_network(
    test_settings: Settings,
) -> None:
    app, clock, uow = build_seeded_test_app(test_settings, seed_initial=False)
    snapshot, _ = build_seed_snapshot(as_of=clock.now())
    employee, owner = snapshot.users
    own_branch = next(item for item in snapshot.branches if item.id == employee.primary_branch_id)
    foreign_branch = next(
        item
        for item in snapshot.branches
        if item.id != own_branch.id and item.settlement_id == own_branch.settlement_id
    )
    other_network = NetworkRecord(uuid4(), "Вторая тестовая сеть")
    other_owner = replace(owner, id=uuid4(), network_id=other_network.id)
    uow.write_initial_snapshot(
        replace(
            snapshot,
            users=(*snapshot.users, other_owner),
            networks=(*snapshot.networks, other_network),
            branches=tuple(
                replace(item, network_id=other_network.id, responsible_user_ids=(other_owner.id,))
                if item.id == foreign_branch.id
                else item
                for item in snapshot.branches
            ),
        )
    )
    origin = {"Origin": ALLOWED_ORIGIN}
    branch_payload = {
        "postal_code": "999999",
        "settlement_id": str(own_branch.settlement_id),
        "branch_type_id": str(own_branch.branch_type_id),
        "address": "Синтетический адрес",
        "area_m2": "45",
        "heated_area_m2": "30",
        "placement_type": "embedded",
        "floors": 1,
        "weekly_open_hours": "40",
        "timezone": own_branch.timezone,
        "schedule": [{"weekday": day, "open": "09:00", "close": "17:00"} for day in range(1, 6)],
        "responsible_user_ids": [str(owner.id)],
        "heating_kind": "central",
        "custom_values": [
            {"definition_id": str(item.id), "value": True}
            for item in snapshot.custom_field_definitions
            if item.required and item.entity_type.value == "branch"
        ],
    }
    headers = {**origin, "Idempotency-Key": str(uuid4())}
    with TestClient(app) as owner_client, TestClient(app) as employee_client:
        for client, user in ((owner_client, owner), (employee_client, employee)):
            response = client.post(
                "/api/v1/auth/demo-session", headers=origin, json={"user_id": str(user.id)}
            )
            assert response.status_code == 200
        owner_me = owner_client.get("/api/v1/auth/me").json()
        assert owner_me["network_id"] == str(owner.network_id)
        assert employee_client.get("/api/v1/auth/me").json()["primary_branch_id"] == str(
            own_branch.id
        )
        assert owner_client.get(f"/api/v1/branches/{foreign_branch.id}").status_code == 404
        assert (
            owner_client.patch(
                f"/api/v1/branches/{foreign_branch.id}",
                headers={**origin, "If-Match": '"1"'},
                json={"address": "Другой адрес"},
            ).status_code
            == 404
        )
        assert owner_client.get("/api/v1/branches").json()["total"] == len(snapshot.branches) - 1
        assert employee_client.get("/api/v1/branches").json()["total"] == 1
        assert (
            employee_client.post(
                "/api/v1/branches", headers=headers, json=branch_payload
            ).status_code
            == 403
        )
        created = owner_client.post("/api/v1/branches", headers=headers, json=branch_payload)
        assert created.status_code == 201, created.text
        created_id = created.json()["id"]
        assert owner_client.get(f"/api/v1/branches/{created_id}").status_code == 200
        assert (
            owner_client.post("/api/v1/branches", headers=headers, json=branch_payload).json()["id"]
            == created_id
        )
        assert employee_client.get(f"/api/v1/branches/{created_id}").status_code == 404
        assert owner_client.get(f"/api/v1/users/{other_owner.id}").status_code == 404

        user_payload = {
            "display_name": "Тестовый сотрудник",
            "role_code": "employee",
            "branch_ids": [str(foreign_branch.id)],
            "region_ids": [],
            "active": True,
        }
        assert (
            owner_client.post(
                "/api/v1/users",
                headers={**origin, "Idempotency-Key": str(uuid4())},
                json=user_payload,
            ).status_code
            == 404
        )
        user_payload["branch_ids"] = [created_id]
        assigned = owner_client.post(
            "/api/v1/users",
            headers={**origin, "Idempotency-Key": str(uuid4())},
            json=user_payload,
        )
        assert assigned.status_code == 201, assigned.text
        assert assigned.json()["primary_branch_id"] == created_id
        assert (
            owner_client.post(
                "/api/v1/users",
                headers={**origin, "Idempotency-Key": str(uuid4())},
                json={**user_payload, "role_code": "network_owner"},
            ).status_code
            == 403
        )


def test_reads_legacy_snapshot_without_granting_old_profiles_access(
    test_settings: Settings,
) -> None:
    app, clock, _ = build_seeded_test_app(test_settings, seed_initial=False)
    snapshot, _ = build_seed_snapshot(as_of=clock.now())
    employee, owner = snapshot.users
    historical_user = replace(owner, role_code=LegacyRoleCode.ADMIN, network_id=None)
    historical_role = replace(snapshot.roles[1], code=LegacyRoleCode.ADMIN)
    token = "previous-role-session"
    session = SessionRecord(
        id=uuid4(),
        version=1,
        created_at=clock.now(),
        updated_at=clock.now(),
        archived_at=None,
        token_hash=hash_session_token(token),
        user_id=historical_user.id,
        expires_at=clock.now() + timedelta(hours=2),
        revoked_at=None,
    )
    payload = json.loads(
        encode_snapshot_bytes(
            replace(
                snapshot,
                roles=(snapshot.roles[0], historical_role),
                users=(employee, historical_user),
                sessions=(session,),
            )
        )
    )
    collections = payload["collections"]
    del collections["networks"]
    for record in (*collections["users"], *collections["branches"]):
        del record["network_id"]
    assert test_settings.state_file is not None
    test_settings.state_file.write_text(json.dumps(payload), encoding="utf-8")
    with TestClient(app) as client:
        client.cookies.set(test_settings.session_cookie_name, token)
        response = client.get("/api/v1/auth/demo-users")
        assert response.status_code == 200
        assert [item["role_code"] for item in response.json()["items"]] == ["employee"]
        assert client.get("/api/v1/auth/me").status_code == 401
        assert (
            client.post(
                "/api/v1/auth/demo-session",
                headers={"Origin": ALLOWED_ORIGIN},
                json={"user_id": str(historical_user.id)},
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/api/v1/auth/demo-session",
                headers={"Origin": ALLOWED_ORIGIN},
                json={"user_id": str(employee.id)},
            ).status_code
            == 200
        )
    stored = JsonUnitOfWork(test_settings.state_file).read_snapshot()
    assert stored.users[1].id == historical_user.id
    assert stored.users[1].role_code == LegacyRoleCode.ADMIN
