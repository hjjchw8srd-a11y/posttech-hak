import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

import jsonschema
import pytest
from fastapi import Depends, FastAPI, Query, Request
from fastapi.testclient import TestClient
from legacy_seed.config import DEFAULT_AS_OF_ISO
from legacy_seed.generator import build_seed_snapshot

from app.api.auth import router as auth_router
from app.api.dependencies import (
    enforce_write_rate_limit,
    get_current_auth,
    require_permission,
)
from app.api.errors import (
    PayloadTooLargeError,
    PreconditionRequiredError,
    UnsupportedMediaTypeError,
    domain_error_status_code,
    register_domain_exception_handlers,
)
from app.config import Settings
from app.domain.access import (
    PermissionAction,
    authorize_branch_access,
    authorize_custom_value_write,
    authorize_role_action,
    authorize_task_completion,
    has_role_permission,
    resolve_scoped_branch_ids,
)
from app.domain.access_scope import AccessScope
from app.domain.clock import ensure_utc
from app.domain.common import (
    CustomFieldEntityType,
    ForbiddenError,
    NotFoundError,
    RoleCode,
    StaleVersionError,
    StorageBusyError,
    TaskRecord,
    TaskStatus,
    ValidationDomainError,
)
from app.main import create_app
from app.services.auth import WRITE_RATE_LIMIT, AuthenticatedContext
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


def assert_matches_error_schema(payload: Any) -> None:
    spec = load_openapi_spec()
    schema = {"$ref": "#/components/schemas/Error", **spec}
    validator_cls = jsonschema.validators.validator_for(spec)
    validator_cls(schema).validate(payload)


def build_scope_test_app(
    settings: Settings,
) -> tuple[FastAPI, MutableClock, JsonUnitOfWork]:
    clock = MutableClock(datetime.fromisoformat(DEFAULT_AS_OF_ISO.replace("Z", "+00:00")))
    assert settings.state_file is not None
    uow = JsonUnitOfWork(settings.state_file, clock=clock)
    snapshot, _ = build_seed_snapshot(as_of=clock.now())
    uow.write_initial_snapshot(snapshot)

    app = create_app(settings)
    app.state.clock = clock
    register_domain_exception_handlers(app)
    app.include_router(auth_router)

    @app.get("/api/v1/test-scope/branches")
    def scoped_branches(
        auth: Annotated[
            AuthenticatedContext,
            Depends(require_permission(PermissionAction.BRANCH_READ)),
        ],
        region_id: Annotated[UUID | None, Query()] = None,
        settlement_id: Annotated[UUID | None, Query()] = None,
        branch_id: Annotated[UUID | None, Query()] = None,
    ) -> dict[str, Any]:
        branch_ids = resolve_scoped_branch_ids(
            auth.scope,
            auth.snapshot,
            region_id=region_id,
            settlement_id=settlement_id,
            branch_id=branch_id,
        )
        return {
            "total": len(branch_ids),
            "items": sorted(str(item) for item in branch_ids),
            "actor_id": str(auth.user.id),
            "scope_revision": auth.scope.scope_revision,
        }

    @app.post("/api/v1/test-scope/actions/{action_name}")
    def action_gate(
        action_name: str,
        request: Request,
        auth: Annotated[AuthenticatedContext, Depends(get_current_auth)],
        _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    ) -> dict[str, Any]:
        action = PermissionAction(action_name)
        authorize_role_action(auth.scope, action)
        return {
            "ok": True,
            "actor_id": str(auth.user.id),
            "role": auth.scope.role_code.value,
            "spoof_ignored": request.headers.get("x-user-id"),
        }

    @app.post("/api/v1/test-scope/custom-values/{entity_type}/{branch_id}")
    def custom_value_gate(
        entity_type: CustomFieldEntityType,
        branch_id: UUID,
        auth: Annotated[AuthenticatedContext, Depends(get_current_auth)],
    ) -> dict[str, Any]:
        authorize_custom_value_write(auth.scope, entity_type, branch_id)
        return {"ok": True, "branch_id": str(branch_id)}

    @app.get("/api/v1/test-scope/errors/{kind}")
    def raise_error(kind: str) -> dict[str, Any]:
        mapping: dict[str, Exception] = {
            "stale": StaleVersionError("STALE_VERSION", "Устаревшая версия."),
            "too_large": PayloadTooLargeError("PAYLOAD_TOO_LARGE", "Файл слишком большой."),
            "media": UnsupportedMediaTypeError("UNSUPPORTED_MEDIA_TYPE", "Неподдерживаемый тип."),
            "precondition": PreconditionRequiredError("PRECONDITION_REQUIRED", "Нужен If-Match."),
            "busy": StorageBusyError("STORAGE_BUSY", "Хранилище занято."),
        }
        raise mapping[kind]

    return app, clock, uow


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


