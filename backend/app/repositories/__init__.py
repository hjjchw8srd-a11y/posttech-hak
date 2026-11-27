from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any
from uuid import UUID

from app.domain.access_scope import AccessScope
from app.domain.common import (
    AuditRecord,
    BranchRecord,
    BranchTypeRecord,
    ConflictError,
    ContractorRecord,
    CustomFieldRecord,
    CustomFieldValueRecord,
    EquipmentRecord,
    EquipmentTypeRecord,
    IdempotencyRecord,
    ImportPreviewRecord,
    MaintenanceLogRecord,
    MaintenanceTypeRecord,
    MediaRecord,
    MeterRecord,
    NotFoundError,
    NotificationRecord,
    ReadingRecord,
    ReadSnapshot,
    RegionRecord,
    ResourceTypeRecord,
    RoleCode,
    RoleRecord,
    SessionRecord,
    SettlementRecord,
    StaleVersionError,
    TariffRecord,
    TaskRecord,
    UserRecord,
    ValidationDomainError,
    VisitorRecord,
)
from app.domain.forecasts import ForecastBatch, MlDemoDataset
from app.domain.repository import Repository
from app.storage.forecast_codec import source_meter_branches

ScopePredicate = Callable[[Any, AccessScope, "MutableSnapshotState"], bool]


@dataclass
class MutableSnapshotState:
    schema_version: int
    revision: int
    seed_version: int
    methodology_version: str
    generated_at: datetime
    is_demo: bool
    roles: list[RoleRecord]
    users: list[UserRecord]
    regions: list[RegionRecord]
    settlements: list[SettlementRecord]
    branch_types: list[BranchTypeRecord]
    equipment_types: list[EquipmentTypeRecord]
    resource_types: list[ResourceTypeRecord]
    maintenance_types: list[MaintenanceTypeRecord]
    contractors: list[ContractorRecord]
    branches: list[BranchRecord]
    equipment: list[EquipmentRecord]
    meters: list[MeterRecord]
    meter_readings: list[ReadingRecord]
    tariffs: list[TariffRecord]
    visitor_statistics: list[VisitorRecord]
    maintenance_tasks: list[TaskRecord]
    maintenance_logs: list[MaintenanceLogRecord]
    custom_field_definitions: list[CustomFieldRecord]
    custom_field_values: list[CustomFieldValueRecord]
    notifications: list[NotificationRecord]
    audit_logs: list[AuditRecord]
    sessions: list[SessionRecord]
    import_previews: list[ImportPreviewRecord]
    idempotency_records: list[IdempotencyRecord]
    media: list[MediaRecord]
    ml_dataset: MlDemoDataset | None = None
    forecast_batches: tuple[ForecastBatch, ...] = ()
    dirty: bool = field(default=False)
    closed: bool = field(default=False)

    def assert_open(self) -> None:
        if self.closed:
            raise ConflictError(
                "TRANSACTION_CLOSED",
                "Транзакция уже завершена или закрыта; откройте новую транзакцию.",
            )

    @classmethod
    def from_snapshot(cls, snapshot: ReadSnapshot) -> "MutableSnapshotState":
        return cls(
            schema_version=snapshot.schema_version,
            revision=snapshot.revision,
            seed_version=snapshot.seed_version,
            methodology_version=snapshot.methodology_version,
            generated_at=snapshot.generated_at,
            is_demo=snapshot.is_demo,
            roles=list(snapshot.roles),
            users=list(snapshot.users),
            regions=list(snapshot.regions),
            settlements=list(snapshot.settlements),
            branch_types=list(snapshot.branch_types),
            equipment_types=list(snapshot.equipment_types),
            resource_types=list(snapshot.resource_types),
            maintenance_types=list(snapshot.maintenance_types),
            contractors=list(snapshot.contractors),
            branches=list(snapshot.branches),
            equipment=list(snapshot.equipment),
            meters=list(snapshot.meters),
            meter_readings=list(snapshot.meter_readings),
            tariffs=list(snapshot.tariffs),
            visitor_statistics=list(snapshot.visitor_statistics),
            maintenance_tasks=list(snapshot.maintenance_tasks),
            maintenance_logs=list(snapshot.maintenance_logs),
            custom_field_definitions=list(snapshot.custom_field_definitions),
            custom_field_values=list(snapshot.custom_field_values),
            notifications=list(snapshot.notifications),
            audit_logs=list(snapshot.audit_logs),
            sessions=list(snapshot.sessions),
            import_previews=list(snapshot.import_previews),
            idempotency_records=list(snapshot.idempotency_records),
            media=list(snapshot.media),
            ml_dataset=snapshot.ml_dataset,
            forecast_batches=snapshot.forecast_batches,
        )

    def to_snapshot(self, revision_override: int | None = None) -> ReadSnapshot:
        return ReadSnapshot(
            schema_version=self.schema_version,
            revision=self.revision if revision_override is None else revision_override,
            seed_version=self.seed_version,
            methodology_version=self.methodology_version,
            generated_at=self.generated_at,
            is_demo=self.is_demo,
            roles=tuple(self.roles),
            users=tuple(self.users),
            regions=tuple(self.regions),
            settlements=tuple(self.settlements),
            branch_types=tuple(self.branch_types),
            equipment_types=tuple(self.equipment_types),
            resource_types=tuple(self.resource_types),
            maintenance_types=tuple(self.maintenance_types),
            contractors=tuple(self.contractors),
            branches=tuple(self.branches),
            equipment=tuple(self.equipment),
            meters=tuple(self.meters),
            meter_readings=tuple(self.meter_readings),
            tariffs=tuple(self.tariffs),
            visitor_statistics=tuple(self.visitor_statistics),
            maintenance_tasks=tuple(self.maintenance_tasks),
            maintenance_logs=tuple(self.maintenance_logs),
            custom_field_definitions=tuple(self.custom_field_definitions),
            custom_field_values=tuple(self.custom_field_values),
            notifications=tuple(self.notifications),
            audit_logs=tuple(self.audit_logs),
            sessions=tuple(self.sessions),
            import_previews=tuple(self.import_previews),
            idempotency_records=tuple(self.idempotency_records),
            media=tuple(self.media),
            ml_dataset=self.ml_dataset,
            forecast_batches=self.forecast_batches,
        )


