from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Literal
from uuid import UUID

from app.domain.equipment_energy import EnergyRevision


class DomainError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class NotFoundError(DomainError):
    pass


class ForbiddenError(DomainError):
    pass


class ConflictError(DomainError):
    pass


class IdempotencyConflictError(ConflictError):
    pass


class StaleVersionError(DomainError):
    pass


class ValidationDomainError(DomainError):
    pass


class StorageBusyError(DomainError):
    pass


class StorageCorruptedError(DomainError):
    pass


class SnapshotQuotaExceededError(DomainError):
    pass


class RoleCode(StrEnum):
    EMPLOYEE = "employee"
    ENGINEER = "engineer"
    NETWORK_OWNER = "network_owner"


class LegacyRoleCode(StrEnum):
    MANAGER = "manager"
    MAINTENANCE = "maintenance"
    REGIONAL_MANAGER = "regional_manager"
    ADMIN = "admin"


class HeatingKind(StrEnum):
    CENTRAL = "central"
    GAS = "gas"
    ELECTRIC = "electric"
    OTHER = "other"


class ResourceUnit(StrEnum):
    KWH = "kwh"
    GCAL = "gcal"
    M3 = "m3"
    CUSTOM = "custom"


class AnalyticKind(StrEnum):
    ELECTRICITY = "electricity"
    HEAT = "heat"
    WATER = "water"
    GAS = "gas"
    CUSTOM = "custom"


class ReadingSource(StrEnum):
    MANUAL = "manual"
    IMPORT = "import"
    SEED = "seed"


class ReadingQuality(StrEnum):
    ACTUAL = "actual"
    ESTIMATED = "estimated"


class TaskStatus(StrEnum):
    PLANNED = "planned"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class CustomFieldEntityType(StrEnum):
    BRANCH = "branch"
    EQUIPMENT = "equipment"
    TASK = "task"


class CustomFieldValueType(StrEnum):
    TEXT = "text"
    NUMBER = "number"
    DATE = "date"
    BOOLEAN = "boolean"


class NotificationKind(StrEnum):
    DUE = "due"
    OVERDUE = "overdue"


class ImportPreviewState(StrEnum):
    VALIDATED = "validated"
    COMMITTED = "committed"


