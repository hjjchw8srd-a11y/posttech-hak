import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, ClassVar
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    StrictStr,
    WithJsonSchema,
    field_serializer,
    model_validator,
)

from app.domain.clock import format_utc_datetime
from app.domain.common import (
    CustomFieldEntityType,
    CustomFieldRecord,
    CustomFieldValueType,
)
from app.storage.codec import DECIMAL_PATTERN, format_decimal_str

ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DECIMAL_JSON_SCHEMA = {"type": "string", "pattern": r"^-?[0-9]+(\.[0-9]{1,6})?$"}


def parse_trimmed_str(value: Any, *, min_len: int = 1, max_len: int = 200) -> str:
    if type(value) is not str:
        raise ValueError("Ожидалась строка.")
    trimmed = value.strip()
    if len(trimmed) < min_len or len(trimmed) > max_len:
        raise ValueError(f"Длина строки должна быть от {min_len} до {max_len} символов.")
    return trimmed


def parse_optional_trimmed_str(
    value: Any, *, min_len: int = 1, max_len: int = 200
) -> str | None:
    if value is None:
        return None
    return parse_trimmed_str(value, min_len=min_len, max_len=max_len)


def parse_strict_int(value: Any, *, minimum: int = 0, maximum: int | None = None) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"Ожидалось целое число >= {minimum}.")
    if maximum is not None and value > maximum:
        raise ValueError(f"Ожидалось целое число <= {maximum}.")
    return value


def parse_optional_strict_int(
    value: Any, *, minimum: int = 0, maximum: int | None = None
) -> int | None:
    if value is None:
        return None
    return parse_strict_int(value, minimum=minimum, maximum=maximum)


def parse_decimal_str(value: Any, *, allow_zero: bool = True) -> Decimal:
    if type(value) is not str:
        raise ValueError("Числовое значение должно передаваться строкой Decimal.")
    trimmed = value.strip()
    if not DECIMAL_PATTERN.match(trimmed):
        raise ValueError("Некорректный формат Decimal.")
    try:
        parsed = Decimal(trimmed)
    except InvalidOperation as exc:
        raise ValueError("Некорректный формат Decimal.") from exc
    if not parsed.is_finite():
        raise ValueError("Число должно быть конечным.")
    if parsed < Decimal("0") or (not allow_zero and parsed == Decimal("0")):
        raise ValueError("Значение вне допустимого диапазона.")
    try:
        format_decimal_str(parsed)
    except ValueError as exc:
        raise ValueError("Превышена допустимая точность Decimal.") from exc
    return parsed


def parse_strict_iso_date(value: Any) -> date:
    if type(value) is date:
        return value
    if type(value) is not str:
        raise ValueError("Дата должна быть строкой YYYY-MM-DD.")
    trimmed = value.strip()
    if not ISO_DATE_PATTERN.match(trimmed):
        raise ValueError("Дата должна быть в формате YYYY-MM-DD.")
    return date.fromisoformat(trimmed)


def parse_optional_iso_date(value: Any) -> date | None:
    if value is None:
        return None
    return parse_strict_iso_date(value)


def parse_strict_bool(value: Any) -> bool:
    if type(value) is not bool:
        raise ValueError("Ожидалось логическое значение.")
    return value


def validate_name_str(value: Any) -> str:
    return parse_trimmed_str(value, min_len=1, max_len=200)


def validate_optional_name_str(value: Any) -> str | None:
    return parse_optional_trimmed_str(value, min_len=1, max_len=200)


def validate_address_str(value: Any) -> str:
    return parse_trimmed_str(value, min_len=1, max_len=2000)


def validate_positive_decimal(value: Any) -> Decimal:
    return parse_decimal_str(value, allow_zero=False)


def validate_strict_bool(value: Any) -> bool:
    return parse_strict_bool(value)


TrimmedName = Annotated[str, BeforeValidator(validate_name_str)]
OptionalTrimmedName = Annotated[str | None, BeforeValidator(validate_optional_name_str)]
TrimmedAddress = Annotated[str, BeforeValidator(validate_address_str)]
StrictBoolean = Annotated[bool, BeforeValidator(validate_strict_bool)]
PositiveDecimalStr = Annotated[
    Decimal,
    BeforeValidator(validate_positive_decimal),
    WithJsonSchema(DECIMAL_JSON_SCHEMA),
]
FieldValueType = StrictStr | StrictBool | None


class StrictDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StrictPatchDTO(StrictDTO):
    _nullable_fields: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def validate_patch_fields(self) -> "StrictPatchDTO":
        if not self.model_fields_set:
            raise ValueError("Запрос на изменение должен содержать хотя бы одно поле.")
        for field_name in self.model_fields_set:
            if getattr(self, field_name) is None and field_name not in self._nullable_fields:
                raise ValueError(f"Поле {field_name} не допускает значение null.")
        return self


class BaseEntityDTO(StrictDTO):
    id: UUID
    version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None

    @field_serializer("created_at", "updated_at")
    def serialize_required_dt(self, value: datetime) -> str:
        return format_utc_datetime(value)

    @field_serializer("archived_at")
    def serialize_archived_dt(self, value: datetime | None) -> str | None:
        return format_utc_datetime(value) if value is not None else None


class CustomValueDTO(StrictDTO):
    definition_id: UUID
    value: FieldValueType


class CustomValuesDTO(StrictDTO):
    values: list[CustomValueDTO]


class CustomFieldDTO(BaseEntityDTO):
    entity_type: CustomFieldEntityType
    key: str
    label: str
    value_type: CustomFieldValueType
    required: bool
    active: bool

    @classmethod
    def from_record(cls, record: CustomFieldRecord) -> "CustomFieldDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            entity_type=record.entity_type,
            key=record.key,
            label=record.label,
            value_type=record.value_type,
            required=record.required,
            active=record.active,
        )


class CustomFieldCreateDTO(StrictDTO):
    entity_type: CustomFieldEntityType
    key: TrimmedName
    label: TrimmedName
    value_type: CustomFieldValueType
    required: StrictBoolean
    active: StrictBoolean


class CustomFieldPatchDTO(StrictPatchDTO):
    entity_type: CustomFieldEntityType | None = None
    key: TrimmedName | None = None
    label: TrimmedName | None = None
    value_type: CustomFieldValueType | None = None
    required: StrictBoolean | None = None
    active: StrictBoolean | None = None


class CustomFieldListDTO(StrictDTO):
    items: list[CustomFieldDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)
