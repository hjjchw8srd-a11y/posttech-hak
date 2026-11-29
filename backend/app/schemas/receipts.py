from decimal import Decimal
from typing import Self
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


class ReceiptForecastDTO(StrictDTO):
    month: str
    calculated_on: str | None = None
    quantity: str | None = None
    cost_rub: str | None = None
    unit: str
    reason: str | None = None
    missing_months: list[str] = Field(default_factory=list)