class QualityStatus(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    INSUFFICIENT = "insufficient"


def freeze_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({key: freeze_value(val) for key, val in value.items()})
    if isinstance(value, tuple):
        return tuple(freeze_value(item) for item in value)
    if isinstance(value, list):
        return tuple(freeze_value(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(freeze_value(item) for item in value)
    return value


def thaw_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: thaw_value(val) for key, val in value.items()}
    if isinstance(value, (list, tuple)):
        return [thaw_value(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return [thaw_value(item) for item in value]
    return value


def freeze_mapping(value: Mapping[str, Any] | None) -> MappingProxyType[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ValidationDomainError("INVALID_MAPPING", "Ожидался словарь.")
    return MappingProxyType({key: freeze_value(val) for key, val in value.items()})


def freeze_sequence_of_mappings(
    items: Sequence[Mapping[str, Any]],
) -> tuple[MappingProxyType[str, Any], ...]:
    frozen: list[MappingProxyType[str, Any]] = []
    for item in items:
        mapped = freeze_mapping(item)
        if mapped is None:
            raise ValidationDomainError("INVALID_MAPPING", "Ожидался словарь.")
        frozen.append(mapped)
    return tuple(frozen)


@dataclass(frozen=True)
class ScheduleItem:
    weekday: int
    open: str
    close: str


@dataclass(frozen=True)
class RegionRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    name: str
    code: str
    climate_zone: str


@dataclass(frozen=True)
class SettlementRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    region_id: UUID
    name: str
    code: str


@dataclass(frozen=True)
class RoleRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    code: RoleCode | LegacyRoleCode
    name: str


@dataclass(frozen=True)
class UserRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    display_name: str
    role_code: RoleCode | LegacyRoleCode
    branch_ids: tuple[UUID, ...]
    region_ids: tuple[UUID, ...]
    active: bool
    network_id: UUID | None = None
    login: str | None = None
    password_hash: str | None = field(default=None, repr=False)
    must_change_password: bool = False

    @property
    def primary_branch_id(self) -> UUID | None:
        if self.role_code == RoleCode.EMPLOYEE and self.branch_ids:
            return self.branch_ids[0]
        return None

    def __post_init__(self) -> None:
        object.__setattr__(self, "branch_ids", tuple(self.branch_ids))
        object.__setattr__(self, "region_ids", tuple(self.region_ids))


@dataclass(frozen=True)
class BranchTypeRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    code: str
    name: str
    active: bool


@dataclass(frozen=True)
class EquipmentTypeRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    code: str
    name: str
    active: bool


@dataclass(frozen=True)
class ResourceTypeRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    code: str
    name: str
    unit: ResourceUnit
    unit_label: str
    analytic_kind: AnalyticKind
    active: bool


@dataclass(frozen=True)
class MaintenanceTypeRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    code: str
    name: str
    active: bool
    default_interval_days: int | None


@dataclass(frozen=True)
class ContractorRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    name: str
    contact_label: str | None


@dataclass(frozen=True)
class BranchRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    postal_code: str
    settlement_id: UUID
    branch_type_id: UUID
    address: str
    area_m2: Decimal
    floors: int
    weekly_open_hours: Decimal
    timezone: str
    schedule: tuple[ScheduleItem, ...]
    responsible_user_ids: tuple[UUID, ...]
    heating_kind: HeatingKind
    photo_ids: tuple[UUID, ...]
    network_id: UUID | None = None
    dataset_code: str | None = None
    heated_area_m2: Decimal | None = None
    placement_type: str | None = None
    created_by_user_id: UUID | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "schedule", tuple(self.schedule))
        object.__setattr__(self, "responsible_user_ids", tuple(self.responsible_user_ids))
        object.__setattr__(self, "photo_ids", tuple(self.photo_ids))


@dataclass(frozen=True)
class EquipmentRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    branch_id: UUID
    name: str
    equipment_type_id: UUID
    serial_number: str | None
    installed_on: date | None
    energy_history: tuple[EnergyRevision, ...] = ()
    replaces_equipment_id: UUID | None = None


@dataclass(frozen=True)
class MeterRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    branch_id: UUID
    resource_type_id: UUID
    serial_number: str | None
    multiplier: Decimal
    installed_at: datetime
    retired_at: datetime | None
    initial_value: Decimal
    replacement_of_id: UUID | None
    equipment_id: UUID | None


@dataclass(frozen=True)
class ReadingRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    meter_id: UUID
    measured_at: datetime
    value: Decimal
    source: ReadingSource
    quality: ReadingQuality


@dataclass(frozen=True)
class TariffRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    branch_id: UUID
    resource_type_id: UUID
    valid_from: datetime
    valid_to: datetime | None
    price_per_unit: Decimal
    currency: Literal["RUB"]
    fixed_monthly_rub: Decimal = Decimal(0)


@dataclass(frozen=True)
class VisitorRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    branch_id: UUID
    month: str
    visitors: int


@dataclass(frozen=True)
class TaskRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    branch_id: UUID
    maintenance_type_id: UUID
    title: str
    assigned_user_id: UUID
    contractor_id: UUID | None
    due_at: datetime
    status: TaskStatus
    recurrence_days: int | None
    series_id: UUID | None
    occurrence_date: date


@dataclass(frozen=True)
class ServiceRequestRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    branch_id: UUID
    author_id: UUID
    title: str
    equipment_id: UUID | None
    data: MappingProxyType[str, Any]


@dataclass(frozen=True)
class EngineeringRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    branch_id: UUID
    author_id: UUID
    kind: str
    data: MappingProxyType[str, Any]


@dataclass(frozen=True)
class MaintenanceLogRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    task_id: UUID
    performed_at: datetime
    author_user_id: UUID
    note: str
    outcome: str


@dataclass(frozen=True)
class CustomFieldRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    entity_type: CustomFieldEntityType
    key: str
    label: str
    value_type: CustomFieldValueType
    required: bool
    active: bool


@dataclass(frozen=True)
class CustomFieldValueRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    definition_id: UUID
    entity_id: UUID
    value: str | bool | None


@dataclass(frozen=True)
class NotificationRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    recipient_id: UUID
    task_id: UUID
    occurrence_date: date
    kind: NotificationKind
    read_at: datetime | None


@dataclass(frozen=True)
class AuditRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    actor_id: UUID
    action: str
    entity_type: str
    entity_id: UUID
    before: MappingProxyType[str, Any] | None
    after: MappingProxyType[str, Any] | None
    request_id: UUID
    timestamp: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "before", freeze_mapping(self.before))
        object.__setattr__(self, "after", freeze_mapping(self.after))


@dataclass(frozen=True)
class MediaRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    branch_id: UUID
    filename: str
    mime: Literal["image/jpeg"]
    size: int
    sha256: str


@dataclass(frozen=True)
class SessionRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    token_hash: str
    user_id: UUID
    expires_at: datetime
    revoked_at: datetime | None
    password_verified: bool = False


@dataclass(frozen=True)
class ImportPreviewRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    owner_id: UUID
    scope_revision: int
    file_hash: str
    normalized_rows: tuple[MappingProxyType[str, Any], ...]
    errors: tuple[MappingProxyType[str, Any], ...]
    expires_at: datetime
    state: ImportPreviewState
    result: MappingProxyType[str, Any] | None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "normalized_rows", freeze_sequence_of_mappings(self.normalized_rows)
        )
        object.__setattr__(self, "errors", freeze_sequence_of_mappings(self.errors))
        object.__setattr__(self, "result", freeze_mapping(self.result))


@dataclass(frozen=True)
class IdempotencyRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    principal_id: UUID
    route: str
    key: str
    request_hash: str
    status_code: int
    response: MappingProxyType[str, Any]
    expires_at: datetime

    def __post_init__(self) -> None:
        frozen_resp = freeze_mapping(self.response)
        if frozen_resp is None:
            raise ValidationDomainError("INVALID_MAPPING", "Ожидался словарь response.")
        object.__setattr__(self, "response", frozen_resp)


@dataclass(frozen=True)
class MonthlyReceiptRecord:
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    branch_id: UUID
    resource_type_id: UUID
    month: str
    quantity: Decimal | None
    cost_rub: Decimal | None


@dataclass(frozen=True)
class NetworkRecord:
    id: UUID
    name: str


@dataclass(frozen=True)
class ReadSnapshot:
    schema_version: int
    revision: int
    seed_version: int
    methodology_version: str
    generated_at: datetime
    is_demo: bool
    roles: tuple[RoleRecord, ...]
    users: tuple[UserRecord, ...]
    regions: tuple[RegionRecord, ...]
    settlements: tuple[SettlementRecord, ...]
    branch_types: tuple[BranchTypeRecord, ...]
    equipment_types: tuple[EquipmentTypeRecord, ...]
    resource_types: tuple[ResourceTypeRecord, ...]
    maintenance_types: tuple[MaintenanceTypeRecord, ...]
    contractors: tuple[ContractorRecord, ...]
    branches: tuple[BranchRecord, ...]
    equipment: tuple[EquipmentRecord, ...]
    meters: tuple[MeterRecord, ...]
    meter_readings: tuple[ReadingRecord, ...]
    tariffs: tuple[TariffRecord, ...]
    visitor_statistics: tuple[VisitorRecord, ...]
    maintenance_tasks: tuple[TaskRecord, ...]
    maintenance_logs: tuple[MaintenanceLogRecord, ...]
    custom_field_definitions: tuple[CustomFieldRecord, ...]
    custom_field_values: tuple[CustomFieldValueRecord, ...]
    notifications: tuple[NotificationRecord, ...]
    audit_logs: tuple[AuditRecord, ...]
    sessions: tuple[SessionRecord, ...]
    import_previews: tuple[ImportPreviewRecord, ...]
    idempotency_records: tuple[IdempotencyRecord, ...]
    media: tuple[MediaRecord, ...]
    networks: tuple[NetworkRecord, ...] = ()
    monthly_receipts: tuple[MonthlyReceiptRecord, ...] = ()
    service_requests: tuple[ServiceRequestRecord, ...] = ()
    engineering_records: tuple[EngineeringRecord, ...] = ()
    dataset_rounding: (
        Mapping[tuple[UUID, UUID, str], tuple[Decimal, Decimal, Decimal, Decimal]] | None
    ) = None
