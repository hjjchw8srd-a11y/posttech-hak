from dataclasses import replace
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from app.domain.access_scope import AccessScope, build_access_scope
from app.domain.common import (
    CustomFieldEntityType,
    ForbiddenError,
    ImportPreviewState,
    NotFoundError,
    ReadSnapshot,
    RoleCode,
    TaskRecord,
    UserRecord,
    ValidationDomainError,
)
from app.domain.repository import UnitOfWorkTransaction


class PermissionAction(StrEnum):
    BRANCH_READ = "branch:read"
    BRANCH_WRITE = "branch:write"
    PHOTO_READ = "photo:read"
    PHOTO_WRITE = "photo:write"
    EQUIPMENT_READ = "equipment:read"
    EQUIPMENT_WRITE = "equipment:write"
    METER_READ = "meter:read"
    METER_WRITE = "meter:write"
    TARIFF_READ = "tariff:read"
    TARIFF_WRITE = "tariff:write"
    READING_READ = "reading:read"
    READING_WRITE = "reading:write"
    VISITOR_READ = "visitor:read"
    VISITOR_WRITE = "visitor:write"
    IMPORT_WRITE = "import:write"
    TASK_READ = "task:read"
    TASK_WRITE = "task:write"
    TASK_COMPLETE = "task:complete"
    LOG_READ = "log:read"
    LOG_APPEND = "log:append"
    ANALYTICS_READ = "analytics:read"
    LEADERBOARD_READ = "leaderboard:read"
    EXPORT_READ = "export:read"
    CATALOG_READ = "catalog:read"
    CATALOG_WRITE = "catalog:write"
    CUSTOM_FIELD_DEF_READ = "custom_field_def:read"
    CUSTOM_FIELD_DEF_WRITE = "custom_field_def:write"
    CUSTOM_VALUE_READ = "custom_value:read"
    CUSTOM_VALUE_WRITE = "custom_value:write"
    USER_ME_READ = "user:me"
    USER_ADMIN_READ = "user:admin_read"
    USER_ADMIN_WRITE = "user:admin_write"
    AUDIT_READ = "audit:read"
    NOTIFICATION_READ = "notification:read"
    NOTIFICATION_MARK_READ = "notification:mark_read"


ALL_AUTHENTICATED_READ = frozenset(
    {
        PermissionAction.BRANCH_READ,
        PermissionAction.PHOTO_READ,
        PermissionAction.EQUIPMENT_READ,
        PermissionAction.METER_READ,
        PermissionAction.TARIFF_READ,
        PermissionAction.READING_READ,
        PermissionAction.VISITOR_READ,
        PermissionAction.TASK_READ,
        PermissionAction.LOG_READ,
        PermissionAction.ANALYTICS_READ,
        PermissionAction.LEADERBOARD_READ,
        PermissionAction.EXPORT_READ,
        PermissionAction.CATALOG_READ,
        PermissionAction.CUSTOM_FIELD_DEF_READ,
        PermissionAction.CUSTOM_VALUE_READ,
        PermissionAction.USER_ME_READ,
        PermissionAction.NOTIFICATION_READ,
        PermissionAction.NOTIFICATION_MARK_READ,
    }
)

