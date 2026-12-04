import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import UUID, uuid4

import jsonschema
from fastapi import FastAPI
from fastapi.testclient import TestClient
from tests.credential_helpers import login_for, new_credentials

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
from app.seed.credentials import configure_owner
from app.seed.generator import build_seed_snapshot
from app.services.auth import LOGIN_RATE_LIMIT, hash_session_token
from app.storage.codec import encode_snapshot_bytes
from app.storage.json_uow import JsonUnitOfWork, decode_and_validate_snapshot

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
    return app, active_clock, uow


def find_user_by_role(uow: JsonUnitOfWork, role_code: RoleCode) -> UUID:
    snapshot = uow.read_snapshot()
    return next(item.id for item in snapshot.users if item.role_code == role_code)


def test_json_requests_share_snapshot_and_observe_external_logout(test_settings: Settings) -> None:
    app, _, _ = build_seeded_test_app(test_settings)
    origin = {"Origin": ALLOWED_ORIGIN}
    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/demo-session", json={"role_code": "engineer"}, headers=origin
        )
        assert login.status_code == 200
        assert client.get("/api/v1/auth/me").status_code == 200
        with patch(
            "app.storage.json_uow.decode_and_validate_snapshot", wraps=decode_and_validate_snapshot
        ) as decode:
            assert client.get("/api/v1/auth/me").status_code == 200
            assert decode.call_count == 0

        other_app = create_app(test_settings)
        other_app.state.clock = app.state.clock
        with TestClient(other_app) as second:
            second.cookies.update(client.cookies)
            assert second.delete("/api/v1/auth/session", headers=origin).status_code == 204
        assert client.get("/api/v1/auth/me").status_code == 401


def test_demo_role_login_creates_a_session_without_entering_credentials(
    test_settings: Settings,
) -> None:
    app, _, uow = build_seeded_test_app(test_settings)
    origin = {"Origin": ALLOWED_ORIGIN}
    with TestClient(app) as client:
        for role in RoleCode:
            expected_user_id = find_user_by_role(uow, role)
            login = client.post(
                "/api/v1/auth/demo-session", json={"role_code": role}, headers=origin
            )
            assert login.status_code == 200
            assert login.json()["must_change_password"] is False
            assert login.json()["user"]["id"] == str(expected_user_id)
            assert client.get("/api/v1/auth/me").json()["role_code"] == role
            assert client.delete("/api/v1/auth/session", headers=origin).status_code == 204


def test_owner_bootstrap_password_login_cookie_errors_and_logout(test_settings: Settings) -> None:
    settings = test_settings.model_copy(update={"demo_mode": False})
    app, _, uow = build_seeded_test_app(settings)
    owner_id = find_user_by_role(uow, RoleCode.NETWORK_OWNER)
    origin = {"Origin": ALLOWED_ORIGIN}
    password = "  Владелец сохраняет пробелы  "
    with TestClient(app) as client:
        assert client.get("/api/v1/auth/demo-users").status_code == 404
        assert client.post("/api/v1/auth/demo-session", json={}, headers=origin).status_code == 404
        missing = client.post(
            "/api/v1/auth/session", json={"login": "owner", "password": password}, headers=origin
        )
        assert missing.status_code == 401
        configure_owner(uow, owner_id, "  OwNeR  ", password)
        wrong = client.post(
            "/api/v1/auth/session",
            json={"login": "owner", "password": password.strip()}, headers=origin,
        )
        assert wrong.status_code == 401
        assert wrong.json()["error"]["message"] == missing.json()["error"]["message"]
        valid = {"login": " OWNER ", "password": password}
        assert client.post("/api/v1/auth/session", json=valid).status_code == 403
        response = client.post("/api/v1/auth/session", json=valid, headers=origin)
        assert response.status_code == 200
        assert_matches_openapi("Session", response.json())
        assert {"httponly", "samesite=strict"} <= set(
            part.strip().lower() for part in response.headers["Set-Cookie"].split(";")
        )
        assert password not in response.text and "password_hash" not in response.text
        token = client.cookies.get(settings.session_cookie_name)
        assert token
        assert uow.read_snapshot().sessions[-1].token_hash == hash_session_token(token)
        me = client.get("/api/v1/auth/me")
        assert me.json()["id"] == str(owner_id) and me.json()["login"] == "owner"
        assert client.delete("/api/v1/auth/session", headers=origin).status_code == 204
        assert client.get("/api/v1/auth/me").status_code == 401
    with TestClient(create_app(settings)) as restarted:
        assert restarted.post("/api/v1/auth/session", json=valid, headers=origin).status_code == 200


