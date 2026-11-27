from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.domain.forecasts import Resource
from app.schemas.custom_fields import StrictDTO
from app.schemas.ml_demo import ForecastAvailability, SourcePeerDTO

MONTH_PATTERN = r"^[0-9]{4}-(0[1-9]|1[0-2])$"
AnalyticsView = Literal["consumption", "anomalies", "recommendations"]
TerritoryLevel = Literal["settlement", "region"]


class SourceAnalyticsQuery(BaseModel):
    month: Annotated[str, Field(pattern=MONTH_PATTERN)] | None = None
    resource: Resource = "heat"
    region_id: UUID | None = None
    settlement_id: UUID | None = None
    branch_id: UUID | None = None
    q: Annotated[str, Field(max_length=200)] | None = None
    view: AnalyticsView = "consumption"
    sort: Literal["branch", "-actual", "-cost", "-excess"] = "branch"
    limit: Annotated[int, Field(ge=1, le=100)] = 25
    offset: Annotated[int, Field(ge=0)] = 0


class SourceExportQuery(SourceAnalyticsQuery):
    format: Literal["csv", "xlsx"] = "csv"
    dataset: Literal["consumption", "branches", "readings", "peers"] = "consumption"


class SourceAnalyticsRowDTO(StrictDTO):
    branch_id: UUID
    source_branch_id: str
    settlement: str
    interval_id: str
    period_start: date
    period_end: date
    actual: str
    heated_area: str | None
    hdd: str | None
    usage_per_m2: str | None
    cost: str | None
    forecast: str | None
    upper_bound: str | None
    excess: str | None
    excess_cost: str | None
    forecast_status: ForecastAvailability
    anomaly_status: Literal["normal", "above_threshold", "unknown"]
    recommendation: str | None
    peers: SourcePeerDTO | None = None


class SourcePeriodStatsDTO(StrictDTO):
    month: str
    observed_count: int
    priced_count: int
    paired_count: int
    actual: str | None
    known_cost: str | None
    paired_actual: str | None
    forecast: str | None


class SourceComparisonDTO(StrictDTO):
    month: str | None
    matched_count: int
    actual: str | None
    baseline: str | None
    change_pct: str | None


class SourceAnalyticsDTO(StrictDTO):
    month: str
    resource: Resource
    unit: Literal["gcal", "kwh", "m3"]
    status: Literal["available", "missing", "resource_not_recorded"]
    forecast_status: ForecastAvailability
    months: list[str]
    branch_count: int
    summary: SourcePeriodStatsDTO
    dynamics: list[SourcePeriodStatsDTO]
    previous_month: SourceComparisonDTO
    previous_year: SourceComparisonDTO
    usage_per_m2: str | None
    intensity_count: int
    usage_per_m2_hdd: str | None
    weather_count: int
    anomaly_count: int | None
    known_excess_cost: str | None
    items: list[SourceAnalyticsRowDTO]
    total: int
    limit: int
    offset: int
    peer_based: bool = False
    peer_coverage: int | None = None
    peer_excess_share: str | None = None


class TerritoryPeerRowDTO(StrictDTO):
    id: UUID
    name: str
    score: str
    rank: int
    scored_branches: int
    registered_branches: int


class TerritoryPeersDTO(StrictDTO):
    status: Literal["available", "missing", "unsupported"]
    items: list[TerritoryPeerRowDTO]
    total: int
    limit: int
    offset: int