class JsonForecastRepository:
    def __init__(self, state: MutableSnapshotState) -> None:
        self._state = state

    def replace(self, batch: ForecastBatch) -> None:
        self._state.assert_open()
        if self._state.ml_dataset is None:
            raise ValueError("Forecast writes require an isolated ML demo snapshot")
        current = self._state.forecast_batches
        if batch in current:
            return
        self._state.forecast_batches = (
            *(item for item in current if item.resource != batch.resource),
            batch,
        )
        self._state.dirty = True


ScopePredicate = Callable[[Any, AccessScope, "MutableSnapshotState"], bool]


def allow_all(_entity: Any, _scope: AccessScope, _state: MutableSnapshotState) -> bool:
    return True


def allow_region(entity: RegionRecord, scope: AccessScope, _state: MutableSnapshotState) -> bool:
    return scope.allows_region_id(entity.id)


def allow_settlement(
    entity: SettlementRecord, scope: AccessScope, _state: MutableSnapshotState
) -> bool:
    return scope.allows_region_id(entity.region_id)


def allow_user(entity: UserRecord, scope: AccessScope, _state: MutableSnapshotState) -> bool:
    return scope.role_code == RoleCode.ADMIN or entity.id == scope.user_id


def allow_branch(entity: BranchRecord, scope: AccessScope, state: MutableSnapshotState) -> bool:
    if scope.is_global:
        return True
    if scope.allows_branch_id(entity.id):
        return True
    settlement = next((s for s in state.settlements if s.id == entity.settlement_id), None)
    if settlement is None:
        return False
    is_regional = scope.role_code in (RoleCode.MAINTENANCE, RoleCode.REGIONAL_MANAGER)
    return is_regional and scope.allows_region_id(settlement.region_id)


def allow_branch_child(entity: Any, scope: AccessScope, _state: MutableSnapshotState) -> bool:
    return scope.allows_branch_id(entity.branch_id)


def allow_reading(entity: ReadingRecord, scope: AccessScope, state: MutableSnapshotState) -> bool:
    if scope.is_global:
        return True
    if state.ml_dataset is not None:
        branch = source_meter_branches(state.ml_dataset).get(entity.meter_id)
        return branch is not None and scope.allows_branch_id(branch)
    meter = next((m for m in state.meters if m.id == entity.meter_id), None)
    if meter is None:
        return False
    return scope.allows_branch_id(meter.branch_id)


def allow_maintenance_log(
    entity: MaintenanceLogRecord, scope: AccessScope, state: MutableSnapshotState
) -> bool:
    if scope.is_global:
        return True
    task = next((t for t in state.maintenance_tasks if t.id == entity.task_id), None)
    if task is None:
        return False
    return scope.allows_branch_id(task.branch_id)


def allow_notification(
    entity: NotificationRecord, scope: AccessScope, _state: MutableSnapshotState
) -> bool:
    return entity.recipient_id == scope.user_id


def allow_admin_only(_entity: Any, scope: AccessScope, _state: MutableSnapshotState) -> bool:
    return scope.role_code == RoleCode.ADMIN


