import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.domain.access import PermissionAction, authorize_role_action
from app.domain.common import (
    AuditRecord,
    BranchTypeRecord,
    ConflictError,
    ContractorRecord,
    EquipmentTypeRecord,
    IdempotencyRecord,
    MaintenanceTypeRecord,
    NotFoundError,
    ReadSnapshot,
    ResourceTypeRecord,
    StaleVersionError,
    ValidationDomainError,
)
from app.domain.repository import Repository, UnitOfWork, UnitOfWorkTransaction
from app.domain.service_costs import WORK_SERVICES_CODE, WORK_SERVICES_ID
from app.schemas.catalogs import (
    BranchTypeCreateDTO,
    BranchTypeDTO,
    BranchTypePatchDTO,
    ContractorCreateDTO,
    ContractorDTO,
    ContractorPatchDTO,
    EquipmentTypeCreateDTO,
    EquipmentTypeDTO,
    EquipmentTypePatchDTO,
    MaintenanceTypeCreateDTO,
    MaintenanceTypeDTO,
    MaintenanceTypePatchDTO,
    ResourceTypeCreateDTO,
    ResourceTypeDTO,
    ResourceTypePatchDTO,
)
from app.services.auth import AuthenticatedContext

IDEMPOTENCY_TTL = timedelta(hours=24)


@dataclass(frozen=True)
class ListPage[DtoT]:
    items: list[DtoT]
    total: int
    limit: int
    offset: int
    revision: int


@dataclass(frozen=True)
class MutationOutcome[DtoT]:
    dto: DtoT
    version: int
    replayed: bool = False


