from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, model_validator

from app.schemas.improvements import (
    Estimate,
    EstimateInput,
    ImprovementModel,
    Money,
    Month,
    Note,
    Quantity,
    Resource,
    ResourceTariff,
    Target,
)
from app.schemas.service_requests import ServiceRequestDTO


class MonthlyRegime(ImprovementModel):
    month: Month
    opening_hours: Annotated[Decimal, Field(ge=0, le=744)] | None = None
    hdd: Quantity | None = None
    source: Target
    note: Note = ""


class TechnicalProfile(ImprovementModel):
    hot_water: Literal["unknown", "none", "central", "gas", "electric"] = "unknown"
    heating_billing: Literal["unknown", "metered", "fixed"] = "unknown"
    lease_months: Annotated[int, Field(ge=1, le=360)] | None = None
    deviation_pct: dict[Resource, Annotated[Decimal, Field(ge=5, le=100)]] = Field(
        default_factory=dict
    )
    regimes: Annotated[list[MonthlyRegime], Field(max_length=60)] = Field(default_factory=list)
    note: Note = ""

    @model_validator(mode="after")
    def unique_months(self):
        if len({item.month for item in self.regimes}) != len(self.regimes):
            raise ValueError("Укажите один набор условий на месяц.")
        return self


class ProfileView(ImprovementModel):
    profile: TechnicalProfile
    version: int


MeasureKey = Literal[
    "filter_pressure_pa",
    "airflow_m3h",
    "unoccupied_water_m3h",
    "temperature_c",
    "lighting_outside_hours",
]


class InspectionMeasurement(ImprovementModel):
    key: MeasureKey
    value: Annotated[Decimal, Field(ge=-80, le=1_000_000)]
    reference: Quantity | None = None


class InspectionInput(ImprovementModel):
    equipment_id: UUID | None = None
    observed_at: AwareDatetime
    condition: Literal["normal", "degraded", "fault", "unknown"]
    note: Note = ""
    measurements: Annotated[list[InspectionMeasurement], Field(max_length=10)] = Field(
        default_factory=list
    )
    photo_id: UUID | None = None

    @model_validator(mode="after")
    def check_measurements(self):
        if len({row.key for row in self.measurements}) != len(self.measurements):
            raise ValueError("Введите один замер каждого вида.")
        if any(row.value < 0 and row.key != "temperature_c" for row in self.measurements):
            raise ValueError("Отрицательное значение допустимо для температуры.")
        return self


class InspectionView(ImprovementModel):
    id: UUID
    inspection: InspectionInput


class EquipmentChoice(ImprovementModel):
    id: UUID
    name: str
    type_code: str
    installed_on: str | None


class ResourcePoint(ImprovementModel):
    month: Month
    actual: Decimal | None = None
    source: Literal["receipt", "meter", "dataset", "missing"] = "missing"
    disagree_quantity: Decimal | None = None
    expected: Decimal | None = None
    expected_source: str | None = None
    lower: Decimal | None = None
    upper: Decimal | None = None
    cost_rub: Decimal | None = None
    unit_price: Decimal | None = None
    flags: list[str] = Field(default_factory=list)
    visitors: int | None = None
    opening_hours: Decimal | None = None
    hdd: Decimal | None = None
    equipment_adjustment: Decimal = Decimal(0)
    driver_source: str | None = None


class ForecastValidation(ImprovementModel):
    observations: int = 0
    mae: Decimal | None = None
    seasonal_mae: Decimal | None = None
    interval_count: int = 0
    interval_coverage: Decimal | None = None


class PeerContext(ImprovementModel):
    count: int
    expected: Decimal | None
    month: str | None
    synthetic_possible: bool


class TechnicalSignal(ImprovementModel):
    key: str
    resource: Resource
    state: Literal["hypothesis", "measured", "scheduled"]
    title: str
    detail: str
    next_step: str
    equipment_id: UUID | None = None
    evidence_at: datetime | None = None


class ResourceDiagnosis(ImprovementModel):
    resource: Resource
    unit: str
    points: list[ResourcePoint]
    status: Literal[
        "missing", "first_receipt", "insufficient_history", "normal", "watch", "decline"
    ]
    validation: ForecastValidation
    peers: PeerContext | None = None


class TechnicalWork(ImprovementModel):
    id: UUID
    title: str
    due_at: datetime
    status: str
    recurring: bool
    overdue: bool


class EngineeringDiagnosis(ImprovementModel):
    branch_id: UUID
    month: Month
    latest_month: str | None
    priority: Literal["normal", "inspect", "urgent"]
    rule_version: str
    evaluated_at: datetime
    resources: list[ResourceDiagnosis]
    signals: list[TechnicalSignal]
    equipment: list[EquipmentChoice]
    inspections: list[InspectionView]
    profile: ProfileView
    works: list[TechnicalWork]
    markers: dict[str, list[str]]
    tariffs: dict[Resource, ResourceTariff]


class EngineeringBranchSummary(ImprovementModel):
    id: UUID
    postal_code: str
    address: str
    latest_month: str | None
    work_count: int
    overdue_count: int
    declining: list[Resource] = Field(default_factory=list)


class EngineeringBranchList(ImprovementModel):
    items: list[EngineeringBranchSummary]
    total: int


class PlanInput(ImprovementModel):
    title: Target
    assessment_month: Month
    estimate: EstimateInput


class PlanLink(ImprovementModel):
    index: int
    request_id: UUID
    request: ServiceRequestDTO | None = None


class PlanState(ImprovementModel):
    plan: PlanInput
    calculation: Estimate
    links: list[PlanLink] = Field(default_factory=list)


class PlanView(PlanState):
    id: UUID
    version: int
    branch_id: UUID
    created_at: datetime


class EffectSummary(ImprovementModel):
    resource: Resource
    month: Month
    actual: Decimal
    expected_without: Decimal
    saved_quantity: Decimal
    estimated_rub: Decimal | None
    interval_low: Decimal | None
    interval_high: Decimal | None


class VerifiedPlanEffect(ImprovementModel):
    completed: int
    actual_cost_rub: Money | None
    predicted_annual_rub: Decimal | None
    comparable_months: int
    effects: list[EffectSummary]
    warnings: list[str]


class RecommendationOption(ImprovementModel):
    estimate: Estimate
    inputs: EstimateInput


class RecommendationSet(ImprovementModel):
    candidates: list[RecommendationOption]
    compared_packages: list[Estimate]
    considered: int
