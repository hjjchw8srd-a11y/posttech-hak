from typing import Annotated, Any, ClassVar

from pydantic import BeforeValidator, Field

from app.domain.common import (
    AnalyticKind,
    BranchTypeRecord,
    ContractorRecord,
    EquipmentTypeRecord,
    MaintenanceTypeRecord,
    ResourceTypeRecord,
    ResourceUnit,
)
from app.schemas.custom_fields import (
    BaseEntityDTO,
    OptionalTrimmedName,
    StrictBoolean,
    StrictDTO,
    StrictPatchDTO,
    TrimmedName,
    parse_optional_strict_int,
)


def validate_optional_interval_days(value: Any) -> int | None:
    return parse_optional_strict_int(value, minimum=1)


OptionalIntervalDays = Annotated[int | None, BeforeValidator(validate_optional_interval_days)]


class BranchTypeDTO(BaseEntityDTO):
    code: str
    name: str
    active: bool

    @classmethod
    def from_record(cls, record: BranchTypeRecord) -> "BranchTypeDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            code=record.code,
            name=record.name,
            active=record.active,
        )


class BranchTypeCreateDTO(StrictDTO):
    code: TrimmedName
    name: TrimmedName
    active: StrictBoolean


class BranchTypePatchDTO(StrictPatchDTO):
    code: TrimmedName | None = None
    name: TrimmedName | None = None
    active: StrictBoolean | None = None


class BranchTypeListDTO(StrictDTO):
    items: list[BranchTypeDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


class EquipmentTypeDTO(BaseEntityDTO):
    code: str
    name: str
    active: bool

    @classmethod
    def from_record(cls, record: EquipmentTypeRecord) -> "EquipmentTypeDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            code=record.code,
            name=record.name,
            active=record.active,
        )


class EquipmentTypeCreateDTO(StrictDTO):
    code: TrimmedName
    name: TrimmedName
    active: StrictBoolean


class EquipmentTypePatchDTO(StrictPatchDTO):
    code: TrimmedName | None = None
    name: TrimmedName | None = None
    active: StrictBoolean | None = None


class EquipmentTypeListDTO(StrictDTO):
    items: list[EquipmentTypeDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


class ResourceTypeDTO(BaseEntityDTO):
    code: str
    name: str
    unit: ResourceUnit
    unit_label: str
    analytic_kind: AnalyticKind
    active: bool

    @classmethod
    def from_record(cls, record: ResourceTypeRecord) -> "ResourceTypeDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            code=record.code,
            name=record.name,
            unit=record.unit,
            unit_label=record.unit_label,
            analytic_kind=record.analytic_kind,
            active=record.active,
        )


class ResourceTypeCreateDTO(StrictDTO):
    code: TrimmedName
    name: TrimmedName
    unit: ResourceUnit
    unit_label: TrimmedName
    analytic_kind: AnalyticKind
    active: StrictBoolean


class ResourceTypePatchDTO(StrictPatchDTO):
    code: TrimmedName | None = None
    name: TrimmedName | None = None
    unit: ResourceUnit | None = None
    unit_label: TrimmedName | None = None
    analytic_kind: AnalyticKind | None = None
    active: StrictBoolean | None = None


class ResourceTypeListDTO(StrictDTO):
    items: list[ResourceTypeDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


class MaintenanceTypeDTO(BaseEntityDTO):
    code: str
    name: str
    active: bool
    default_interval_days: int | None

    @classmethod
    def from_record(cls, record: MaintenanceTypeRecord) -> "MaintenanceTypeDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            code=record.code,
            name=record.name,
            active=record.active,
            default_interval_days=record.default_interval_days,
        )


class MaintenanceTypeCreateDTO(StrictDTO):
    code: TrimmedName
    name: TrimmedName
    active: StrictBoolean
    default_interval_days: OptionalIntervalDays


class MaintenanceTypePatchDTO(StrictPatchDTO):
    _nullable_fields: ClassVar[frozenset[str]] = frozenset({"default_interval_days"})

    code: TrimmedName | None = None
    name: TrimmedName | None = None
    active: StrictBoolean | None = None
    default_interval_days: OptionalIntervalDays = None


class MaintenanceTypeListDTO(StrictDTO):
    items: list[MaintenanceTypeDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


class ContractorDTO(BaseEntityDTO):
    name: str
    contact_label: str | None

    @classmethod
    def from_record(cls, record: ContractorRecord) -> "ContractorDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            name=record.name,
            contact_label=record.contact_label,
        )


class ContractorCreateDTO(StrictDTO):
    name: TrimmedName
    contact_label: OptionalTrimmedName


class ContractorPatchDTO(StrictPatchDTO):
    _nullable_fields: ClassVar[frozenset[str]] = frozenset({"contact_label"})

    name: TrimmedName | None = None
    contact_label: OptionalTrimmedName = None


class ContractorListDTO(StrictDTO):
    items: list[ContractorDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)
