import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, ClassVar, Literal, Self
from uuid import UUID
from zoneinfo import ZoneInfoNotFoundError

from pydantic import BeforeValidator, Field, WithJsonSchema, field_serializer, model_validator

from app.domain.clock import format_utc_datetime, resolve_timezone
from app.domain.common import (
    BranchRecord,
    EquipmentRecord,
    HeatingKind,
    RegionRecord,
    ScheduleItem,
    SettlementRecord,
    TaskRecord,
    TaskStatus,
)
from app.domain.equipment_energy import EnergyProfile, EnergyRevision
from app.schemas.custom_fields import (
    DECIMAL_JSON_SCHEMA,
    BaseEntityDTO,
    CustomValueDTO,
    OptionalTrimmedName,
    PositiveDecimalStr,
    StrictDTO,
    StrictPatchDTO,
    TrimmedAddress,
    TrimmedName,
    parse_decimal_str,
    parse_optional_iso_date,
    parse_strict_int,
    parse_trimmed_str,
)
from app.storage.codec import format_decimal_str

POSTAL_CODE_PATTERN = re.compile(r"^[0-9]{6}$")
TIME_HHMM_PATTERN = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")


def validate_postal_code(value: Any) -> str:
    trimmed = parse_trimmed_str(value, min_len=6, max_len=6)
    if not POSTAL_CODE_PATTERN.match(trimmed):
        raise ValueError("Почтовый индекс должен содержать ровно 6 цифр.")
    return trimmed


def validate_weekly_open_hours(value: Any) -> Decimal:
    parsed = parse_decimal_str(value, allow_zero=False)
    if parsed > Decimal("168"):
        raise ValueError("Часы работы в неделю не могут превышать 168.")
    return parsed


def validate_floors(value: Any) -> int:
    return parse_strict_int(value, minimum=1)


def validate_weekday(value: Any) -> int:
    return parse_strict_int(value, minimum=1, maximum=7)


def validate_hhmm(value: Any) -> str:
    trimmed = parse_trimmed_str(value, min_len=5, max_len=5)
    if not TIME_HHMM_PATTERN.match(trimmed):
        raise ValueError("Время должно быть в формате HH:MM.")
    return trimmed


def validate_timezone_name(value: Any) -> str:
    trimmed = parse_trimmed_str(value, min_len=1, max_len=200)
    try:
        resolve_timezone(trimmed)
    except ZoneInfoNotFoundError as exc:
        raise ValueError("Неизвестный часовой пояс IANA.") from exc
    return trimmed


def validate_schedule_items(value: Any) -> list["ScheduleDTO"]:
    if not isinstance(value, list):
        raise ValueError("Ожидался список расписания.")
    items = [
        item if isinstance(item, ScheduleDTO) else ScheduleDTO.model_validate(item)
        for item in value
    ]
    weekdays = [item.weekday for item in items]
    if len(weekdays) != len(set(weekdays)):
        raise ValueError("Дни недели в расписании не должны повторяться.")
    return items


def validate_optional_installed_on(value: Any) -> date | None:
    return parse_optional_iso_date(value)


PostalCodeStr = Annotated[
    str,
    BeforeValidator(validate_postal_code),
    WithJsonSchema({"type": "string", "pattern": r"^[0-9]{6}$"}),
]
WeeklyOpenHoursStr = Annotated[
    Decimal,
    BeforeValidator(validate_weekly_open_hours),
    WithJsonSchema(DECIMAL_JSON_SCHEMA),
]
FloorsInt = Annotated[int, BeforeValidator(validate_floors)]
WeekdayInt = Annotated[int, BeforeValidator(validate_weekday)]
TimeHHMMStr = Annotated[str, BeforeValidator(validate_hhmm)]
TimezoneStr = Annotated[str, BeforeValidator(validate_timezone_name)]
OptionalInstalledDate = Annotated[date | None, BeforeValidator(validate_optional_installed_on)]
PlacementType = Literal["embedded", "detached"]


