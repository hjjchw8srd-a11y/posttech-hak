from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Resource = Literal["electricity", "heat", "water", "gas"]
ActionKind = Literal["maintain", "replace", "install", "observe"]
Month = Annotated[
    str, StringConstraints(pattern=r"^(?:19[7-9][0-9]|20[0-9]{2}|21[0-9]{2})-(?:0[1-9]|1[0-2])$")
]
Money = Annotated[Decimal, Field(ge=0, le=1_000_000_000)]
Quantity = Annotated[Decimal, Field(ge=0, le=1_000_000_000)]
Target = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1400)]
Monthly = Annotated[list[Quantity], Field(min_length=12, max_length=12)]
QuoteStatus = Literal[
    "profitable",
    "conditional",
    "unprofitable",
    "break_even",
    "not_within_term",
    "missing",
    "inapplicable",
]


class ImprovementModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PriceRange(ImprovementModel):
    low: Money
    high: Money


class CatalogSource(ImprovementModel):
    article: Literal["equipment", "installation", "specification"]
    label: str
    url: str
    region: str
    checked_on: date
    vat: str = "По условиям предложения"


class CatalogParameter(ImprovementModel):
    key: str
    label: str
    unit: str


class ImprovementItem(ImprovementModel):
    id: str
    title: str
    unit: str
    application: str
    method: Literal["power", "flow", "boiler", "infiltration", "metered", "monitor"]
    parameters: tuple[CatalogParameter, ...]
    resources: tuple[Resource, ...]
    equipment_type: str
    interaction: str
    alternative: str | None = None
    heating_based: bool = False
    gas_required: bool = False
    electricity_required: bool = False
    affects_other_resources: bool = False
    equipment_rub: PriceRange
    installation_rub: PriceRange
    life_years: int
    life_range_years: tuple[int, int]
    annual_service_rub: Money | None = None
    estimate_status: Literal["demo_estimate"] = "demo_estimate"
    sources: tuple[CatalogSource, ...] = ()


class ImprovementCatalog(ImprovementModel):
    version: str
    items: list[ImprovementItem]


class MeteredEffect(ImprovementModel):
    resource: Resource
    before: Monthly
    after: Monthly


class Tier(ImprovementModel):
    up_to: Quantity | None = None
    price: Money


class MonthlyTariff(ImprovementModel):
    kind: Literal["linear", "fixed", "tiers"]
    unit_price: Money | None = None
    fixed_rub: Money = Decimal(0)
    tiers: Annotated[list[Tier], Field(max_length=20)] = []
    reference: Note = "Условия, введённые в расчёт"

    @model_validator(mode="after")
    def validate_prices(self):
        if self.kind == "linear" and self.unit_price is None:
            raise ValueError("Для линейного тарифа нужна ставка.")
        if self.kind == "tiers":
            limits = [tier.up_to for tier in self.tiers[:-1]]
            if (
                len(self.tiers) < 2
                or self.tiers[-1].up_to is not None
                or any(limit is None or limit <= 0 for limit in limits)
                or limits != sorted(set(limits))
            ):
                raise ValueError("Задайте возрастающие границы ступеней и последнюю без границы.")
        return self


class ResourceTariff(ImprovementModel):
    rate: MonthlyTariff | None = None
    months: dict[Annotated[int, Field(ge=1, le=12)], MonthlyTariff] = {}


class MeasureBudget(ImprovementModel):
    equipment_rub: Money | None = None
    installation_rub: Money | None = None
    related_rub: Money = Decimal(0)
    annual_service_rub: Money | None = None
    reference_rub: Money = Decimal(0)
    life_months: Annotated[int, Field(ge=1, le=600)] | None = None
    service_interval_months: Annotated[int, Field(ge=1, le=120)] = 12
    repeat: bool = False
    incomplete: bool = False