def hash_request_payload(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def make_idempotency_record(
    *,
    principal_id: UUID,
    route: str,
    key: UUID,
    request_hash: str,
    status_code: int,
    response: dict[str, Any],
    now: datetime,
) -> IdempotencyRecord:
    return IdempotencyRecord(
        id=uuid4(),
        version=1,
        created_at=now,
        updated_at=now,
        archived_at=None,
        principal_id=principal_id,
        route=route,
        key=str(key),
        request_hash=request_hash,
        status_code=status_code,
        response=response,
        expires_at=now + IDEMPOTENCY_TTL,
    )


def make_audit_record(
    *,
    actor_id: UUID,
    action: str,
    entity_type: str,
    entity_id: UUID,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    request_id: UUID,
    now: datetime,
) -> AuditRecord:
    return AuditRecord(
        id=uuid4(),
        version=1,
        created_at=now,
        updated_at=now,
        archived_at=None,
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before=before,
        after=after,
        request_id=request_id,
        timestamp=now,
    )


def parse_sort_terms(
    sort: str | None,
    whitelist: dict[str, Callable[[Any], Any]],
    default_field: str,
) -> list[tuple[Callable[[Any], Any], bool]]:
    if sort is None:
        return [(whitelist[default_field], False)]
    stripped = sort.strip()
    if not stripped:
        raise ValidationDomainError("INVALID_SORT", "Параметр sort не должен быть пустым.")
    terms: list[tuple[Callable[[Any], Any], bool]] = []
    for raw_part in stripped.split(","):
        part = raw_part.strip()
        if not part:
            raise ValidationDomainError("INVALID_SORT", "Некорректный синтаксис параметра sort.")
        descending = part.startswith("-")
        field_name = part[1:] if descending else part
        key_fn = whitelist.get(field_name)
        if key_fn is None:
            raise ValidationDomainError(
                "INVALID_SORT",
                f"Недопустимое поле сортировки: {field_name}.",
            )
        terms.append((key_fn, descending))
    return terms


def apply_search_sort_paginate[RecordT, DtoT](
    records: list[RecordT],
    *,
    q: str | None,
    search_values_fn: Callable[[RecordT], tuple[str | None, ...]],
    sort: str | None,
    sort_whitelist: dict[str, Callable[[RecordT], Any]],
    default_sort: str,
    limit: int,
    offset: int,
    revision: int,
    to_dto: Callable[[RecordT], DtoT],
) -> ListPage[DtoT]:
    filtered = list(records)
    if q is not None:
        needle = q.strip().lower()
        if needle:
            filtered = [
                item
                for item in filtered
                if any(needle in (val or "").lower() for val in search_values_fn(item))
            ]

    sort_terms = parse_sort_terms(sort, sort_whitelist, default_sort)
    filtered.sort(key=lambda item: str(item.id))
    for key_fn, descending in reversed(sort_terms):
        filtered.sort(key=key_fn, reverse=descending)

    total = len(filtered)
    sliced = filtered[offset : offset + limit]
    return ListPage(
        items=[to_dto(item) for item in sliced],
        total=total,
        limit=limit,
        offset=offset,
        revision=revision,
    )


@dataclass(frozen=True)
class CatalogSpec[RecordT, DtoT]:
    collection_attr: str
    entity_type: str
    dto_cls: type[DtoT]
    has_code: bool
    sort_whitelist: dict[str, Callable[[RecordT], Any]]
    default_sort: str
    search_fields: Callable[[RecordT], tuple[str | None, ...]]

    def repo(self, tx: UnitOfWorkTransaction) -> Repository[RecordT]:
        return getattr(tx, self.collection_attr)

    def collection(self, snapshot: ReadSnapshot) -> tuple[RecordT, ...]:
        return getattr(snapshot, self.collection_attr)


CATALOG_SPECS: dict[str, CatalogSpec[Any, Any]] = {
    "branch_types": CatalogSpec(
        collection_attr="branch_types",
        entity_type="branch_type",
        dto_cls=BranchTypeDTO,
        has_code=True,
        sort_whitelist={
            "code": lambda item: item.code.lower(),
            "name": lambda item: item.name.lower(),
        },
        default_sort="code",
        search_fields=lambda item: (item.code, item.name),
    ),
    "equipment_types": CatalogSpec(
        collection_attr="equipment_types",
        entity_type="equipment_type",
        dto_cls=EquipmentTypeDTO,
        has_code=True,
        sort_whitelist={
            "code": lambda item: item.code.lower(),
            "name": lambda item: item.name.lower(),
        },
        default_sort="code",
        search_fields=lambda item: (item.code, item.name),
    ),
    "resource_types": CatalogSpec(
        collection_attr="resource_types",
        entity_type="resource_type",
        dto_cls=ResourceTypeDTO,
        has_code=True,
        sort_whitelist={
            "code": lambda item: item.code.lower(),
            "name": lambda item: item.name.lower(),
        },
        default_sort="code",
        search_fields=lambda item: (item.code, item.name, item.unit_label),
    ),
    "maintenance_types": CatalogSpec(
        collection_attr="maintenance_types",
        entity_type="maintenance_type",
        dto_cls=MaintenanceTypeDTO,
        has_code=True,
        sort_whitelist={
            "code": lambda item: item.code.lower(),
            "name": lambda item: item.name.lower(),
        },
        default_sort="code",
        search_fields=lambda item: (item.code, item.name),
    ),
    "contractors": CatalogSpec(
        collection_attr="contractors",
        entity_type="contractor",
        dto_cls=ContractorDTO,
        has_code=False,
        sort_whitelist={"name": lambda item: item.name.lower()},
        default_sort="name",
        search_fields=lambda item: (item.name, item.contact_label),
    ),
}


class CatalogsService:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def list_catalog(
        self,
        auth: AuthenticatedContext,
        catalog_key: str,
        *,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
    ) -> ListPage[Any]:
        authorize_role_action(auth.scope, PermissionAction.CATALOG_READ)
        spec = CATALOG_SPECS[catalog_key]
        snapshot = auth.snapshot
        items = [item for item in spec.collection(snapshot) if item.archived_at is None]
        return apply_search_sort_paginate(
            items,
            q=q,
            search_values_fn=spec.search_fields,
            sort=sort,
            sort_whitelist=spec.sort_whitelist,
            default_sort=spec.default_sort,
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
            to_dto=spec.dto_cls.from_record,
        )

    def get_catalog_item(
        self,
        auth: AuthenticatedContext,
        catalog_key: str,
        item_id: UUID,
    ) -> Any:
        authorize_role_action(auth.scope, PermissionAction.CATALOG_READ)
        spec = CATALOG_SPECS[catalog_key]
        record = next(
            (
                item
                for item in spec.collection(auth.snapshot)
                if item.id == item_id and item.archived_at is None
            ),
            None,
        )
        if record is None:
            raise NotFoundError("NOT_FOUND", "Элемент справочника не найден.")
        return spec.dto_cls.from_record(record)

    def create_catalog_item(
        self,
        auth: AuthenticatedContext,
        catalog_key: str,
        payload: (
            BranchTypeCreateDTO
            | EquipmentTypeCreateDTO
            | ResourceTypeCreateDTO
            | MaintenanceTypeCreateDTO
            | ContractorCreateDTO
        ),
        *,
        idempotency_key: UUID,
        route: str,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[Any]:
        authorize_role_action(auth.scope, PermissionAction.CATALOG_WRITE)
        spec = CATALOG_SPECS[catalog_key]
        request_hash = hash_request_payload(payload.model_dump(mode="json"))
        if catalog_key == "resource_types" and payload.code == WORK_SERVICES_CODE:
            raise ConflictError(
                "RESERVED_RESOURCE", "Категория расходов на работы создаётся автоматически."
            )

        with self._uow.transaction() as tx:
            existing_idemp = tx.find_or_check_idempotency(
                auth.user.id, route, str(idempotency_key), request_hash
            )
            if existing_idemp is not None:
                dto = spec.dto_cls.model_validate(dict(existing_idemp.response))
                return MutationOutcome(dto=dto, version=dto.version, replayed=True)

            snap = tx.snapshot()
            if spec.has_code:
                code = payload.code
                if any(item.code == code for item in spec.collection(snap)):
                    raise ConflictError(
                        "DUPLICATE_CODE",
                        "Элемент справочника с таким кодом уже существует.",
                    )

            record = self._build_new_record(catalog_key, payload, now)
            spec.repo(tx).add(record, auth.scope)
            dto = spec.dto_cls.from_record(record)
            serialized = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action=f"catalog.{spec.entity_type}.create",
                    entity_type=spec.entity_type,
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

    def update_catalog_item(
        self,
        auth: AuthenticatedContext,
        catalog_key: str,
        item_id: UUID,
        payload: (
            BranchTypePatchDTO
            | EquipmentTypePatchDTO
            | ResourceTypePatchDTO
            | MaintenanceTypePatchDTO
            | ContractorPatchDTO
        ),
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[Any]:
        authorize_role_action(auth.scope, PermissionAction.CATALOG_WRITE)
        spec = CATALOG_SPECS[catalog_key]
        if catalog_key == "resource_types" and (
            item_id == WORK_SERVICES_ID or getattr(payload, "code", None) == WORK_SERVICES_CODE
        ):
            raise ConflictError(
                "RESERVED_RESOURCE",
                "Системная категория расходов на работы недоступна для изменения.",
            )

        with self._uow.transaction() as tx:
            repo = spec.repo(tx)
            existing = repo.get(item_id, auth.scope, include_archived=False)
            if existing is None:
                raise NotFoundError("NOT_FOUND", "Элемент справочника не найден.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия элемента справочника устарела.")

            snap = tx.snapshot()
            updates = {
                field_name: getattr(payload, field_name) for field_name in payload.model_fields_set
            }
            if spec.has_code and "code" in updates:
                new_code = updates["code"]
                if any(
                    item.id != item_id and item.code == new_code for item in spec.collection(snap)
                ):
                    raise ConflictError(
                        "DUPLICATE_CODE",
                        "Элемент справочника с таким кодом уже существует.",
                    )

            if catalog_key == "resource_types":
                unit_changed = "unit" in updates and updates["unit"] != existing.unit
                kind_changed = (
                    "analytic_kind" in updates
                    and updates["analytic_kind"] != existing.analytic_kind
                )
                if (unit_changed or kind_changed) and self._is_resource_type_used(snap, item_id):
                    raise ConflictError(
                        "RESOURCE_TYPE_IN_USE",
                        "Нельзя изменить единицу измерения или тип используемого ресурса.",
                    )

            before_dict = spec.dto_cls.from_record(existing).model_dump(mode="json")
            candidate = replace(existing, **updates, updated_at=now)
            updated = repo.update(candidate, auth.scope, expected_version=expected_version)
            dto = spec.dto_cls.from_record(updated)
            after_dict = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action=f"catalog.{spec.entity_type}.update",
                    entity_type=spec.entity_type,
                    entity_id=updated.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()
            return MutationOutcome(dto=dto, version=updated.version)

    def archive_catalog_item(
        self,
        auth: AuthenticatedContext,
        catalog_key: str,
        item_id: UUID,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> None:
        authorize_role_action(auth.scope, PermissionAction.CATALOG_WRITE)
        spec = CATALOG_SPECS[catalog_key]
        if catalog_key == "resource_types" and item_id == WORK_SERVICES_ID:
            raise ConflictError(
                "RESERVED_RESOURCE", "Нельзя удалить категорию подтверждённых расходов на работы."
            )

        with self._uow.transaction() as tx:
            repo = spec.repo(tx)
            existing = repo.get(item_id, auth.scope, include_archived=True)
            if existing is None:
                raise NotFoundError("NOT_FOUND", "Элемент справочника не найден.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия элемента справочника устарела.")
            before_dict = spec.dto_cls.from_record(existing).model_dump(mode="json")
            archived = repo.archive(
                item_id,
                auth.scope,
                expected_version=expected_version,
                archived_at=now,
            )
            after_dict = spec.dto_cls.from_record(archived).model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action=f"catalog.{spec.entity_type}.archive",
                    entity_type=spec.entity_type,
                    entity_id=archived.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()

    @staticmethod
    def _is_resource_type_used(snapshot: ReadSnapshot, resource_type_id: UUID) -> bool:
        return any(m.resource_type_id == resource_type_id for m in snapshot.meters) or any(
            t.resource_type_id == resource_type_id for t in snapshot.tariffs
        )

    @staticmethod
    def _build_new_record(catalog_key: str, payload: Any, now: datetime) -> Any:
        record_id = uuid4()
        base = {
            "id": record_id,
            "version": 1,
            "created_at": now,
            "updated_at": now,
            "archived_at": None,
        }
        if catalog_key == "branch_types":
            return BranchTypeRecord(
                **base, code=payload.code, name=payload.name, active=payload.active
            )
        if catalog_key == "equipment_types":
            return EquipmentTypeRecord(
                **base, code=payload.code, name=payload.name, active=payload.active
            )
        if catalog_key == "resource_types":
            return ResourceTypeRecord(
                **base,
                code=payload.code,
                name=payload.name,
                unit=payload.unit,
                unit_label=payload.unit_label,
                analytic_kind=payload.analytic_kind,
                active=payload.active,
            )
        if catalog_key == "maintenance_types":
            return MaintenanceTypeRecord(
                **base,
                code=payload.code,
                name=payload.name,
                active=payload.active,
                default_interval_days=payload.default_interval_days,
            )
        return ContractorRecord(
            **base,
            name=payload.name,
            contact_label=payload.contact_label,
        )