class ScheduleDTO(StrictDTO):
    weekday: WeekdayInt
    open: TimeHHMMStr
    close: TimeHHMMStr

    @classmethod
    def from_record(cls, record: ScheduleItem) -> "ScheduleDTO":
        return cls(weekday=record.weekday, open=record.open, close=record.close)


class RegionDTO(BaseEntityDTO):
    name: str
    code: str
    climate_zone: str

    @classmethod
    def from_record(cls, record: RegionRecord) -> "RegionDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            name=record.name,
            code=record.code,
            climate_zone=record.climate_zone,
        )


class RegionListDTO(StrictDTO):
    items: list[RegionDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


class SettlementDTO(BaseEntityDTO):
    region_id: UUID
    name: str
    code: str

    @classmethod
    def from_record(cls, record: SettlementRecord) -> "SettlementDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            region_id=record.region_id,
            name=record.name,
            code=record.code,
        )


class SettlementListDTO(StrictDTO):
    items: list[SettlementDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


class ResponsibleUserDTO(StrictDTO):
    id: UUID
    display_name: str
    active: bool


class BranchResponsibilityDTO(StrictDTO):
    current: list[ResponsibleUserDTO]
    candidates: list[ResponsibleUserDTO]


class BranchDTO(BaseEntityDTO):
    postal_code: str
    dataset_code: str | None = None
    created_by_user_id: UUID | None = Field(default=None, json_schema_extra={"readOnly": True})
    settlement_id: UUID
    branch_type_id: UUID
    address: str
    area_m2: Decimal
    heated_area_m2: str | None = None
    placement_type: PlacementType | None = None
    floors: int = Field(ge=1)
    weekly_open_hours: Decimal
    timezone: str
    schedule: list[ScheduleDTO]
    responsible_user_ids: list[UUID]
    heating_kind: HeatingKind
    photo_ids: list[UUID]

    @field_serializer("area_m2", "weekly_open_hours")
    def serialize_decimal(self, value: Decimal) -> str:
        return format_decimal_str(value)

    @classmethod
    def from_record(
        cls, record: BranchRecord, *, created_by_user_id: UUID | None = None
    ) -> "BranchDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            postal_code=record.postal_code,
            dataset_code=record.dataset_code,
            created_by_user_id=created_by_user_id or record.created_by_user_id,
            settlement_id=record.settlement_id,
            branch_type_id=record.branch_type_id,
            address=record.address,
            area_m2=record.area_m2,
            heated_area_m2=(
                format_decimal_str(record.heated_area_m2)
                if record.heated_area_m2 is not None else None
            ),
            placement_type=record.placement_type,
            floors=record.floors,
            weekly_open_hours=record.weekly_open_hours,
            timezone=record.timezone,
            schedule=[ScheduleDTO.from_record(item) for item in record.schedule],
            responsible_user_ids=list(record.responsible_user_ids),
            heating_kind=record.heating_kind,
            photo_ids=list(record.photo_ids),
        )


class BranchCreateDTO(StrictDTO):
    postal_code: PostalCodeStr
    settlement_id: UUID
    branch_type_id: UUID
    address: TrimmedAddress
    area_m2: PositiveDecimalStr
    heated_area_m2: PositiveDecimalStr
    placement_type: PlacementType
    floors: FloorsInt
    weekly_open_hours: WeeklyOpenHoursStr
    timezone: TimezoneStr
    schedule: Annotated[list[ScheduleDTO], BeforeValidator(validate_schedule_items)]
    responsible_user_ids: list[UUID]
    heating_kind: HeatingKind
    custom_values: list[CustomValueDTO] | None = None

    @model_validator(mode="after")
    def validate_passport(self) -> Self:
        if self.heated_area_m2 > self.area_m2:
            raise ValueError("Отапливаемая площадь не может превышать общую.")
        if not self.schedule:
            raise ValueError("Укажите график работы отделения.")
        return self

    def model_post_init(self, __context: Any) -> None:
        if "custom_values" in self.model_fields_set and self.custom_values is None:
            raise ValueError("Поле custom_values не может быть null.")


