from dataclasses import replace
from datetime import datetime
from uuid import UUID, uuid4

from app.domain.access import (
    PermissionAction,
    authorize_role_action,
    invalidate_user_sessions_and_previews,
)
from app.domain.access_scope import AccessScope
from app.domain.common import (
    ForbiddenError,
    NotFoundError,
    ReadSnapshot,
    RoleCode,
    StaleVersionError,
    UserRecord,
    ValidationDomainError,
)
from app.domain.repository import UnitOfWork
from app.repositories import allow_user
from app.schemas.auth import UserDTO
from app.schemas.users import AuditDTO, RoleDTO, UserCreateDTO, UserCredentialsDTO, UserPatchDTO
from app.services.auth import AuthenticatedContext
from app.services.catalogs import (
    ListPage,
    MutationOutcome,
    apply_search_sort_paginate,
    hash_request_payload,
    make_audit_record,
    make_idempotency_record,
)
from app.services.passwords import ensure_unique_login, hash_password, verify_password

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
        items = [
            user
            for user in snapshot.users
            if user.archived_at is None and allow_user(user, auth.scope)
        ]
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
                if item.id == user_id and item.archived_at is None and allow_user(item, auth.scope)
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
        request_hash = hash_request_payload(
            payload.model_dump(mode="json", exclude={"temporary_password"})
        )

        with self._uow.transaction() as tx:
            existing_idemp = tx.find_or_check_idempotency(
                auth.user.id, route, str(idempotency_key), request_hash
            )
            if existing_idemp is not None:
                dto = UserDTO.model_validate(dict(existing_idemp.response))
                if tx.users.get(dto.id, auth.scope, include_archived=True) is None:
                    raise NotFoundError("NOT_FOUND", "Пользователь не найден.")
                return MutationOutcome(dto=dto, version=dto.version, replayed=True)

            snap = tx.snapshot()
            ensure_unique_login(snap, payload.login)
            branch_ids, region_ids = self._validate_user_scope(
                snap,
                auth.scope,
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
                login=payload.login,
                password_hash=hash_password(payload.temporary_password.get_secret_value()),
                must_change_password=True,
                network_id=auth.scope.network_id
                if payload.role_code == RoleCode.ENGINEER
                else None,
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

    def reset_credentials(
        self,
        auth: AuthenticatedContext,
        user_id: UUID,
        payload: UserCredentialsDTO,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> UserDTO:
        authorize_role_action(auth.scope, PermissionAction.USER_ADMIN_WRITE)
        with self._uow.transaction() as tx:
            existing = tx.users.get(user_id, auth.scope, include_archived=False)
            if existing is None:
                raise NotFoundError("NOT_FOUND", "Пользователь не найден.")
            if existing.role_code not in (RoleCode.EMPLOYEE, RoleCode.ENGINEER):
                raise ForbiddenError("FORBIDDEN", "Владелец управляет сотрудниками и инженерами.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия пользователя устарела.")
            if existing.login is not None and existing.login != payload.login:
                raise ValidationDomainError("LOGIN_IMMUTABLE", "Укажите действующий логин.")
            temporary = payload.temporary_password.get_secret_value()
            if existing.password_hash and verify_password(temporary, existing.password_hash):
                raise ValidationDomainError("PASSWORD_UNCHANGED", "Укажите новый временный пароль.")
            ensure_unique_login(tx.snapshot(), payload.login, user_id)
            updated = tx.users.update(
                replace(
                    existing, login=payload.login, must_change_password=True,
                    password_hash=hash_password(temporary),
                    updated_at=now,
                ),
                auth.scope,
                expected_version=expected_version,
            )
            invalidate_user_sessions_and_previews(tx, user_id, now)
            dto = UserDTO.from_record(updated)
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id, action="user.credentials.reset", entity_type="user",
                    entity_id=user_id, request_id=request_id, now=now,
                    before=UserDTO.from_record(existing).model_dump(mode="json"),
                    after=dto.model_dump(mode="json"),
                )
            )
            tx.commit()
        return dto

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

            if existing.role_code not in (RoleCode.EMPLOYEE, RoleCode.ENGINEER):
                raise ForbiddenError("FORBIDDEN", "Владелец управляет профилями сотрудников.")

            new_branch_ids, new_region_ids = self._validate_user_scope(
                snap, auth.scope, new_role, raw_branches, raw_regions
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
                network_id=auth.scope.network_id if new_role == RoleCode.ENGINEER else None,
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
            if existing.role_code not in (RoleCode.EMPLOYEE, RoleCode.ENGINEER):
                raise ForbiddenError("FORBIDDEN", "Владелец управляет профилями сотрудников.")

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
        items = [
            role
            for role in snapshot.roles
            if role.archived_at is None and isinstance(role.code, RoleCode)
        ]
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
    def _validate_user_scope(
        snapshot: ReadSnapshot,
        scope: AccessScope,
        role_code: RoleCode,
        raw_branch_ids: list[UUID],
        raw_region_ids: list[UUID],
    ) -> tuple[tuple[UUID, ...], tuple[UUID, ...]]:
        if role_code not in (RoleCode.EMPLOYEE, RoleCode.ENGINEER):
            raise ForbiddenError(
                "FORBIDDEN", "Владелец управляет профилями сотрудников и инженеров."
            )
        if (
            raw_region_ids
            or not raw_branch_ids
            or (role_code == RoleCode.EMPLOYEE and len(raw_branch_ids) != 1)
        ):
            raise ValidationDomainError("INVALID_SCOPE", "Выберите отделения согласно роли.")
        branch_ids = tuple(dict.fromkeys(raw_branch_ids))
        allowed = {
            item.id
            for item in snapshot.branches
            if item.network_id == scope.network_id and item.archived_at is None
        }
        if scope.network_id is None or not allowed.issuperset(branch_ids):
            raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")
        return branch_ids, ()