def test_password_login_is_rate_limited(test_settings: Settings) -> None:
    app, clock, _ = build_seeded_test_app(test_settings)
    with TestClient(app) as client:
        def attempt():
            return client.post(
                "/api/v1/auth/session",
                json={"login": "unknown", "password": "unused"},
                headers={"Origin": ALLOWED_ORIGIN},
            )

        assert all(attempt().status_code == 401 for _ in range(LOGIN_RATE_LIMIT))
        limited = attempt()
        assert limited.status_code == 429
        assert int(limited.headers["Retry-After"]) > 0
        clock.advance(seconds=61)
        assert attempt().status_code == 401


def test_issue_change_and_reset_password_atomically(test_settings: Settings) -> None:
    app, _, uow = build_seeded_test_app(test_settings)
    owner_id = find_user_by_role(uow, RoleCode.NETWORK_OWNER)
    branch_id = uow.read_snapshot().branches[0].id
    origin = {"Origin": ALLOWED_ORIGIN}
    credentials = new_credentials()
    payload = {
        **credentials, "display_name": "Новая учётная запись", "role_code": "employee",
        "branch_ids": [str(branch_id)], "region_ids": [], "active": True,
    }

    def create_account(client, key):
        return client.post(
            "/api/v1/users", json=payload, headers={**origin, "Idempotency-Key": key},
        )

    with TestClient(app) as owner, TestClient(app) as second_owner, TestClient(app) as employee:
        assert login_for(owner, owner_id).status_code == 200
        assert login_for(second_owner, owner_id).status_code == 200
        keys = [str(uuid4()), str(uuid4())]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(create_account, (owner, second_owner), keys))
        assert sorted(item.status_code for item in results) == [201, 409]
        winning_index = next(i for i, item in enumerate(results) if item.status_code == 201)
        result = results[winning_index]
        assert create_account(owner, keys[winning_index]).json() == result.json()
        profile_id = result.json()["id"]
        temporary = credentials["temporary_password"]
        personal = " Личный пароль только сотрудника "
        login = {"login": credentials["login"], "password": temporary}
        pending = employee.post("/api/v1/auth/session", json=login, headers=origin)
        assert pending.json()["must_change_password"] is True
        for path in ("/api/v1/auth/me", "/api/v1/branches"):
            denied = employee.get(path)
            assert denied.status_code == 403
            assert denied.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"
        pending_token = employee.cookies.get(test_settings.session_cookie_name)
        changed = employee.put(
            "/api/v1/auth/password", headers=origin,
            json={"current_password": temporary, "new_password": personal},
        )
        assert changed.status_code == 200 and not changed.json()["must_change_password"]
        assert employee.cookies.get(test_settings.session_cookie_name) != pending_token
        assert employee.get("/api/v1/branches").json()["total"] == 1
        etag = owner.get(f"/api/v1/users/{profile_id}").headers["etag"]
        assigned = owner.patch(
            f"/api/v1/users/{profile_id}", headers={**origin, "If-Match": etag},
            json={"branch_ids": [str(branch_id)]},
        )
        assert assigned.status_code == 200 and employee.get("/api/v1/auth/me").status_code == 200
        reset_password = " Новый временный пароль "
        reset = owner.put(
            f"/api/v1/users/{profile_id}/credentials",
            headers={**origin, "If-Match": assigned.headers["etag"]},
            json={"login": credentials["login"], "temporary_password": reset_password},
        )
        assert reset.status_code == 200
        assert employee.get("/api/v1/auth/me").status_code == 401
        for old in (temporary, personal):
            assert employee.post(
                "/api/v1/auth/session", json={**login, "password": old}, headers=origin
            ).status_code == 401
        assert employee.post(
            "/api/v1/auth/session", json={**login, "password": reset_password}, headers=origin
        ).json()["must_change_password"]
        persisted = json.loads(test_settings.state_file.read_bytes())
        public_records = json.dumps([
            persisted["collections"]["audit_logs"], persisted["collections"]["idempotency_records"],
            result.json(), reset.json(),
        ])
        assert "password_hash" not in public_records and "$argon2" not in public_records
        assert all(secret not in str(persisted) for secret in (temporary, personal, reset_password))
        assert "$argon2id$" in str(persisted["collections"]["users"])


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
            assert login_for(client, str(user_id), origin).status_code == 200
        response = engineer_client.get("/api/v1/branches")
        assert response.status_code == 200
        assert [row["id"] for row in response.json()["items"]] == [str(employee.primary_branch_id)]
        archived = owner_client.delete(
            f"/api/v1/users/{engineer_id}",
            headers={**origin, "If-Match": engineer_client.get("/api/v1/auth/me").headers["etag"]},
        )
        assert archived.status_code == 204

    archived_snapshot = uow.read_snapshot()
    with TestClient(create_app(test_settings)) as client:
        assert login_for(client, engineer_id).status_code == 401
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

        login_resp = login_for(client, str(employee_id), {"Origin": ALLOWED_ORIGIN})
        assert login_resp.status_code == 200

        clock.advance(hours=test_settings.session_ttl_hours, seconds=1)
        expired_resp = client.get("/api/v1/auth/me")
        assert expired_resp.status_code == 401
        assert_matches_openapi("Error", expired_resp.json())

        second_login = login_for(client, str(employee_id), {"Origin": ALLOWED_ORIGIN})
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


