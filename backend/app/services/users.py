from dataclasses import replace
from datetime import datetime
from uuid import UUID, uuid4

from app.domain.access import (
    PermissionAction,
    authorize_role_action,
    invalidate_user_sessions_and_previews,
)
from app.domain.common import (
    ConflictError,
    NotFoundError,
    ReadSnapshot,
    RoleCode,
    StaleVersionError,
    UserRecord,
    ValidationDomainError,
)
from app.domain.repository import UnitOfWork
from app.schemas.auth import UserDTO
from app.schemas.users import AuditDTO, RoleDTO, UserCreateDTO, UserPatchDTO
from app.services.auth import AuthenticatedContext
from app.services.catalogs import (
    ListPage,
    MutationOutcome,
    apply_search_sort_paginate,
    hash_request_payload,
    make_audit_record,
    make_idempotency_record,
)

USER_SORT_WHITELIST = {"display_name": lambda item: item.display_name.lower()}
ROLE_SORT_WHITELIST = {"code": lambda item: item.code.value}
AUDIT_SORT_WHITELIST = {"timestamp": lambda item: item.timestamp}


class UsersService:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def list_users(
        self,
        auth: AuthenticatedContext,
        *,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
    ) -> ListPage[UserDTO]:
        authorize_role_action(auth.scope, PermissionAction.USER_ADMIN_READ)
        snapshot = auth.snapshot
        items = [user for user in snapshot.users if user.archived_at is None]
        return apply_search_sort_paginate(
            items,
            q=q,
            search_values_fn=lambda item: (item.display_name, item.role_code.value),
            sort=sort,
            sort_whitelist=USER_SORT_WHITELIST,
            default_sort="display_name",
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
            to_dto=UserDTO.from_record,
        )

    def get_user(self, auth: AuthenticatedContext, user_id: UUID) -> UserDTO:
        authorize_role_action(auth.scope, PermissionAction.USER_ADMIN_READ)
        user = next(
            (
                item
                for item in auth.snapshot.users
                if item.id == user_id and item.archived_at is None
            ),
            None,
        )
        if user is None:
            raise NotFoundError("NOT_FOUND", "Пользователь не найден.")
        return UserDTO.from_record(user)

    def create_user(
        self,
        auth: AuthenticatedContext,
        payload: UserCreateDTO,
        *,
        idempotency_key: UUID,
        route: str,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[UserDTO]:
        authorize_role_action(auth.scope, PermissionAction.USER_ADMIN_WRITE)
        request_hash = hash_request_payload(payload.model_dump(mode="json"))

        with self._uow.transaction() as tx:
            existing_idemp = tx.find_or_check_idempotency(
                auth.user.id, route, str(idempotency_key), request_hash
            )
            if existing_idemp is not None:
                dto = UserDTO.model_validate(dict(existing_idemp.response))
                return MutationOutcome(dto=dto, version=dto.version, replayed=True)

            snap = tx.snapshot()
            branch_ids, region_ids = self._validate_user_scope(
                snap,
                payload.role_code,
                payload.branch_ids,
                payload.region_ids,
            )
            record = UserRecord(
                id=uuid4(),
                version=1,
                created_at=now,
                updated_at=now,
                archived_at=None,
                display_name=payload.display_name,
                role_code=payload.role_code,
                branch_ids=branch_ids,
                region_ids=region_ids,
                active=payload.active,
            )
            tx.users.add(record, auth.scope)
            dto = UserDTO.from_record(record)
            serialized = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="user.create",
                    entity_type="user",
                    entity_id=record.id,
                    before=None,
                    after=serialized,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.save_idempotency_record(
                make_idempotency_record(
                    principal_id=auth.user.id,
                    route=route,
                    key=idempotency_key,
                    request_hash=request_hash,
                    status_code=201,
                    response=serialized,
                    now=now,
                )
            )
            tx.commit()
            return MutationOutcome(dto=dto, version=record.version)

    def update_user(
        self,
        auth: AuthenticatedContext,
        user_id: UUID,
        payload: UserPatchDTO,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[UserDTO]:
        authorize_role_action(auth.scope, PermissionAction.USER_ADMIN_WRITE)

        with self._uow.transaction() as tx:
            existing = tx.users.get(user_id, auth.scope, include_archived=False)
            if existing is None:
                raise NotFoundError("NOT_FOUND", "Пользователь не найден.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия пользователя устарела.")

            snap = tx.snapshot()
            fields_set = payload.model_fields_set
            new_role = (
                payload.role_code
                if "role_code" in fields_set and payload.role_code is not None
                else existing.role_code
            )
            new_active = (
                payload.active
                if "active" in fields_set and payload.active is not None
                else existing.active
            )
            raw_branches = (
                payload.branch_ids
                if "branch_ids" in fields_set and payload.branch_ids is not None
                else list(existing.branch_ids)
            )
            raw_regions = (
                payload.region_ids
                if "region_ids" in fields_set and payload.region_ids is not None
                else list(existing.region_ids)
            )

            if existing.id == auth.user.id:
                if new_role != RoleCode.ADMIN:
                    raise ConflictError(
                        "SELF_DEMOTION_FORBIDDEN",
                        "Администратор не может понизить собственную роль.",
                    )
                if not new_active:
                    raise ConflictError(
                        "SELF_DEACTIVATION_FORBIDDEN",
                        "Администратор не может отключить собственную учётную запись.",
                    )

            if (
                existing.role_code == RoleCode.ADMIN
                and existing.active
                and (new_role != RoleCode.ADMIN or not new_active)
                and not self._has_other_active_admin(snap, existing.id)
            ):
                raise ConflictError(
                    "LAST_ADMIN_FORBIDDEN",
                    "В системе должен оставаться хотя бы один активный администратор.",
                )

            new_branch_ids, new_region_ids = self._validate_user_scope(
                snap, new_role, raw_branches, raw_regions
            )
            before_dict = UserDTO.from_record(existing).model_dump(mode="json")
            candidate = replace(
                existing,
                display_name=(
                    payload.display_name
                    if "display_name" in fields_set and payload.display_name is not None
                    else existing.display_name
                ),
                role_code=new_role,
                branch_ids=new_branch_ids,
                region_ids=new_region_ids,
                active=new_active,
                updated_at=now,
            )
            updated = tx.users.update(candidate, auth.scope, expected_version=expected_version)

            access_changed = (
                updated.role_code != existing.role_code
                or updated.branch_ids != existing.branch_ids
                or updated.region_ids != existing.region_ids
                or updated.active != existing.active
            )
            if access_changed:
                invalidate_user_sessions_and_previews(tx, updated.id, now)

            dto = UserDTO.from_record(updated)
            after_dict = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="user.update",
                    entity_type="user",
                    entity_id=updated.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()
            return MutationOutcome(dto=dto, version=updated.version)

    def archive_user(
        self,
        auth: AuthenticatedContext,
        user_id: UUID,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> None:
        authorize_role_action(auth.scope, PermissionAction.USER_ADMIN_WRITE)

        with self._uow.transaction() as tx:
            existing = tx.users.get(user_id, auth.scope, include_archived=True)
            if existing is None:
                raise NotFoundError("NOT_FOUND", "Пользователь не найден.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия пользователя устарела.")
            if existing.id == auth.user.id:
                raise ConflictError(
                    "SELF_DELETE_FORBIDDEN",
                    "Администратор не может архивировать собственную учётную запись.",
                )

            snap = tx.snapshot()
            if (
                existing.role_code == RoleCode.ADMIN
                and existing.active
                and not self._has_other_active_admin(snap, existing.id)
            ):
                raise ConflictError(
                    "LAST_ADMIN_FORBIDDEN",
                    "В системе должен оставаться хотя бы один активный администратор.",
                )

            before_dict = UserDTO.from_record(existing).model_dump(mode="json")
            archived = tx.users.archive(
                user_id,
                auth.scope,
                expected_version=expected_version,
                archived_at=now,
            )
            invalidate_user_sessions_and_previews(tx, archived.id, now)
            after_dict = UserDTO.from_record(archived).model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="user.archive",
                    entity_type="user",
                    entity_id=archived.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()

    def list_roles(
        self,
        auth: AuthenticatedContext,
        *,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
    ) -> ListPage[RoleDTO]:
        authorize_role_action(auth.scope, PermissionAction.USER_ME_READ)
        snapshot = auth.snapshot
        items = [role for role in snapshot.roles if role.archived_at is None]
        return apply_search_sort_paginate(
            items,
            q=q,
            search_values_fn=lambda item: (item.code.value, item.name),
            sort=sort,
            sort_whitelist=ROLE_SORT_WHITELIST,
            default_sort="code",
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
            to_dto=RoleDTO.from_record,
        )

    def list_audit(
        self,
        auth: AuthenticatedContext,
        *,
        actor_id: UUID | None,
        entity_id: UUID | None,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
    ) -> ListPage[AuditDTO]:
        authorize_role_action(auth.scope, PermissionAction.AUDIT_READ)
        snapshot = auth.snapshot
        items = [
            entry
            for entry in snapshot.audit_logs
            if entry.archived_at is None
            and (actor_id is None or entry.actor_id == actor_id)
            and (entity_id is None or entry.entity_id == entity_id)
        ]
        return apply_search_sort_paginate(
            items,
            q=q,
            search_values_fn=lambda item: (item.action, item.entity_type),
            sort=sort,
            sort_whitelist=AUDIT_SORT_WHITELIST,
            default_sort="timestamp",
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
            to_dto=AuditDTO.from_record,
        )

    @staticmethod
    def _has_other_active_admin(snapshot: ReadSnapshot, excluded_user_id: UUID) -> bool:
        return any(
            user.id != excluded_user_id
            and user.archived_at is None
            and user.active
            and user.role_code == RoleCode.ADMIN
            for user in snapshot.users
        )

    @staticmethod
    def _validate_user_scope(
        snapshot: ReadSnapshot,
        role_code: RoleCode,
        raw_branch_ids: list[UUID],
        raw_region_ids: list[UUID],
    ) -> tuple[tuple[UUID, ...], tuple[UUID, ...]]:
        branch_ids = tuple(dict.fromkeys(raw_branch_ids))
        region_ids = tuple(dict.fromkeys(raw_region_ids))
        active_branches = {item.id for item in snapshot.branches if item.archived_at is None}
        active_regions = {item.id for item in snapshot.regions if item.archived_at is None}

        if any(bid not in active_branches for bid in branch_ids):
            raise ValidationDomainError(
                "INVALID_SCOPE",
                "Область доступа пользователя содержит несуществующее или архивное отделение.",
            )
        if any(rid not in active_regions for rid in region_ids):
            raise ValidationDomainError(
                "INVALID_SCOPE",
                "Область доступа пользователя содержит несуществующий регион.",
            )

        if role_code == RoleCode.EMPLOYEE:
            if not branch_ids or region_ids:
                raise ValidationDomainError(
                    "INVALID_SCOPE",
                    "Для сотрудника требуется непустой список branch_ids и пустой region_ids.",
                )
        elif role_code in (RoleCode.MAINTENANCE, RoleCode.REGIONAL_MANAGER):
            if not region_ids or branch_ids:
                raise ValidationDomainError(
                    "INVALID_SCOPE",
                    "Для региональной роли требуется непустой список region_ids "
                    "и пустой branch_ids.",
                )
        elif branch_ids or region_ids:
            raise ValidationDomainError(
                "INVALID_SCOPE",
                "Для глобальной роли списки branch_ids и region_ids должны быть пустыми.",
            )
        return branch_ids, region_ids
