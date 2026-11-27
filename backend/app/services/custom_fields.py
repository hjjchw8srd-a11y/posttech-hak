import re
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID, uuid4

from app.domain.access import (
    PermissionAction,
    authorize_branch_access,
    authorize_custom_value_write,
    authorize_role_action,
)
from app.domain.access_scope import AccessScope
from app.domain.common import (
    ConflictError,
    CustomFieldEntityType,
    CustomFieldRecord,
    CustomFieldValueRecord,
    CustomFieldValueType,
    NotFoundError,
    StaleVersionError,
    ValidationDomainError,
)
from app.domain.repository import UnitOfWork, UnitOfWorkTransaction
from app.schemas.branches import BranchDTO, EquipmentDTO, TaskDTO
from app.schemas.custom_fields import (
    CustomFieldCreateDTO,
    CustomFieldDTO,
    CustomFieldPatchDTO,
    CustomValueDTO,
    CustomValuesDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.catalogs import (
    ListPage,
    MutationOutcome,
    apply_search_sort_paginate,
    hash_request_payload,
    make_audit_record,
    make_idempotency_record,
)
from app.storage.codec import DECIMAL_PATTERN

ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")

CUSTOM_FIELD_SORT_WHITELIST = {
    "key": lambda item: item.key.lower(),
    "label": lambda item: item.label.lower(),
}


def normalize_custom_value(
    raw_value: str | bool | None,
    value_type: CustomFieldValueType,
    *,
    required: bool,
) -> str | bool | None:
    if raw_value is None:
        if required:
            raise ValidationDomainError(
                "REQUIRED_CUSTOM_FIELD",
                "Обязательное пользовательское поле не может быть пустым.",
            )
        return None

    if value_type == CustomFieldValueType.TEXT:
        if type(raw_value) is not str:
            raise ValidationDomainError(
                "INVALID_CUSTOM_VALUE",
                "Для текстового поля ожидается строка.",
            )
        trimmed = raw_value.strip()
        if not trimmed or len(trimmed) > 2000:
            raise ValidationDomainError(
                "INVALID_CUSTOM_VALUE",
                "Текстовое значение должно содержать от 1 до 2000 символов.",
            )
        return trimmed

    if value_type == CustomFieldValueType.BOOLEAN:
        if type(raw_value) is not bool:
            raise ValidationDomainError(
                "INVALID_CUSTOM_VALUE",
                "Для логического поля ожидается значение true или false.",
            )
        return raw_value

    if value_type == CustomFieldValueType.NUMBER:
        if type(raw_value) is not str:
            raise ValidationDomainError(
                "INVALID_CUSTOM_VALUE",
                "Для числового поля ожидается строка Decimal.",
            )
        trimmed = raw_value.strip()
        if not DECIMAL_PATTERN.match(trimmed):
            raise ValidationDomainError(
                "INVALID_CUSTOM_VALUE",
                "Некорректный формат числового значения Decimal.",
            )
        try:
            parsed = Decimal(trimmed)
        except InvalidOperation as exc:
            raise ValidationDomainError(
                "INVALID_CUSTOM_VALUE",
                "Некорректный формат числового значения Decimal.",
            ) from exc
        if not parsed.is_finite():
            raise ValidationDomainError(
                "INVALID_CUSTOM_VALUE",
                "Числовое значение должно быть конечным.",
            )
        return "0" if trimmed == "-0" else trimmed

    if type(raw_value) is not str:
        raise ValidationDomainError(
            "INVALID_CUSTOM_VALUE",
            "Для поля даты ожидается строка YYYY-MM-DD.",
        )
    trimmed = raw_value.strip()
    if not ISO_DATE_PATTERN.match(trimmed):
        raise ValidationDomainError(
            "INVALID_CUSTOM_VALUE",
            "Дата должна быть в формате YYYY-MM-DD.",
        )
    try:
        date.fromisoformat(trimmed)
    except ValueError as exc:
        raise ValidationDomainError(
            "INVALID_CUSTOM_VALUE",
            "Некорректная календарная дата.",
        ) from exc
    return trimmed


def apply_custom_values_in_tx(
    tx: UnitOfWorkTransaction,
    *,
    entity_type: CustomFieldEntityType,
    entity_id: UUID,
    values: list[CustomValueDTO],
    scope: AccessScope,
    now: datetime,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    seen_definitions: set[UUID] = set()
    for item in values:
        if item.definition_id in seen_definitions:
            raise ValidationDomainError(
                "DUPLICATE_FIELD_DEFINITION",
                "Повторяющийся definition_id в списке значений пользовательских полей.",
            )
        seen_definitions.add(item.definition_id)

    snap = tx.snapshot()
    defs_by_id = {defn.id: defn for defn in snap.custom_field_definitions}
    existing_by_def = {
        val.definition_id: val
        for val in snap.custom_field_values
        if val.entity_id == entity_id and val.archived_at is None
    }
    before_items: list[dict[str, Any]] = []
    after_items: list[dict[str, Any]] = []

    for item in values:
        defn = defs_by_id.get(item.definition_id)
        if defn is None:
            raise NotFoundError(
                "CUSTOM_FIELD_NOT_FOUND",
                "Определение пользовательского поля не найдено.",
            )
        if defn.entity_type != entity_type:
            raise ValidationDomainError(
                "INVALID_CUSTOM_FIELD_ENTITY_TYPE",
                "Пользовательское поле принадлежит другому типу объекта.",
            )
        if defn.archived_at is not None:
            raise ConflictError(
                "CUSTOM_FIELD_ARCHIVED",
                "Нельзя изменять значение архивного пользовательского поля.",
            )
        if not defn.active:
            raise ConflictError(
                "CUSTOM_FIELD_INACTIVE",
                "Нельзя изменять значение неактивного пользовательского поля.",
            )

        normalized = normalize_custom_value(
            item.value,
            defn.value_type,
            required=defn.required,
        )
        existing_val = existing_by_def.get(item.definition_id)
        before_items.append(
            {
                "definition_id": str(item.definition_id),
                "value": existing_val.value if existing_val is not None else None,
            }
        )
        after_items.append(
            {
                "definition_id": str(item.definition_id),
                "value": normalized,
            }
        )

        if normalized is None:
            if existing_val is not None:
                tx.custom_field_values.archive(
                    existing_val.id,
                    scope,
                    expected_version=existing_val.version,
                    archived_at=now,
                )
        elif existing_val is not None:
            tx.custom_field_values.update(
                replace(existing_val, value=normalized, updated_at=now),
                scope,
                expected_version=existing_val.version,
            )
        else:
            tx.custom_field_values.add(
                CustomFieldValueRecord(
                    id=uuid4(),
                    version=1,
                    created_at=now,
                    updated_at=now,
                    archived_at=None,
                    definition_id=item.definition_id,
                    entity_id=entity_id,
                    value=normalized,
                ),
                scope,
            )

    return before_items, after_items


def assert_required_custom_fields_present(
    tx: UnitOfWorkTransaction,
    *,
    entity_type: CustomFieldEntityType,
    entity_id: UUID,
) -> None:
    snap = tx.snapshot()
    present_values = {
        val.definition_id: val.value
        for val in snap.custom_field_values
        if val.entity_id == entity_id and val.archived_at is None
    }
    for defn in snap.custom_field_definitions:
        if (
            defn.archived_at is None
            and defn.active
            and defn.entity_type == entity_type
            and defn.required
            and present_values.get(defn.id) is None
        ):
            raise ValidationDomainError(
                "REQUIRED_CUSTOM_FIELD_MISSING",
                f"Не заполнено обязательное пользовательское поле: {defn.label}.",
            )


class CustomFieldsService:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def list_definitions(
        self,
        auth: AuthenticatedContext,
        *,
        entity_type: CustomFieldEntityType | None,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
    ) -> ListPage[CustomFieldDTO]:
        authorize_role_action(auth.scope, PermissionAction.CUSTOM_FIELD_DEF_READ)
        snapshot = auth.snapshot
        items = [
            defn
            for defn in snapshot.custom_field_definitions
            if defn.archived_at is None
            and (entity_type is None or defn.entity_type == entity_type)
        ]
        return apply_search_sort_paginate(
            items,
            q=q,
            search_values_fn=lambda defn: (defn.key, defn.label),
            sort=sort,
            sort_whitelist=CUSTOM_FIELD_SORT_WHITELIST,
            default_sort="key",
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
            to_dto=CustomFieldDTO.from_record,
        )

    def get_definition(
        self,
        auth: AuthenticatedContext,
        definition_id: UUID,
    ) -> CustomFieldDTO:
        authorize_role_action(auth.scope, PermissionAction.CUSTOM_FIELD_DEF_READ)
        defn = next(
            (
                item
                for item in auth.snapshot.custom_field_definitions
                if item.id == definition_id and item.archived_at is None
            ),
            None,
        )
        if defn is None:
            raise NotFoundError("NOT_FOUND", "Определение пользовательского поля не найдено.")
        return CustomFieldDTO.from_record(defn)

    def create_definition(
        self,
        auth: AuthenticatedContext,
        payload: CustomFieldCreateDTO,
        *,
        idempotency_key: UUID,
        route: str,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[CustomFieldDTO]:
        authorize_role_action(auth.scope, PermissionAction.CUSTOM_FIELD_DEF_WRITE)
        request_hash = hash_request_payload(payload.model_dump(mode="json"))

        with self._uow.transaction() as tx:
            existing_idemp = tx.find_or_check_idempotency(
                auth.user.id, route, str(idempotency_key), request_hash
            )
            if existing_idemp is not None:
                dto = CustomFieldDTO.model_validate(dict(existing_idemp.response))
                return MutationOutcome(dto=dto, version=dto.version, replayed=True)

            snap = tx.snapshot()
            if any(
                item.archived_at is None
                and item.entity_type == payload.entity_type
                and item.key == payload.key
                for item in snap.custom_field_definitions
            ):
                raise ConflictError(
                    "DUPLICATE_FIELD_KEY",
                    "Ключ поля уже существует для выбранного типа сущности.",
                )

            record = CustomFieldRecord(
                id=uuid4(),
                version=1,
                created_at=now,
                updated_at=now,
                archived_at=None,
                entity_type=payload.entity_type,
                key=payload.key,
                label=payload.label,
                value_type=payload.value_type,
                required=payload.required,
                active=payload.active,
            )
            tx.custom_field_definitions.add(record, auth.scope)
            dto = CustomFieldDTO.from_record(record)
            serialized = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="custom_field.create",
                    entity_type="custom_field",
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

    def update_definition(
        self,
        auth: AuthenticatedContext,
        definition_id: UUID,
        payload: CustomFieldPatchDTO,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[CustomFieldDTO]:
        authorize_role_action(auth.scope, PermissionAction.CUSTOM_FIELD_DEF_WRITE)

        with self._uow.transaction() as tx:
            existing = tx.custom_field_definitions.get(
                definition_id, auth.scope, include_archived=False
            )
            if existing is None:
                raise NotFoundError("NOT_FOUND", "Определение пользовательского поля не найдено.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия определения поля устарела.")

            snap = tx.snapshot()
            updates = {
                field_name: getattr(payload, field_name)
                for field_name in payload.model_fields_set
            }
            new_entity_type = updates.get("entity_type", existing.entity_type)
            new_value_type = updates.get("value_type", existing.value_type)
            new_key = updates.get("key", existing.key)

            has_values = any(
                val.definition_id == definition_id for val in snap.custom_field_values
            )
            if has_values and (
                new_value_type != existing.value_type or new_entity_type != existing.entity_type
            ):
                raise ConflictError(
                    "CUSTOM_FIELD_IN_USE",
                    "Нельзя менять тип значения или сущность поля "
                    "при наличии сохранённых значений.",
                )

            if any(
                item.id != definition_id
                and item.archived_at is None
                and item.entity_type == new_entity_type
                and item.key == new_key
                for item in snap.custom_field_definitions
            ):
                raise ConflictError(
                    "DUPLICATE_FIELD_KEY",
                    "Ключ поля уже существует для выбранного типа сущности.",
                )

            before_dict = CustomFieldDTO.from_record(existing).model_dump(mode="json")
            candidate = replace(existing, **updates, updated_at=now)
            updated = tx.custom_field_definitions.update(
                candidate, auth.scope, expected_version=expected_version
            )
            dto = CustomFieldDTO.from_record(updated)
            after_dict = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="custom_field.update",
                    entity_type="custom_field",
                    entity_id=updated.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()
            return MutationOutcome(dto=dto, version=updated.version)

    def archive_definition(
        self,
        auth: AuthenticatedContext,
        definition_id: UUID,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> None:
        authorize_role_action(auth.scope, PermissionAction.CUSTOM_FIELD_DEF_WRITE)

        with self._uow.transaction() as tx:
            existing = tx.custom_field_definitions.get(
                definition_id, auth.scope, include_archived=True
            )
            if existing is None:
                raise NotFoundError("NOT_FOUND", "Определение пользовательского поля не найдено.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия определения поля устарела.")
            before_dict = CustomFieldDTO.from_record(existing).model_dump(mode="json")
            archived = tx.custom_field_definitions.archive(
                definition_id,
                auth.scope,
                expected_version=expected_version,
                archived_at=now,
            )
            after_dict = CustomFieldDTO.from_record(archived).model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="custom_field.archive",
                    entity_type="custom_field",
                    entity_id=archived.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()

    def get_entity_custom_values(
        self,
        auth: AuthenticatedContext,
        entity_type: CustomFieldEntityType,
        entity_id: UUID,
    ) -> CustomValuesDTO:
        authorize_role_action(auth.scope, PermissionAction.CUSTOM_VALUE_READ)
        snapshot = auth.snapshot
        branch_id = self._resolve_entity_branch_id(snapshot, entity_type, entity_id)
        if branch_id is None:
            raise NotFoundError("NOT_FOUND", "Объект не найден или недоступен.")
        authorize_branch_access(auth.scope, branch_id)

        live_defs = {
            defn.id
            for defn in snapshot.custom_field_definitions
            if defn.archived_at is None and defn.entity_type == entity_type
        }
        values = [
            CustomValueDTO(definition_id=val.definition_id, value=val.value)
            for val in snapshot.custom_field_values
            if val.entity_id == entity_id
            and val.archived_at is None
            and val.value is not None
            and val.definition_id in live_defs
        ]
        return CustomValuesDTO(values=values)

    def put_entity_custom_values(
        self,
        auth: AuthenticatedContext,
        entity_type: CustomFieldEntityType,
        entity_id: UUID,
        payload: CustomValuesDTO,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[BranchDTO | EquipmentDTO | TaskDTO]:
        authorize_role_action(auth.scope, PermissionAction.CUSTOM_VALUE_WRITE)
        if (
            auth.scope.role_code.value == "maintenance"
            and entity_type == CustomFieldEntityType.BRANCH
        ):
            authorize_custom_value_write(auth.scope, entity_type, entity_id)

        with self._uow.transaction() as tx:
            snap = tx.snapshot()
            branch_id = self._resolve_entity_branch_id(snap, entity_type, entity_id)
            if branch_id is None:
                raise NotFoundError("NOT_FOUND", "Объект не найден или недоступен.")
            authorize_custom_value_write(auth.scope, entity_type, branch_id)

            repo, dto_cls = self._repo_and_dto(tx, entity_type)
            existing = repo.get(entity_id, auth.scope, include_archived=False)
            if existing is None:
                raise NotFoundError("NOT_FOUND", "Объект не найден или недоступен.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия объекта устарела.")

            before_vals, after_vals = apply_custom_values_in_tx(
                tx,
                entity_type=entity_type,
                entity_id=entity_id,
                values=payload.values,
                scope=auth.scope,
                now=now,
            )
            updated = repo.update(
                replace(existing, updated_at=now),
                auth.scope,
                expected_version=expected_version,
            )
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action=f"{entity_type.value}.custom_values.update",
                    entity_type=entity_type.value,
                    entity_id=entity_id,
                    before={"values": before_vals},
                    after={"values": after_vals},
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()
            dto = dto_cls.from_record(updated)
            return MutationOutcome(dto=dto, version=updated.version)

    @staticmethod
    def _resolve_entity_branch_id(
        snapshot: Any,
        entity_type: CustomFieldEntityType,
        entity_id: UUID,
    ) -> UUID | None:
        if entity_type == CustomFieldEntityType.BRANCH:
            branch = next(
                (
                    item
                    for item in snapshot.branches
                    if item.id == entity_id and item.archived_at is None
                ),
                None,
            )
            return branch.id if branch is not None else None
        if entity_type == CustomFieldEntityType.EQUIPMENT:
            eq = next(
                (
                    item
                    for item in snapshot.equipment
                    if item.id == entity_id and item.archived_at is None
                ),
                None,
            )
            return eq.branch_id if eq is not None else None
        task = next(
            (
                item
                for item in snapshot.maintenance_tasks
                if item.id == entity_id and item.archived_at is None
            ),
            None,
        )
        return task.branch_id if task is not None else None

    @staticmethod
    def _repo_and_dto(
        tx: UnitOfWorkTransaction,
        entity_type: CustomFieldEntityType,
    ) -> tuple[Any, type[BranchDTO | EquipmentDTO | TaskDTO]]:
        if entity_type == CustomFieldEntityType.BRANCH:
            return tx.branches, BranchDTO
        if entity_type == CustomFieldEntityType.EQUIPMENT:
            return tx.equipment, EquipmentDTO
        return tx.maintenance_tasks, TaskDTO