@pytest.mark.parametrize(
    ("role_code", "expected_allowed", "expected_forbidden"),
    [
        (
            RoleCode.EMPLOYEE,
            [
                PermissionAction.BRANCH_READ,
                PermissionAction.TARIFF_READ,
                PermissionAction.CATALOG_READ,
                PermissionAction.CUSTOM_FIELD_DEF_READ,
                PermissionAction.READING_WRITE,
                PermissionAction.VISITOR_WRITE,
                PermissionAction.IMPORT_WRITE,
                PermissionAction.TASK_COMPLETE,
                PermissionAction.LOG_APPEND,
            ],
            [
                PermissionAction.BRANCH_WRITE,
                PermissionAction.EQUIPMENT_WRITE,
                PermissionAction.METER_WRITE,
                PermissionAction.TARIFF_WRITE,
                PermissionAction.TASK_WRITE,
                PermissionAction.CATALOG_WRITE,
                PermissionAction.CUSTOM_FIELD_DEF_WRITE,
                PermissionAction.CUSTOM_VALUE_WRITE,
                PermissionAction.USER_ADMIN_READ,
                PermissionAction.USER_ADMIN_WRITE,
                PermissionAction.AUDIT_READ,
            ],
        ),
        (
            RoleCode.MAINTENANCE,
            [
                PermissionAction.EQUIPMENT_WRITE,
                PermissionAction.METER_WRITE,
                PermissionAction.TARIFF_WRITE,
                PermissionAction.TASK_WRITE,
                PermissionAction.TASK_COMPLETE,
                PermissionAction.LOG_APPEND,
                PermissionAction.CUSTOM_VALUE_WRITE,
            ],
            [
                PermissionAction.BRANCH_WRITE,
                PermissionAction.PHOTO_WRITE,
                PermissionAction.CATALOG_WRITE,
                PermissionAction.CUSTOM_FIELD_DEF_WRITE,
                PermissionAction.USER_ADMIN_READ,
                PermissionAction.USER_ADMIN_WRITE,
                PermissionAction.AUDIT_READ,
            ],
        ),
        (
            RoleCode.REGIONAL_MANAGER,
            [
                PermissionAction.BRANCH_WRITE,
                PermissionAction.PHOTO_WRITE,
                PermissionAction.EQUIPMENT_WRITE,
                PermissionAction.METER_WRITE,
                PermissionAction.TARIFF_WRITE,
                PermissionAction.TASK_WRITE,
                PermissionAction.CUSTOM_VALUE_WRITE,
            ],
            [
                PermissionAction.CATALOG_WRITE,
                PermissionAction.CUSTOM_FIELD_DEF_WRITE,
                PermissionAction.USER_ADMIN_READ,
                PermissionAction.USER_ADMIN_WRITE,
                PermissionAction.AUDIT_READ,
            ],
        ),
        (
            RoleCode.MANAGER,
            [
                PermissionAction.BRANCH_WRITE,
                PermissionAction.TARIFF_WRITE,
                PermissionAction.ANALYTICS_READ,
                PermissionAction.EXPORT_READ,
            ],
            [
                PermissionAction.CATALOG_WRITE,
                PermissionAction.CUSTOM_FIELD_DEF_WRITE,
                PermissionAction.USER_ADMIN_READ,
                PermissionAction.USER_ADMIN_WRITE,
                PermissionAction.AUDIT_READ,
            ],
        ),
        (
            RoleCode.ADMIN,
            [
                PermissionAction.CATALOG_WRITE,
                PermissionAction.CUSTOM_FIELD_DEF_WRITE,
                PermissionAction.USER_ADMIN_READ,
                PermissionAction.USER_ADMIN_WRITE,
                PermissionAction.AUDIT_READ,
                PermissionAction.BRANCH_WRITE,
            ],
            [],
        ),
    ],
)
def test_role_permission_matrix_across_all_five_roles(
    test_settings: Settings,
    role_code: RoleCode,
    expected_allowed: list[PermissionAction],
    expected_forbidden: list[PermissionAction],
) -> None:
    app, _, uow = build_scope_test_app(test_settings)
    with TestClient(app) as client:
        login_as_role(client, uow, role_code)
        for action in expected_allowed:
            assert has_role_permission(role_code, action)
            resp = client.post(
                f"/api/v1/test-scope/actions/{action.value}",
                headers={"Origin": ALLOWED_ORIGIN},
            )
            assert resp.status_code == 200
        for action in expected_forbidden:
            assert not has_role_permission(role_code, action)
            resp = client.post(
                f"/api/v1/test-scope/actions/{action.value}",
                headers={"Origin": ALLOWED_ORIGIN},
            )
            assert resp.status_code == 403
            assert_matches_error_schema(resp.json())


