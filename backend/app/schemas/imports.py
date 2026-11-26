from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import Field, field_serializer

from app.domain.clock import format_utc_datetime
from app.domain.common import ImportPreviewState, ReadingQuality, ReadingSource
from app.schemas.custom_fields import StrictDTO
from app.storage.codec import format_decimal_str


class EmptyDTO(StrictDTO):
    pass


class ImportErrorDTO(StrictDTO):
    row: int = Field(ge=0)
    field: str = Field(max_length=2000)
    code: str = Field(max_length=2000)
    message: str = Field(max_length=2000)


class ImportReadingRowDTO(StrictDTO):
    meter_id: UUID
    measured_at: datetime
    value: Decimal
    source: ReadingSource
    quality: ReadingQuality

    @field_serializer("measured_at")
    def serialize_measured_at(self, value: datetime) -> str:
        return format_utc_datetime(value)

    @field_serializer("value")
    def serialize_value(self, value: Decimal) -> str:
        return format_decimal_str(value)


class ImportPreviewDTO(StrictDTO):
    id: UUID
    version: int = Field(ge=1)
    expires_at: datetime
    valid_count: int = Field(ge=0)
    errors: list[ImportErrorDTO]
    rows: list[ImportReadingRowDTO]
    state: ImportPreviewState

    @field_serializer("expires_at")
    def serialize_expires_at(self, value: datetime) -> str:
        return format_utc_datetime(value)


class ImportResultDTO(StrictDTO):
    import_id: UUID
    created_count: int = Field(ge=0)
    revision: int = Field(ge=0)
