from decimal import Decimal
from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from app.domain.common import MonthlyReceiptRecord
from app.schemas.custom_fields import StrictDTO
from app.schemas.resources import NonNegativeDecimalStr
from app.storage.codec import format_decimal_str


class ReceiptWriteDTO(StrictDTO):
    quantity: NonNegativeDecimalStr | None = None
    cost_rub: NonNegativeDecimalStr | None = None
    expected_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def validate_amounts(self) -> Self:
        if self.quantity is None and self.cost_rub is None:
            raise ValueError("Укажите объём потребления или сумму начисления.")
        if any(value is not None and value >= 10**12 for value in (self.quantity, self.cost_rub)):
            raise ValueError("Превышено допустимое значение объёма или суммы.")
        if self.cost_rub is not None and self.cost_rub != self.cost_rub.quantize(Decimal("0.01")):
            raise ValueError("Укажите сумму с точностью до копеек.")
        return self


class ReceiptDTO(StrictDTO):
    resource_type_id: UUID
    month: str
    quantity: str | None
    cost_rub: str | None
    version: int

    @classmethod
    def from_record(cls, record: MonthlyReceiptRecord) -> Self:
        return cls(
            resource_type_id=record.resource_type_id,
            month=record.month,
            quantity=(None if record.quantity is None else format_decimal_str(record.quantity)),
            cost_rub=None if record.cost_rub is None else format_decimal_str(record.cost_rub),
            version=record.version,
        )


class ReceiptPreviewFieldDTO(StrictDTO):
    value: str | None
    status: Literal["ok", "review", "missing"]
    message: str | None = None


class ReceiptPreviewDTO(StrictDTO):
    method: Literal["xlsx", "pdf_text", "ocr"]
    branch_postal_code: str
    resource_type_id: UUID | None
    fields: dict[str, ReceiptPreviewFieldDTO]
    image_base64: str | None = None


class ReceiptForecastDTO(StrictDTO):
    month: str
    calculated_on: str | None = None
    quantity: str | None = None
    cost_rub: str | None = None
    unit: str
    reason: str | None = None
    missing_months: list[str] = Field(default_factory=list)


class EquipmentContributionDTO(StrictDTO):
    id: UUID
    name: str
    kwh: str


class EquipmentMonthDTO(StrictDTO):
    month: str
    equipment_kwh: str
    power_kw: dict[str, str | None]
    power_change_kw: dict[str, str]
    curtain_installed: bool | None
    led_share_needs_review: bool
    equipment: list[EquipmentContributionDTO]


class ReceiptPeerContext(StrictDTO):
    is_frozen: bool = False
    peer_count: int | None = None
    peer_month: str | None = None
    peer_relaxed: bool = False
    deviation_pct: str | None = None


class ElectricityExpectationDTO(EquipmentMonthDTO, ReceiptPeerContext):
    dataset_forecast_quantity: str | None = None
    quantity: str | None = None
    actual_quantity: str | None = None
    deviation_kwh: str | None = None
    calculated_on: str | None = None
    source: str | None = None
    reason: str | None = None


class ReceiptExpectationDTO(ReceiptPeerContext):
    month: str
    unit: str
    dataset_forecast_quantity: str | None = None
    quantity: str | None = None
    actual_quantity: str | None = None
    deviation_quantity: str | None = None
    calculated_on: str | None = None
    source: str | None = None
    reason: str | None = None