def allow_import_preview(
    entity: ImportPreviewRecord, scope: AccessScope, _state: MutableSnapshotState
) -> bool:
    return entity.owner_id == scope.user_id


def allow_custom_field_value(
    entity: CustomFieldValueRecord, scope: AccessScope, state: MutableSnapshotState
) -> bool:
    if scope.is_global:
        return True
    definition = next(
        (d for d in state.custom_field_definitions if d.id == entity.definition_id), None
    )
    if definition is None:
        return False
    if definition.entity_type.value == "branch":
        return scope.allows_branch_id(entity.entity_id)
    if definition.entity_type.value == "equipment":
        eq = next((e for e in state.equipment if e.id == entity.entity_id), None)
        return eq is not None and scope.allows_branch_id(eq.branch_id)
    if definition.entity_type.value == "task":
        task = next((t for t in state.maintenance_tasks if t.id == entity.entity_id), None)
        return task is not None and scope.allows_branch_id(task.branch_id)
    return False


class SnapshotCollectionRepository[EntityT](Repository[EntityT]):
    def __init__(
        self,
        state: MutableSnapshotState,
        collection_name: str,
        scope_predicate: ScopePredicate,
        *,
        archivable: bool = True,
        append_only: bool = False,
    ) -> None:
        self._state = state
        self._collection_name = collection_name
        self._scope_predicate = scope_predicate
        self._archivable = archivable
        self._append_only = append_only

    def _items(self) -> list[Any]:
        return getattr(self._state, self._collection_name)

    def get(
        self,
        entity_id: UUID,
        scope: AccessScope,
        *,
        include_archived: bool = False,
    ) -> EntityT | None:
        for item in self._items():
            if item.id != entity_id:
                continue
            if not include_archived and item.archived_at is not None:
                return None
            if not self._scope_predicate(item, scope, self._state):
                return None
            return item
        return None

    def list(
        self,
        scope: AccessScope,
        *,
        include_archived: bool = False,
    ) -> list[EntityT]:
        return [
            item
            for item in self._items()
            if (include_archived or item.archived_at is None)
            and self._scope_predicate(item, scope, self._state)
        ]

    def add(self, entity: EntityT, scope: AccessScope) -> EntityT:
        self._state.assert_open()
        if not self._scope_predicate(entity, scope, self._state):
            raise NotFoundError("NOT_FOUND", "Объект вне области доступа.")
        items = self._items()
        if any(existing.id == entity.id for existing in items):
            raise ConflictError("DUPLICATE_ID", "Объект с таким идентификатором уже существует.")
        items.append(entity)
        self._state.dirty = True
        return entity

    def update(
        self,
        entity: EntityT,
        scope: AccessScope,
        *,
        expected_version: int,
    ) -> EntityT:
        self._state.assert_open()
        if self._append_only:
            raise ValidationDomainError(
                "APPEND_ONLY_FORBIDDEN",
                "Изменение существующей записи журнала запрещено (append-only).",
            )
        entity_id = entity.id
        items = self._items()
        for index, existing in enumerate(items):
            if existing.id != entity_id:
                continue
            if not self._scope_predicate(existing, scope, self._state) or not self._scope_predicate(
                entity, scope, self._state
            ):
                raise NotFoundError("NOT_FOUND", "Объект не найден или вне области доступа.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия объекта устарела.")
            updated = replace(entity, version=expected_version + 1)
            items[index] = updated
            self._state.dirty = True
            return updated
        raise NotFoundError("NOT_FOUND", "Объект не найден.")

    def archive(
        self,
        entity_id: UUID,
        scope: AccessScope,
        *,
        expected_version: int,
        archived_at: datetime,
    ) -> EntityT:
        self._state.assert_open()
        if self._append_only:
            raise ValidationDomainError(
                "APPEND_ONLY_FORBIDDEN",
                "Архивация записи журнала запрещена (append-only).",
            )
        if not self._archivable:
            raise ValidationDomainError(
                "ARCHIVE_FORBIDDEN", "Архивация данного типа записей запрещена."
            )
        items = self._items()
        for index, existing in enumerate(items):
            if existing.id != entity_id:
                continue
            if not self._scope_predicate(existing, scope, self._state):
                raise NotFoundError("NOT_FOUND", "Объект не найден или вне области доступа.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия объекта устарела.")
            if existing.archived_at is not None:
                raise ConflictError("ALREADY_ARCHIVED", "Объект уже архивирован.")
            archived = replace(
                existing,
                version=expected_version + 1,
                updated_at=archived_at,
                archived_at=archived_at,
            )
            items[index] = archived
            self._state.dirty = True
            return archived
        raise NotFoundError("NOT_FOUND", "Объект не найден.")
