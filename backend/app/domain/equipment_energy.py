from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

PowerFeature = Literal[
    "installed_equipment_kw", "lighting_kw", "electric_heater_power_kw", "curtain_power_kw"
]
POWER_FEATURES = (
    "installed_equipment_kw",
    "lighting_kw",
    "electric_heater_power_kw",
    "curtain_power_kw",
)
ELECTRIC_TYPES: dict[str, PowerFeature] = {
    code: "installed_equipment_kw"
    for code in (
        "electrical_appliance",
        "computer",
        "printer",
        "air_conditioner",
        "ventilation",
        "water_heater",
        "refrigerator",
        "terminal",
        "pump",
    )
} | {
    "lighting": "lighting_kw",
    "electric_heater": "electric_heater_power_kw",
    "air_curtain": "curtain_power_kw",
}


class EnergyProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    effective_on: date
    power_w: Decimal = Field(gt=0, le=1_000_000, decimal_places=3)
    quantity: int = Field(ge=1, le=10_000, strict=True)
    load_percent: Decimal = Field(ge=0, le=100, decimal_places=2)
    schedule_mode: Literal["branch", "continuous", "custom"]
    weekdays: tuple[Annotated[int, Field(ge=1, le=7, strict=True)], ...] = ()
    hours_per_day: Decimal | None = Field(default=None, gt=0, le=24, decimal_places=2)
    included_in_baseline: bool
    retired_on: date | None = None
    model: str | None = Field(default=None, max_length=250)
    inventory_number: str | None = Field(default=None, max_length=250)

    @model_validator(mode="after")
    def validate_schedule(self) -> Self:
        if self.schedule_mode == "custom":
            if not self.weekdays or len(set(self.weekdays)) != len(self.weekdays):
                raise ValueError("Выберите уникальные дни недели.")
            if self.hours_per_day is None:
                raise ValueError("Укажите часы работы в день.")
        elif self.weekdays or self.hours_per_day is not None:
            raise ValueError("Дни и часы задаются для своего графика.")
        if self.retired_on is not None and self.retired_on < self.effective_on:
            raise ValueError("Дата вывода предшествует дате изменения.")
        return self

    @property
    def power_kw(self) -> Decimal:
        return self.power_w * self.quantity / 1000


class EnergyRevision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    profile: EnergyProfile
    feature: PowerFeature
    hours_by_weekday: tuple[Decimal, ...] = Field(min_length=7, max_length=7)
    recorded_at: datetime
    actor_id: UUID

    def is_running(self, day: date) -> bool:
        return self.profile.retired_on is None or day < self.profile.retired_on

    def daily_kwh(self, day: date) -> Decimal:
        return (
            self.profile.power_kw
            * self.hours_by_weekday[day.weekday()]
            * self.profile.load_percent
            / 100
        )