def test_scope_change_invalidates_user_sessions_and_validated_previews(
    test_settings: Settings,
) -> None:
    app, clock, uow = build_seeded_test_app(test_settings)
    target_user_id = find_user_by_role(uow, RoleCode.EMPLOYEE)
    other_user_id = find_user_by_role(uow, RoleCode.NETWORK_OWNER)

    with TestClient(app) as target_client, TestClient(app) as other_client:
        target_login = login_for(target_client, str(target_user_id), {"Origin": ALLOWED_ORIGIN})
        assert target_login.status_code == 200
        other_login = login_for(other_client, str(other_user_id), {"Origin": ALLOWED_ORIGIN})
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

        re_login = login_for(target_client, str(target_user.id), {"Origin": ALLOWED_ORIGIN})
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
            response = login_for(client, str(user.id), origin)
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
            **new_credentials(),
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
        profile_path = f'/api/v1/users/{assigned.json()["id"]}'
        with TestClient(app) as other_network_client:
            assert login_for(other_network_client, other_owner.id).status_code == 200
            denied = other_network_client.put(
                profile_path + "/credentials",
                headers={**origin, "If-Match": assigned.headers["etag"]},
                json={
                    "login": user_payload["login"],
                    "temporary_password": "Проверка прав второй сети",
                },
            )
            assert denied.status_code == 404
            assert other_network_client.delete(
                profile_path, headers={**origin, "If-Match": assigned.headers["etag"]},
            ).status_code == 404
        assert employee_client.delete(
            profile_path, headers={**origin, "If-Match": assigned.headers["etag"]},
        ).status_code == 403
        assert (
            owner_client.post(
                "/api/v1/users",
                headers={**origin, "Idempotency-Key": str(uuid4())},
                json={**user_payload, **new_credentials(), "role_code": "network_owner"},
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
        for field in ("login", "password_hash", "must_change_password"):
            record.pop(field, None)
    collections["sessions"][0].pop("password_verified")
    assert test_settings.state_file is not None
    test_settings.state_file.write_text(json.dumps(payload), encoding="utf-8")
    with TestClient(app) as client:
        client.cookies.set(test_settings.session_cookie_name, token)
        assert client.get("/api/v1/auth/me").status_code == 401
        assert login_for(client, historical_user.id).status_code == 401
        assert login_for(client, employee.id).status_code == 200
    stored = JsonUnitOfWork(test_settings.state_file).read_snapshot()
    assert stored.users[1].id == historical_user.id
    assert stored.users[1].role_code == LegacyRoleCode.ADMIN