class BranchPatchDTO(StrictPatchDTO):
    postal_code: PostalCodeStr | None = None
    settlement_id: UUID | None = None
    branch_type_id: UUID | None = None
    address: TrimmedAddress | None = None
    area_m2: PositiveDecimalStr | None = None
    heated_area_m2: PositiveDecimalStr | None = None
    placement_type: PlacementType | None = None
    floors: FloorsInt | None = None
    weekly_open_hours: WeeklyOpenHoursStr | None = None
    timezone: TimezoneStr | None = None
    schedule: Annotated[list[ScheduleDTO], BeforeValidator(validate_schedule_items)] | None = None
    responsible_user_ids: list[UUID] | None = None
    heating_kind: HeatingKind | None = None
    custom_values: list[CustomValueDTO] | None = None


class BranchOptionDTO(StrictDTO):
    id: UUID
    postal_code: str
    address: str
    settlement_id: UUID
    area_m2: str
    branch_type_id: UUID
    heating_kind: HeatingKind
    weekly_open_hours: str

    @classmethod
    def from_record(cls, record: BranchRecord) -> "BranchOptionDTO":
        return cls(
            id=record.id,
            postal_code=record.postal_code,
            address=record.address,
            settlement_id=record.settlement_id,
            area_m2=format_decimal_str(record.area_m2),
            branch_type_id=record.branch_type_id,
            heating_kind=record.heating_kind,
            weekly_open_hours=format_decimal_str(record.weekly_open_hours),
        )


class BranchListDTO(StrictDTO):
    items: list[BranchDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


class EquipmentDTO(BaseEntityDTO):
    branch_id: UUID
    name: str
    equipment_type_id: UUID
    serial_number: str | None
    installed_on: date | None
    energy_history: tuple[EnergyRevision, ...] = ()
    replaces_equipment_id: UUID | None = None

    @field_serializer("installed_on")
    def serialize_installed_on(self, value: date | None) -> str | None:
        return value.isoformat() if value is not None else None

    @classmethod
    def from_record(cls, record: EquipmentRecord) -> "EquipmentDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            branch_id=record.branch_id,
            name=record.name,
            equipment_type_id=record.equipment_type_id,
            serial_number=record.serial_number,
            installed_on=record.installed_on,
            energy_history=record.energy_history,
            replaces_equipment_id=record.replaces_equipment_id,
        )


class EquipmentCreateDTO(StrictDTO):
    branch_id: UUID
    name: TrimmedName
    equipment_type_id: UUID
    serial_number: OptionalTrimmedName
    installed_on: OptionalInstalledDate
    energy: EnergyProfile | None = None
    replaces_equipment_id: UUID | None = None
    custom_values: list[CustomValueDTO] | None = None

    def model_post_init(self, __context: Any) -> None:
        if "custom_values" in self.model_fields_set and self.custom_values is None:
            raise ValueError("Поле custom_values не может быть null.")


class EquipmentPatchDTO(StrictPatchDTO):
    _nullable_fields: ClassVar[frozenset[str]] = frozenset({"serial_number", "installed_on"})

    name: TrimmedName | None = None
    equipment_type_id: UUID | None = None
    serial_number: OptionalTrimmedName = None
    installed_on: OptionalInstalledDate = None
    energy: EnergyProfile | None = None
    custom_values: list[CustomValueDTO] | None = None


class EquipmentListDTO(StrictDTO):
    items: list[EquipmentDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


class TaskDTO(BaseEntityDTO):
    workflow_request_id: UUID | None = None
    workflow_status: str | None = None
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

    @field_serializer("due_at")
    def serialize_due_at(self, value: datetime) -> str:
        return format_utc_datetime(value)

    @field_serializer("occurrence_date")
    def serialize_occurrence_date(self, value: date) -> str:
        return value.isoformat()

    @classmethod
    def from_record(cls, record: TaskRecord) -> "TaskDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            branch_id=record.branch_id,
            maintenance_type_id=record.maintenance_type_id,
            title=record.title,
            assigned_user_id=record.assigned_user_id,
            contractor_id=record.contractor_id,
            due_at=record.due_at,
            status=record.status,
            recurrence_days=record.recurrence_days,
            series_id=record.series_id,
            occurrence_date=record.occurrence_date,
        )
