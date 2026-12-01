from typing import Literal
from uuid import UUID

from pydantic import Field

from app.domain.common import AnalyticKind, QualityStatus, ResourceUnit
from app.schemas.custom_fields import StrictDTO


class CostPartDTO(StrictDTO):
    resource_id: str
    name: str
    quantity: str | None
    unit: ResourceUnit
    cost_rub: str | None
    known_total_rub: str
    quality: QualityStatus
    reason: str | None


class CostPeriodDTO(StrictDTO):
    month: str
    cost_rub: str | None
    known_total_rub: str
    quality: QualityStatus


class AttentionDTO(StrictDTO):
    branch_id: UUID
    postal_code: str
    reason: str | None
    can_open: bool


class DashboardDTO(StrictDTO):
    month: str
    branch_count: int = Field(ge=0)
    total_cost_rub: str | None
    known_total_rub: str
    complete_count: int = Field(ge=0)
    total_count: int = Field(ge=0)
    costs: list[CostPartDTO]
    dynamics: list[CostPeriodDTO]
    anomalies_count: int = Field(ge=0)
    potential_saving_rub: str | None
    saving_known_total_rub: str | None
    overdue_count: int = Field(ge=0)
    attention: list[AttentionDTO]
    quality: QualityStatus
    source_revision: int = Field(ge=0)
    methodology_version: str
    is_demo: bool


class ConsumptionDTO(StrictDTO):
    branch_id: UUID
    resource_id: str
    month: str
    quantity: str | None
    cost_rub: str | None
    intensity_area: str | None
    intensity_visitors: str | None
    expected: str | None
    deviation_pct: str | None
    quality: QualityStatus
    reason: str | None
    comparison_reason: str | None = None


class ConsumptionListDTO(StrictDTO):
    items: list[ConsumptionDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


class AnomalyDTO(StrictDTO):
    id: UUID
    branch_id: UUID
    resource_id: str
    month: str
    observed: str
    expected: str
    deviation_pct: str
    method: str
    source_revision: int = Field(ge=0)
    quality: QualityStatus


class AnomalyListDTO(StrictDTO):
    items: list[AnomalyDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


class RecommendationDTO(StrictDTO):
    id: UUID
    anomaly_key: str
    branch_id: UUID
    resource_id: str
    month: str
    problem: str
    observed: str
    expected: str | None
    deviation_pct: str | None
    hypothesis: str
    action: str
    potential_saving_rub: str | None
    formula: str
    assumptions: list[str]
    reason: str | None
    method_version: str
    source_revision: int = Field(ge=0)
    quality: QualityStatus


class RecommendationListDTO(StrictDTO):
    items: list[RecommendationDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


BenefitTariffStatus = Literal["single", "fixed", "not_billed", "changed", "missing"]


class BenefitDTO(StrictDTO):
    branch_label: str
    resource: AnalyticKind
    resource_name: str
    unit: str
    month: str
    mode: Literal["actual", "forecast"]
    is_demo: bool
    quantity: str | None
    expected: str | None
    excess: str | None
    tariff: str | None
    tariff_status: BenefitTariffStatus
    amount_rub: str | None
    saving_rub: str | None
    fraction_pct: int = Field(ge=0, le=100)
    peer_count: int = Field(ge=0)
    leader_label: str | None
    denominator: str
    reason: str | None
    hypothesis: str | None
    action: str | None
    evidence: str | None


class BenefitListDTO(StrictDTO):
    items: list[BenefitDTO]


class BenefitPeriodDTO(StrictDTO):
    month: str
    has_actual: bool
