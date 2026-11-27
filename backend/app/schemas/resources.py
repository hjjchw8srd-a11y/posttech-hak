from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, ClassVar, Literal
from uuid import UUID

from pydantic import BeforeValidator, Field, WithJsonSchema, field_serializer

from app.domain.calculations import MONTH_PATTERN
from app.domain.clock import format_utc_datetime, parse_utc_datetime
from app.domain.common import (
    MeterRecord,
    ReadingQuality,
    ReadingRecord,
    ReadingSource,
    TariffRecord,
    VisitorRecord,
)
from app.schemas.custom_fields import (
    DECIMAL_JSON_SCHEMA,
    BaseEntityDTO,
    OptionalTrimmedName,
    PositiveDecimalStr,
    StrictDTO,
    StrictPatchDTO,
    parse_decimal_str,
    parse_strict_int,
    parse_trimmed_str,
)
from app.storage.codec import format_decimal_str


def validate_non_negative_decimal(value: Any) -> Decimal:
    return parse_decimal_str(value, allow_zero=True)


def validate_utc_datetime(value: Any) -> datetime:
    if type(value) is not str:
        raise ValueError("Дата и время должны передаваться строкой ISO 8601 UTC.")
    try:
        return parse_utc_datetime(value.strip())
    except ValueError as exc:
        raise ValueError("Некорректный формат даты и времени UTC.") from exc


def validate_optional_utc_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    return validate_utc_datetime(value)


def validate_month_str(value: Any) -> str:
    trimmed = parse_trimmed_str(value, min_len=7, max_len=7)
    if not MONTH_PATTERN.match(trimmed):
        raise ValueError("Месяц должен быть строкой YYYY-MM.")
    return trimmed


def validate_visitors_count(value: Any) -> int:
    return parse_strict_int(value, minimum=0)


NonNegativeDecimalStr = Annotated[
    Decimal,
    BeforeValidator(validate_non_negative_decimal),
    WithJsonSchema(DECIMAL_JSON_SCHEMA),
]
UtcDatetime = Annotated[datetime, BeforeValidator(validate_utc_datetime)]
OptionalUtcDatetime = Annotated[datetime | None, BeforeValidator(validate_optional_utc_datetime)]
MonthStr = Annotated[
    str,
    BeforeValidator(validate_month_str),
    WithJsonSchema({"type": "string", "pattern": r"^[0-9]{4}-(0[1-9]|1[0-2])$"}),
]
VisitorsInt = Annotated[int, BeforeValidator(validate_visitors_count)]


class MeterDTO(BaseEntityDTO):
    branch_id: UUID
    resource_type_id: UUID
    serial_number: str | None
    multiplier: Decimal
    installed_at: datetime
    retired_at: datetime | None
    initial_value: Decimal
    replacement_of_id: UUID | None
    equipment_id: UUID | None

    @field_serializer("multiplier", "initial_value")
    def serialize_decimal(self, value: Decimal) -> str:
        return format_decimal_str(value)

    @field_serializer("installed_at")
    def serialize_installed_at(self, value: datetime) -> str:
        return format_utc_datetime(value)

    @field_serializer("retired_at")
    def serialize_retired_at(self, value: datetime | None) -> str | None:
        return format_utc_datetime(value) if value is not None else None

    @classmethod
    def from_record(cls, record: MeterRecord) -> "MeterDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            branch_id=record.branch_id,
            resource_type_id=record.resource_type_id,
            serial_number=record.serial_number,
            multiplier=record.multiplier,
            installed_at=record.installed_at,
            retired_at=record.retired_at,
            initial_value=record.initial_value,
            replacement_of_id=record.replacement_of_id,
            equipment_id=record.equipment_id,
        )


class MeterCreateDTO(StrictDTO):
    branch_id: UUID
    resource_type_id: UUID
    serial_number: OptionalTrimmedName
    multiplier: PositiveDecimalStr
    installed_at: UtcDatetime
    retired_at: OptionalUtcDatetime
    initial_value: NonNegativeDecimalStr
    replacement_of_id: UUID | None
    equipment_id: UUID | None