def test_task_completion_and_custom_value_guards(test_settings: Settings) -> None:
    app, _, uow = build_scope_test_app(test_settings)
    snapshot = uow.read_snapshot()
    employee = next(item for item in snapshot.users if item.role_code == RoleCode.EMPLOYEE)
    maintenance = next(item for item in snapshot.users if item.role_code == RoleCode.MAINTENANCE)
    other_user = next(item for item in snapshot.users if item.role_code == RoleCode.MANAGER)

    in_scope_branch_id = employee.branch_ids[0]
    out_of_scope_branch_id = next(
        item.id
        for item in snapshot.branches
        if item.settlement_id not in {
            s.id for s in snapshot.settlements if s.region_id in set(maintenance.region_ids)
        }
        and item.id != in_scope_branch_id
    )

    sample_task = snapshot.maintenance_tasks[0]
    assigned_task = TaskRecord(
        id=sample_task.id,
        version=sample_task.version,
        created_at=sample_task.created_at,
        updated_at=sample_task.updated_at,
        archived_at=None,
        branch_id=in_scope_branch_id,
        maintenance_type_id=sample_task.maintenance_type_id,
        title=sample_task.title,
        assigned_user_id=employee.id,
        contractor_id=None,
        due_at=sample_task.due_at,
        status=TaskStatus.PLANNED,
        recurrence_days=None,
        series_id=None,
        occurrence_date=sample_task.occurrence_date,
    )
    unassigned_in_scope = TaskRecord(
        id=sample_task.id,
        version=sample_task.version,
        created_at=sample_task.created_at,
        updated_at=sample_task.updated_at,
        archived_at=None,
        branch_id=in_scope_branch_id,
        maintenance_type_id=sample_task.maintenance_type_id,
        title=sample_task.title,
        assigned_user_id=other_user.id,
        contractor_id=None,
        due_at=sample_task.due_at,
        status=TaskStatus.PLANNED,
        recurrence_days=None,
        series_id=None,
        occurrence_date=sample_task.occurrence_date,
    )
    out_of_scope_task = TaskRecord(
        id=sample_task.id,
        version=sample_task.version,
        created_at=sample_task.created_at,
        updated_at=sample_task.updated_at,
        archived_at=None,
        branch_id=out_of_scope_branch_id,
        maintenance_type_id=sample_task.maintenance_type_id,
        title=sample_task.title,
        assigned_user_id=employee.id,
        contractor_id=None,
        due_at=sample_task.due_at,
        status=TaskStatus.PLANNED,
        recurrence_days=None,
        series_id=None,
        occurrence_date=sample_task.occurrence_date,
    )

    employee_scope = AccessScope(
        user_id=employee.id,
        role_code=RoleCode.EMPLOYEE,
        scope_revision=employee.version,
        is_global=False,
        allowed_region_ids=frozenset(),
        allowed_branch_ids=frozenset({in_scope_branch_id}),
        primary_branch_id=in_scope_branch_id,
    )
    authorize_task_completion(employee_scope, assigned_task)
    with pytest.raises(ForbiddenError):
        authorize_task_completion(employee_scope, unassigned_in_scope)
    with pytest.raises(NotFoundError):
        authorize_task_completion(employee_scope, out_of_scope_task)
    with pytest.raises(NotFoundError):
        authorize_branch_access(employee_scope, out_of_scope_branch_id)

    maint_in_scope_branch = next(
        item.id
        for item in snapshot.branches
        if any(
            s.id == item.settlement_id and s.region_id in set(maintenance.region_ids)
            for s in snapshot.settlements
        )
    )
    with TestClient(app) as client:
        login_as_role(client, uow, RoleCode.MAINTENANCE, index=0)
        assert (
            client.post(
                f"/api/v1/test-scope/custom-values/equipment/{maint_in_scope_branch}",
                headers={"Origin": ALLOWED_ORIGIN},
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v1/test-scope/custom-values/task/{maint_in_scope_branch}",
                headers={"Origin": ALLOWED_ORIGIN},
            ).status_code
            == 200
        )
        branch_custom_resp = client.post(
            f"/api/v1/test-scope/custom-values/branch/{maint_in_scope_branch}",
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert branch_custom_resp.status_code == 403
        assert_matches_error_schema(branch_custom_resp.json())

        out_of_scope_custom = client.post(
            f"/api/v1/test-scope/custom-values/equipment/{out_of_scope_branch_id}",
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert out_of_scope_custom.status_code == 404
        assert_matches_error_schema(out_of_scope_custom.json())


def test_geography_scope_isolation_prevents_network_leaks_and_distinguishes_404_vs_422(
    test_settings: Settings,
) -> None:
    app, _, uow = build_scope_test_app(test_settings)
    snapshot = uow.read_snapshot()
    reg_manager = next(
        item for item in snapshot.users if item.role_code == RoleCode.REGIONAL_MANAGER
    )
    allowed_regions = list(reg_manager.region_ids)
    assert len(allowed_regions) >= 2
    region_a, region_b = allowed_regions[0], allowed_regions[1]
    settlement_in_b = next(item for item in snapshot.settlements if item.region_id == region_b)
    branch_in_a = next(
        item
        for item in snapshot.branches
        if any(s.id == item.settlement_id and s.region_id == region_a for s in snapshot.settlements)
    )
    forbidden_region = next(
        item for item in snapshot.regions if item.id not in set(allowed_regions)
    )
    forbidden_settlement = next(
        item for item in snapshot.settlements if item.region_id == forbidden_region.id
    )
    forbidden_branch = next(
        item for item in snapshot.branches if item.settlement_id == forbidden_settlement.id
    )

    with TestClient(app) as client:
        login_as_role(client, uow, RoleCode.REGIONAL_MANAGER)
        list_resp = client.get("/api/v1/test-scope/branches")
        assert list_resp.status_code == 200
        body = list_resp.json()
        assert 0 < body["total"] < len(snapshot.branches)
        assert str(forbidden_branch.id) not in body["items"]

        out_region = client.get(f"/api/v1/test-scope/branches?region_id={forbidden_region.id}")
        assert out_region.status_code == 404
        assert_matches_error_schema(out_region.json())

        out_settlement = client.get(
            f"/api/v1/test-scope/branches?settlement_id={forbidden_settlement.id}"
        )
        assert out_settlement.status_code == 404
        assert_matches_error_schema(out_settlement.json())

        out_branch = client.get(f"/api/v1/test-scope/branches?branch_id={forbidden_branch.id}")
        assert out_branch.status_code == 404
        assert_matches_error_schema(out_branch.json())

        mismatch_region_settlement = client.get(
            f"/api/v1/test-scope/branches?region_id={region_a}&settlement_id={settlement_in_b.id}"
        )
        assert mismatch_region_settlement.status_code == 422
        assert mismatch_region_settlement.json()["error"]["code"] == "INCOMPATIBLE_GEOGRAPHY"
        assert_matches_error_schema(mismatch_region_settlement.json())

        mismatch_branch_settlement = client.get(
            f"/api/v1/test-scope/branches?settlement_id={settlement_in_b.id}&branch_id={branch_in_a.id}"
        )
        assert mismatch_branch_settlement.status_code == 422
        assert mismatch_branch_settlement.json()["error"]["code"] == "INCOMPATIBLE_GEOGRAPHY"
        assert_matches_error_schema(mismatch_branch_settlement.json())


def test_actor_anti_spoofing_internal_collection_isolation_and_write_rate_limit(
    test_settings: Settings,
) -> None:
    app, clock, uow = build_scope_test_app(test_settings)
    snapshot = uow.read_snapshot()
    employee = next(item for item in snapshot.users if item.role_code == RoleCode.EMPLOYEE)
    manager = next(item for item in snapshot.users if item.role_code == RoleCode.MANAGER)

    employee_scope = AccessScope(
        user_id=employee.id,
        role_code=RoleCode.EMPLOYEE,
        scope_revision=employee.version,
        is_global=False,
        allowed_region_ids=frozenset(),
        allowed_branch_ids=frozenset(employee.branch_ids),
        primary_branch_id=employee.branch_ids[0],
    )
    with uow.transaction() as tx:
        assert tx.sessions.list(employee_scope) == []
        assert tx.audit_logs.list(employee_scope) == []

    with TestClient(app) as client_one, TestClient(app) as client_two:
        login_as_role(client_one, uow, RoleCode.EMPLOYEE)
        login_as_role(client_two, uow, RoleCode.MANAGER)

        spoof_resp = client_one.post(
            f"/api/v1/test-scope/actions/{PermissionAction.READING_WRITE.value}"
            f"?user_id={manager.id}",
            headers={"Origin": ALLOWED_ORIGIN, "X-User-Id": str(manager.id)},
            json={"actor_id": str(manager.id)},
        )
        assert spoof_resp.status_code == 200
        assert spoof_resp.json()["actor_id"] == str(employee.id)
        assert spoof_resp.json()["role"] == RoleCode.EMPLOYEE.value

        for _ in range(WRITE_RATE_LIMIT - 1):
            ok_resp = client_one.post(
                f"/api/v1/test-scope/actions/{PermissionAction.READING_WRITE.value}",
                headers={"Origin": ALLOWED_ORIGIN},
            )
            assert ok_resp.status_code == 200

        throttled = client_one.post(
            f"/api/v1/test-scope/actions/{PermissionAction.READING_WRITE.value}",
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert throttled.status_code == 429
        assert int(throttled.headers["retry-after"]) >= 1
        assert throttled.json()["error"]["code"] == "RATE_LIMITED"
        assert_matches_error_schema(throttled.json())

        manager_resp = client_two.post(
            f"/api/v1/test-scope/actions/{PermissionAction.BRANCH_WRITE.value}",
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert manager_resp.status_code == 200

        clock.advance(seconds=61)
        recovered = client_one.post(
            f"/api/v1/test-scope/actions/{PermissionAction.READING_WRITE.value}",
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert recovered.status_code == 200

        for kind, expected_status in [
            ("stale", 412),
            ("too_large", 413),
            ("media", 415),
            ("precondition", 428),
            ("busy", 503),
        ]:
            err_resp = client_two.get(f"/api/v1/test-scope/errors/{kind}")
            assert err_resp.status_code == expected_status
            assert_matches_error_schema(err_resp.json())
            if kind == "busy":
                assert err_resp.headers["retry-after"] == "1"

        assert domain_error_status_code(ValidationDomainError("V", "v")) == 422
