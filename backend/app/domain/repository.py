from collections.abc import Mapping
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Protocol, TypeVar
from uuid import UUID

from app.domain.access_scope import AccessScope
from app.domain.common import (
    AuditRecord,
    BranchRecord,
    BranchTypeRecord,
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
    NotificationRecord,
    ReadingRecord,
    ReadSnapshot,
    RegionRecord,
    ResourceTypeRecord,
    RoleRecord,
    SessionRecord,
    SettlementRecord,
    TariffRecord,
    TaskRecord,
    UserRecord,
    VisitorRecord,
)
from app.domain.forecasts import ForecastBatch

EntityT = TypeVar("EntityT")


class Repository(Protocol[EntityT]):
    def get(
        self,
        entity_id: UUID,
        scope: AccessScope,
        *,
        include_archived: bool = False,
    ) -> EntityT | None: ...

    def list(
        self,
        scope: AccessScope,
        *,
        include_archived: bool = False,
    ) -> list[EntityT]: ...

    def add(self, entity: EntityT, scope: AccessScope) -> EntityT: ...

    def update(
        self,
        entity: EntityT,
        scope: AccessScope,
        *,
        expected_version: int,
    ) -> EntityT: ...

    def archive(
        self,
        entity_id: UUID,
        scope: AccessScope,
        *,
        expected_version: int,
        archived_at: datetime,
    ) -> EntityT: ...


class AppendOnlyRepository(Protocol[EntityT]):
    def get(
        self,
        entity_id: UUID,
        scope: AccessScope,
        *,
        include_archived: bool = False,
    ) -> EntityT | None: ...

    def list(
        self,
        scope: AccessScope,
        *,
        include_archived: bool = False,
    ) -> list[EntityT]: ...

    def add(self, entity: EntityT, scope: AccessScope) -> EntityT: ...


class ForecastRepository(Protocol):
    def replace(self, batch: ForecastBatch) -> None: ...


class UnitOfWorkTransaction(Protocol):
    @property
    def forecasts(self) -> ForecastRepository: ...

    @property
    def base_revision(self) -> int: ...

    @property
    def roles(self) -> Repository[RoleRecord]: ...

    @property
    def users(self) -> Repository[UserRecord]: ...

    @property
    def regions(self) -> Repository[RegionRecord]: ...

    @property
    def settlements(self) -> Repository[SettlementRecord]: ...

    @property
    def branch_types(self) -> Repository[BranchTypeRecord]: ...

    @property
    def equipment_types(self) -> Repository[EquipmentTypeRecord]: ...

    @property
    def resource_types(self) -> Repository[ResourceTypeRecord]: ...

    @property
    def maintenance_types(self) -> Repository[MaintenanceTypeRecord]: ...

    @property
    def contractors(self) -> Repository[ContractorRecord]: ...

    @property
    def branches(self) -> Repository[BranchRecord]: ...

    @property
    def equipment(self) -> Repository[EquipmentRecord]: ...

    @property
    def meters(self) -> Repository[MeterRecord]: ...

    @property
    def meter_readings(self) -> Repository[ReadingRecord]: ...

    @property
    def tariffs(self) -> Repository[TariffRecord]: ...

    @property
    def visitor_statistics(self) -> Repository[VisitorRecord]: ...

    @property
    def maintenance_tasks(self) -> Repository[TaskRecord]: ...

    @property
    def maintenance_logs(self) -> AppendOnlyRepository[MaintenanceLogRecord]: ...

    @property
    def custom_field_definitions(self) -> Repository[CustomFieldRecord]: ...

    @property
    def custom_field_values(self) -> Repository[CustomFieldValueRecord]: ...

    @property
    def notifications(self) -> Repository[NotificationRecord]: ...

    @property
    def audit_logs(self) -> AppendOnlyRepository[AuditRecord]: ...

    @property
    def sessions(self) -> Repository[SessionRecord]: ...

    @property
    def import_previews(self) -> Repository[ImportPreviewRecord]: ...

    @property
    def media(self) -> Repository[MediaRecord]: ...

    def snapshot(self) -> ReadSnapshot: ...

    def append_audit(self, record: AuditRecord) -> AuditRecord: ...

    def get_idempotency_record(
        self,
        principal_id: UUID,
        route: str,
        key: str,
    ) -> IdempotencyRecord | None: ...

    def save_idempotency_record(self, record: IdempotencyRecord) -> None: ...

    def commit(self) -> ReadSnapshot: ...


class UnitOfWork(Protocol):
    def read_snapshot(self) -> ReadSnapshot: ...

    def transaction(
        self,
        expected_revision: int | None = None,
        expected_versions: Mapping[tuple[str, UUID], int] | None = None,
    ) -> AbstractContextManager[UnitOfWorkTransaction]: ...