ROLE_PERMISSIONS: dict[RoleCode, frozenset[PermissionAction]] = {
    RoleCode.EMPLOYEE: ALL_AUTHENTICATED_READ
    | frozenset(
        {
            PermissionAction.READING_WRITE,
            PermissionAction.VISITOR_WRITE,
            PermissionAction.IMPORT_WRITE,
            PermissionAction.TASK_COMPLETE,
            PermissionAction.LOG_APPEND,
        }
    ),
    RoleCode.MANAGER: ALL_AUTHENTICATED_READ
    | frozenset(
        {
            PermissionAction.BRANCH_WRITE,
            PermissionAction.PHOTO_WRITE,
            PermissionAction.EQUIPMENT_WRITE,
            PermissionAction.METER_WRITE,
            PermissionAction.TARIFF_WRITE,
            PermissionAction.READING_WRITE,
            PermissionAction.VISITOR_WRITE,
            PermissionAction.IMPORT_WRITE,
            PermissionAction.TASK_WRITE,
            PermissionAction.TASK_COMPLETE,
            PermissionAction.LOG_APPEND,
            PermissionAction.CUSTOM_VALUE_WRITE,
        }
    ),
    RoleCode.MAINTENANCE: ALL_AUTHENTICATED_READ
    | frozenset(
        {
            PermissionAction.EQUIPMENT_WRITE,
            PermissionAction.METER_WRITE,
            PermissionAction.TARIFF_WRITE,
            PermissionAction.READING_WRITE,
            PermissionAction.VISITOR_WRITE,
            PermissionAction.IMPORT_WRITE,
            PermissionAction.TASK_WRITE,
            PermissionAction.TASK_COMPLETE,
            PermissionAction.LOG_APPEND,
            PermissionAction.CUSTOM_VALUE_WRITE,
        }
    ),
    RoleCode.REGIONAL_MANAGER: ALL_AUTHENTICATED_READ
    | frozenset(
        {
            PermissionAction.BRANCH_WRITE,
            PermissionAction.PHOTO_WRITE,
            PermissionAction.EQUIPMENT_WRITE,
            PermissionAction.METER_WRITE,
            PermissionAction.TARIFF_WRITE,
            PermissionAction.READING_WRITE,
            PermissionAction.VISITOR_WRITE,
            PermissionAction.IMPORT_WRITE,
            PermissionAction.TASK_WRITE,
            PermissionAction.TASK_COMPLETE,
            PermissionAction.LOG_APPEND,
            PermissionAction.CUSTOM_VALUE_WRITE,
        }
    ),
    RoleCode.ADMIN: ALL_AUTHENTICATED_READ
    | frozenset(
        {
            PermissionAction.BRANCH_WRITE,
            PermissionAction.PHOTO_WRITE,
            PermissionAction.EQUIPMENT_WRITE,
            PermissionAction.METER_WRITE,
            PermissionAction.TARIFF_WRITE,
            PermissionAction.READING_WRITE,
            PermissionAction.VISITOR_WRITE,
            PermissionAction.IMPORT_WRITE,
            PermissionAction.TASK_WRITE,
            PermissionAction.TASK_COMPLETE,
            PermissionAction.LOG_APPEND,
            PermissionAction.CATALOG_WRITE,
            PermissionAction.CUSTOM_FIELD_DEF_WRITE,
            PermissionAction.CUSTOM_VALUE_WRITE,
            PermissionAction.USER_ADMIN_READ,
            PermissionAction.USER_ADMIN_WRITE,
            PermissionAction.AUDIT_READ,
        }
    ),
}


def has_role_permission(role_code: RoleCode, action: PermissionAction) -> bool:
    return action in ROLE_PERMISSIONS.get(role_code, frozenset())


def authorize_role_action(scope: AccessScope, action: PermissionAction) -> None:
    if not has_role_permission(scope.role_code, action):
        raise ForbiddenError("FORBIDDEN", "Недостаточно прав для выполнения операции.")


def authorize_branch_access(scope: AccessScope, branch_id: UUID) -> None:
    if not scope.allows_branch_id(branch_id):
        raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")


def authorize_task_completion(scope: AccessScope, task: TaskRecord) -> None:
    authorize_role_action(scope, PermissionAction.TASK_COMPLETE)
    authorize_branch_access(scope, task.branch_id)
    if scope.role_code == RoleCode.EMPLOYEE and task.assigned_user_id != scope.user_id:
        raise ForbiddenError(
            "FORBIDDEN",
            "Сотрудник может выполнять и фиксировать в журнале только назначенные ему работы.",
        )


def authorize_custom_value_write(
    scope: AccessScope,
    entity_type: CustomFieldEntityType,
    branch_id: UUID,
) -> None:
    authorize_role_action(scope, PermissionAction.CUSTOM_VALUE_WRITE)
    authorize_branch_access(scope, branch_id)
    if scope.role_code == RoleCode.MAINTENANCE and entity_type == CustomFieldEntityType.BRANCH:
        raise ForbiddenError(
            "FORBIDDEN",
            "Служба эксплуатации может редактировать параметры только оборудования и работ.",
        )


