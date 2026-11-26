from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from app.domain.access_scope import AccessScope
from app.domain.calculations import (
    ConsumptionReport,
    ResourceConsumptionRow,
    adjacent_months,
    build_consumption_report,
    calculate_delta,
    evaluate_branch_resource_month,
)
from app.domain.common import (
    BranchRecord,
    QualityStatus,
    ReadSnapshot,
    ResourceTypeRecord,
)
from app.domain.repository import UnitOfWork


@dataclass(frozen=True)
class PeriodComparison:
    current_month: str
    previous_month: str
    current_cost_rub: Decimal | None
    previous_cost_rub: Decimal | None
    current_known_total_rub: Decimal
    previous_known_total_rub: Decimal
    delta_abs_rub: Decimal | None
    delta_pct: Decimal | None
    current_quality: QualityStatus
    previous_quality: QualityStatus


class CalculationsService:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def build_consumption_report(
        self,
        scope: AccessScope,
        *,
        month: str,
        branch_id: UUID | None = None,
        region_id: UUID | None = None,
        settlement_id: UUID | None = None,
        resource_id: str | None = None,
        snapshot: ReadSnapshot | None = None,
    ) -> ConsumptionReport:
        active_snapshot = snapshot if snapshot is not None else self._uow.read_snapshot()
        return build_consumption_report(
            active_snapshot,
            scope,
            month=month,
            branch_id=branch_id,
            region_id=region_id,
            settlement_id=settlement_id,
            resource_id=resource_id,
        )

    def evaluate_branch_resource(
        self,
        branch: BranchRecord,
        resource_type: ResourceTypeRecord,
        month: str,
        *,
        snapshot: ReadSnapshot | None = None,
    ) -> ResourceConsumptionRow:
        active_snapshot = snapshot if snapshot is not None else self._uow.read_snapshot()
        return evaluate_branch_resource_month(branch, resource_type, month, active_snapshot)

    def build_period_comparison(
        self,
        scope: AccessScope,
        *,
        month: str,
        branch_id: UUID | None = None,
        region_id: UUID | None = None,
        settlement_id: UUID | None = None,
        resource_id: str | None = None,
        snapshot: ReadSnapshot | None = None,
    ) -> PeriodComparison:
        active_snapshot = snapshot if snapshot is not None else self._uow.read_snapshot()
        prev_month, _ = adjacent_months(month)
        current_report = build_consumption_report(
            active_snapshot,
            scope,
            month=month,
            branch_id=branch_id,
            region_id=region_id,
            settlement_id=settlement_id,
            resource_id=resource_id,
        )
        previous_report = build_consumption_report(
            active_snapshot,
            scope,
            month=prev_month,
            branch_id=branch_id,
            region_id=region_id,
            settlement_id=settlement_id,
            resource_id=resource_id,
        )
        delta_abs, delta_pct = calculate_delta(
            current_report.total_cost_rub,
            previous_report.total_cost_rub,
        )
        return PeriodComparison(
            current_month=month,
            previous_month=prev_month,
            current_cost_rub=current_report.total_cost_rub,
            previous_cost_rub=previous_report.total_cost_rub,
            current_known_total_rub=current_report.known_total_rub,
            previous_known_total_rub=previous_report.known_total_rub,
            delta_abs_rub=delta_abs,
            delta_pct=delta_pct,
            current_quality=current_report.quality,
            previous_quality=previous_report.quality,
        )