class MeterPatchDTO(StrictPatchDTO):
    _nullable_fields: ClassVar[frozenset[str]] = frozenset(
        {"serial_number", "retired_at", "replacement_of_id", "equipment_id"}
    )

    serial_number: OptionalTrimmedName = None
    multiplier: PositiveDecimalStr | None = None
    installed_at: UtcDatetime | None = None
    retired_at: OptionalUtcDatetime = None
    initial_value: NonNegativeDecimalStr | None = None
    replacement_of_id: UUID | None = None
    equipment_id: UUID | None = None


class MeterListDTO(StrictDTO):
    items: list[MeterDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


class ReadingDTO(BaseEntityDTO):
    meter_id: UUID
    measured_at: datetime
    value: Decimal
    source: ReadingSource
    quality: ReadingQuality

    @field_serializer("value")
    def serialize_value(self, value: Decimal) -> str:
        return format_decimal_str(value)

    @field_serializer("measured_at")
    def serialize_measured_at(self, value: datetime) -> str:
        return format_utc_datetime(value)

    @classmethod
    def from_record(cls, record: ReadingRecord) -> "ReadingDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            meter_id=record.meter_id,
            measured_at=record.measured_at,
            value=record.value,
            source=record.source,
            quality=record.quality,
        )


class ReadingCreateDTO(StrictDTO):
    meter_id: UUID
    measured_at: UtcDatetime
    value: NonNegativeDecimalStr
    source: ReadingSource
    quality: ReadingQuality


class ReadingPatchDTO(StrictPatchDTO):
    measured_at: UtcDatetime | None = None
    value: NonNegativeDecimalStr | None = None
    source: ReadingSource | None = None
    quality: ReadingQuality | None = None


class ReadingListDTO(StrictDTO):
    items: list[ReadingDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


class TariffDTO(BaseEntityDTO):
    branch_id: UUID
    resource_type_id: UUID
    valid_from: datetime
    valid_to: datetime | None
    price_per_unit: Decimal
    currency: Literal["RUB"]

    @field_serializer("price_per_unit")
    def serialize_price(self, value: Decimal) -> str:
        return format_decimal_str(value)

    @field_serializer("valid_from")
    def serialize_valid_from(self, value: datetime) -> str:
        return format_utc_datetime(value)

    @field_serializer("valid_to")
    def serialize_valid_to(self, value: datetime | None) -> str | None:
        return format_utc_datetime(value) if value is not None else None

    @classmethod
    def from_record(cls, record: TariffRecord) -> "TariffDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            branch_id=record.branch_id,
            resource_type_id=record.resource_type_id,
            valid_from=record.valid_from,
            valid_to=record.valid_to,
            price_per_unit=record.price_per_unit,
            currency=record.currency,
        )


class TariffCreateDTO(StrictDTO):
    branch_id: UUID
    resource_type_id: UUID
    valid_from: UtcDatetime
    valid_to: OptionalUtcDatetime
    price_per_unit: NonNegativeDecimalStr
    currency: Literal["RUB"]


class TariffPatchDTO(StrictPatchDTO):
    _nullable_fields: ClassVar[frozenset[str]] = frozenset({"valid_to"})

    valid_from: UtcDatetime | None = None
    valid_to: OptionalUtcDatetime = None
    price_per_unit: NonNegativeDecimalStr | None = None
    currency: Literal["RUB"] | None = None


class TariffListDTO(StrictDTO):
    items: list[TariffDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


class VisitorDTO(BaseEntityDTO):
    branch_id: UUID
    month: str
    visitors: int = Field(ge=0)

    @classmethod
    def from_record(cls, record: VisitorRecord) -> "VisitorDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            branch_id=record.branch_id,
            month=record.month,
            visitors=record.visitors,
        )


class VisitorCreateDTO(StrictDTO):
    branch_id: UUID
    month: MonthStr
    visitors: VisitorsInt


class VisitorPatchDTO(StrictPatchDTO):
    month: MonthStr | None = None
    visitors: VisitorsInt | None = None


class VisitorListDTO(StrictDTO):
    items: list[VisitorDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)
