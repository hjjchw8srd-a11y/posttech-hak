from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field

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
    placement_type: str | None = None
    build_year: int | None = None
    wall_material: str | None = None
    insulation_level: str | None = None
    window_type: str | None = None
    weather_automation: str | None = None
    avg_ceiling_height_m: str | None = None
    dataset_version: str = "energy_v1"
    energy_attributes: dict[str, str | None] = Field(default_factory=dict)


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
    method_used: str | None = None
    fallback_reason: str | None = None
    comfort_status: str | None = None
    measured_work_temp_c: str | None = None
    target_indoor_temp_c: str | None = None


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


class SourceReadingDTO(StrictDTO):
    id: UUID
    meter_id: UUID
    recorded_on: date
    value: str | None
    status: str
    unit: Literal["gcal"]
    version: int = 0


class SourceReadingWriteDTO(StrictDTO):
    value: Decimal = Field(ge=0, max_digits=15, decimal_places=3)
    version: int = Field(ge=0)
    source: Literal["manual", "import"] = "manual"


class SourceReadingSavedDTO(StrictDTO):
    version: int


class SourceTariffDTO(StrictDTO):
    id: UUID
    contract_id: UUID
    valid_from: date
    valid_to: date
    payment_scheme: str
    variable_rate: str | None
    variable_rate_status: Literal["available", "missing", "not_applicable"]
    fixed_monthly: str | None
    fixed_monthly_status: Literal["available", "missing", "not_applicable"]
    currency: Literal["RUB"]


class SourceDataDTO(StrictDTO):
    branch_id: UUID
    readings: list[SourceReadingDTO]
    tariffs: list[SourceTariffDTO]


class SourcePeerDTO(StrictDTO):
    method_used: str | None = None
    fallback_reason: str | None = None
    month: str
    actual: str | None
    expected: str | None
    lower: str | None
    upper: str | None
    threshold: str | None
    count: int
    reason: str | None
    score: str | None
    alert: bool
    review: str
    advice: str | None
    excess: str | None
    excess_cost: str | None
    payment_scheme: str


class PeerRankRowDTO(StrictDTO):
    branch_id: UUID
    source_branch_id: str
    settlement_name: str
    score: str
    rank: int


class PeerLeaderboardDTO(StrictDTO):
    month: str
    resource: Resource
    status: ForecastAvailability
    items: list[PeerRankRowDTO]
    total: int
    limit: int
    offset: int


class SourceHeatSummaryDTO(StrictDTO):
    month: str
    resource: Resource
    status: ForecastAvailability
    branch_count: int | None
    actual: str | None
    forecast: str | None
    known_excess_cost: str | None