def resolve_scoped_branch_ids(
    scope: AccessScope,
    snapshot: ReadSnapshot,
    *,
    region_id: UUID | None = None,
    settlement_id: UUID | None = None,
    branch_id: UUID | None = None,
    include_archived: bool = False,
) -> frozenset[UUID]:
    regions_by_id = {
        item.id: item
        for item in snapshot.regions
        if include_archived or item.archived_at is None
    }
    settlements_by_id = {
        item.id: item
        for item in snapshot.settlements
        if include_archived or item.archived_at is None
    }
    branches_by_id = {
        item.id: item
        for item in snapshot.branches
        if (include_archived or item.archived_at is None) and scope.allows_branch_id(item.id)
    }

    if region_id is not None and (
        region_id not in regions_by_id or not scope.allows_region_id(region_id)
    ):
        raise NotFoundError("NOT_FOUND", "Регион не найден или недоступен.")

    if settlement_id is not None:
        settlement = settlements_by_id.get(settlement_id)
        if settlement is None or not scope.allows_region_id(settlement.region_id):
            raise NotFoundError("NOT_FOUND", "Населённый пункт не найден или недоступен.")
        if region_id is not None and settlement.region_id != region_id:
            raise ValidationDomainError(
                "INCOMPATIBLE_GEOGRAPHY",
                "Населённый пункт не принадлежит выбранному региону.",
            )

    if branch_id is not None:
        branch = branches_by_id.get(branch_id)
        if branch is None:
            raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")
        branch_settlement = settlements_by_id.get(branch.settlement_id)
        if settlement_id is not None and branch.settlement_id != settlement_id:
            raise ValidationDomainError(
                "INCOMPATIBLE_GEOGRAPHY",
                "Отделение не принадлежит выбранному населённому пункту.",
            )
        if region_id is not None and (
            branch_settlement is None or branch_settlement.region_id != region_id
        ):
            raise ValidationDomainError(
                "INCOMPATIBLE_GEOGRAPHY",
                "Отделение не принадлежит выбранному региону.",
            )
        return frozenset({branch_id})

    result: set[UUID] = set()
    for candidate_id, branch in branches_by_id.items():
        if settlement_id is not None and branch.settlement_id != settlement_id:
            continue
        if region_id is not None:
            branch_settlement = settlements_by_id.get(branch.settlement_id)
            if branch_settlement is None or branch_settlement.region_id != region_id:
                continue
        result.add(candidate_id)
    return frozenset(result)


def build_scope_label(user: UserRecord, snapshot: ReadSnapshot) -> str:
    if user.role_code in (RoleCode.MANAGER, RoleCode.ADMIN):
        return "Вся доступная сеть"
    if user.role_code in (RoleCode.MAINTENANCE, RoleCode.REGIONAL_MANAGER):
        regions_by_id = {item.id: item.name for item in snapshot.regions}
        names = [regions_by_id[rid] for rid in user.region_ids if rid in regions_by_id]
        return ", ".join(names) if names else "Региональная область"
    branches_by_id = {item.id: item for item in snapshot.branches}
    settlements_by_id = {item.id: item.name for item in snapshot.settlements}
    labels: list[str] = []
    for bid in user.branch_ids:
        branch = branches_by_id.get(bid)
        if branch is None:
            continue
        city = settlements_by_id.get(branch.settlement_id, "")
        labels.append(f"{branch.postal_code} · {city}" if city else branch.postal_code)
    return ", ".join(labels) if labels else "Отделение"


def invalidate_user_sessions_and_previews(
    tx: UnitOfWorkTransaction,
    target_user_id: UUID,
    now: datetime,
) -> None:
    snap = tx.snapshot()
    target_user = next((item for item in snap.users if item.id == target_user_id), None)
    if target_user is None:
        return
    system_scope = AccessScope(
        user_id=target_user.id,
        role_code=RoleCode.ADMIN,
        scope_revision=target_user.version,
        is_global=True,
        allowed_region_ids=frozenset(),
        allowed_branch_ids=frozenset(),
        primary_branch_id=None,
    )
    for session in tx.sessions.list(system_scope):
        if session.user_id == target_user_id and session.revoked_at is None:
            tx.sessions.update(
                replace(session, revoked_at=now, updated_at=now),
                system_scope,
                expected_version=session.version,
            )

    owner_scope = build_access_scope(target_user, snap)
    for preview in tx.import_previews.list(owner_scope):
        if preview.state == ImportPreviewState.VALIDATED and preview.expires_at > now:
            tx.import_previews.update(
                replace(preview, expires_at=now, updated_at=now),
                owner_scope,
                expected_version=preview.version,
            )
