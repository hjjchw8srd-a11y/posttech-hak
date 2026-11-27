from datetime import date
from typing import Literal
from uuid import UUID

from app.domain.forecasts import AnomalyStatus, ForecastStatus, Resource
from app.schemas.custom_fields import StrictDTO

ForecastAvailability = Literal[
    "available", "missing", "stale", "failed", "unsupported", "not_applicable",
    "insufficient_data",
]


class MlMeterDTO(StrictDTO):
    id: UUID
    source_id: str
    resource_id: UUID
    unit: str
    accounting_boundary: str
    meter_scope: str
    installed_before_2023: bool
    installed_at: date | None


class MlBranchDTO(StrictDTO):
    id: UUID
    source_id: str
    region_id: UUID
    region_name: str
    settlement_id: UUID
    settlement_name: str
    address: str
    postal_code: str | None
    timezone: str | None
    area_m2: str | None
    heated_area_m2: str | None
    floors: int | None
    weekly_schedule: str | None
    object_type: str | None
    heating_type: str | None
    meters: list[MlMeterDTO]


class MlRegionOptionDTO(StrictDTO):
    id: UUID
    name: str


class MlSettlementOptionDTO(MlRegionOptionDTO):
    region_id: UUID


class MlBranchListDTO(StrictDTO):
    items: list[MlBranchDTO]
    total: int
    limit: int
    offset: int
    regions: list[MlRegionOptionDTO]
    settlements: list[MlSettlementOptionDTO]
    months: list[str]


class ResourceForecastDTO(StrictDTO):
    branch_id: UUID
    meter_id: UUID
    source_interval_id: str
    resource: Resource
    resource_id: UUID
    period_start: date
    period_end: date
    unit: str
    actual: str | None
    forecast: str | None
    upper_bound: str | None
    excess: str | None
    tariff: str | None
    excess_cost: str | None
    currency: Literal["RUB"]
    forecast_status: ForecastStatus
    anomaly_status: AnomalyStatus
    model_version: str


class ResourceForecastListDTO(StrictDTO):
    branch_id: UUID
    resource: Resource
    resource_id: UUID
    status: ForecastAvailability
    model_version: str | None
    items: list[ResourceForecastDTO]
    total: int
    limit: int
    offset: int


class MlRankRowDTO(StrictDTO):
    branch_id: UUID
    source_branch_id: str
    settlement_name: str
    postal_code: str | None
    source_interval_id: str
    score: str
    rank: int


class MlLeaderboardDTO(StrictDTO):
    metric: Literal["ml_excess_cost"]
    resource: Resource
    resource_id: UUID
    period_start: date
    period_end: date
    currency: Literal["RUB"]
    status: ForecastAvailability
    model_version: str | None
    source_revision: int
    items: list[MlRankRowDTO]
    total: int
    limit: int
    offset: int