class MeasureInput(ImprovementModel):
    catalog_id: str | None = Field(default=None, pattern=r"^\d{2}$")
    action: ActionKind = "install"
    target: Target
    equipment_id: UUID | None = None
    quantity: Annotated[Decimal, Field(gt=0, le=100_000)] = Decimal(1)
    planned_on: date | None = None
    reason: Note = ""
    budget: MeasureBudget = Field(default_factory=MeasureBudget)
    parameters: dict[Annotated[str, StringConstraints(max_length=45)], Quantity] = Field(
        default_factory=dict, max_length=24
    )
    monthly_weights: Monthly | None = None
    effects: Annotated[list[MeteredEffect], Field(max_length=4)] = []
    heating_resource: Literal["heat", "gas", "electricity"] | None = None
    ancillary_reviewed: bool = False
    compatibility_confirmed: bool = False


class EstimateInput(ImprovementModel):
    start_month: Month
    horizon_months: Annotated[int, Field(ge=12, le=360)] = 120
    lease_months: Annotated[int, Field(ge=1, le=360)] | None = None
    discount_rate: Annotated[Decimal, Field(ge=0, le=1)] = Decimal(".08")
    budget_limit_rub: Money | None = None
    tariffs: dict[Resource, ResourceTariff] = {}
    billing_baselines: dict[Resource, Monthly] = {}
    measures: Annotated[list[MeasureInput], Field(min_length=1, max_length=20)]


class MeasureCost(ImprovementModel):
    equipment: Decimal
    installation: Decimal
    related: Decimal
    annual_service: Decimal
    total: Decimal
    reference: Decimal
    life_months: int
    provisional: bool


class ResourceEffect(ImprovementModel):
    resource: Resource
    before: Decimal
    after: Decimal
    savings: Decimal


class MonthlyEffect(ImprovementModel):
    month: str
    resources: list[ResourceEffect]
    net_rub: Decimal | None


class FinancialScenario(ImprovementModel):
    name: Literal["conservative", "base", "optimistic"]
    annual_net_rub: Decimal | None = None
    horizon_npv_rub: Decimal | None = None
    payback_months: int | None = None
    investment_rub: Decimal


class QuoteLine(ImprovementModel):
    catalog_id: str | None
    title: str
    target: str
    status: QuoteStatus
    reasons: list[str]
    cost: MeasureCost
    effects: list[ResourceEffect]
    scenarios: list[FinancialScenario]
    break_even_hours: Decimal | None = None


class Estimate(ImprovementModel):
    catalog_version: str
    start_month: Month
    horizon_months: int
    discount_rate: Decimal
    status: QuoteStatus
    reasons: list[str]
    lines: list[QuoteLine]
    scenarios: list[FinancialScenario]
    first_year: list[MonthlyEffect]
    tariffs: dict[Resource, ResourceTariff]
    investment_rub: Decimal
    within_budget: bool | None


class ClosureAlternative(ImprovementModel):
    capital_rub: Money
    annual_cost_rub: Money
    annual_contribution_rub: Money


class TransferAlternative(ImprovementModel):
    destination_id: UUID
    exit_rub: Money
    move_rub: Money
    lease_obligations_rub: Money
    annual_remaining_cost_rub: Money
    annual_destination_cost_rub: Money
    annual_retained_contribution_rub: Money
    conservative_extra_cost_rub: Money
    monthly_capacity: int = Field(ge=0)
    travel_minutes: int = Field(ge=0, le=1440)
    max_travel_minutes: int = Field(ge=0, le=1440)
    preserves_services: bool
    accessible: bool
    mandatory_presence: bool


class ClosureInput(ImprovementModel):
    month: Month
    horizon_years: int = Field(default=5, ge=1, le=30)
    discount_rate: Annotated[Decimal, Field(ge=0, le=1)] = Decimal(".08")
    keep: ClosureAlternative | None = None
    improve: ClosureAlternative | None = None
    relocate: ClosureAlternative | None = None
    improve_unavailable_reason: Note = ""
    relocate_unavailable_reason: Note = ""
    transfer: TransferAlternative | None = None


class ClosureResult(ImprovementModel):
    status: Literal["investigate", "review_closure", "keep", "blocked"]
    reasons: list[str]
    scores_rub: dict[str, Decimal]
    full_months: int
    peak_monthly_visitors: int | None = None
    screen_percentiles: tuple[Decimal, Decimal] | None = None
    destination: str | None = None
