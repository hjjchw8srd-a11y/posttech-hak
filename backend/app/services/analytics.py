from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import NAMESPACE_DNS, UUID, uuid5

from app.domain.access import (
    PermissionAction,
    authorize_role_action,
    resolve_scoped_branch_ids,
)
from app.domain.access_scope import AccessScope
from app.domain.calculations import (
    ConsumptionReport,
    adjacent_months,
    build_consumption_report,
    format_decimal_up_to_6,
    format_money_str,
    parse_month_ym,
    resolve_resource_type,
)
from app.domain.common import (
    QualityStatus,
    ReadSnapshot,
    RoleCode,
    TaskStatus,
    ValidationDomainError,
)
from app.domain.repository import UnitOfWork
from app.schemas.analytics import (
    AnomalyDTO,
    AttentionDTO,
    ConsumptionDTO,
    CostPartDTO,
    CostPeriodDTO,
    DashboardDTO,
    RecommendationDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.catalogs import ListPage
from app.services.recommendations import (
    METHOD_NAME,
    METHODOLOGY_VERSION,
    AnomalyCandidate,
    PeerBaselineResult,
    build_anomalies_and_recommendations,
    compute_peer_baselines,
)


@dataclass(frozen=True)
class _AnalyticsSlice:
    snapshot: ReadSnapshot
    filtered_branch_ids: frozenset[UUID]
    filtered_report: ConsumptionReport
    baselines: dict[tuple[UUID, UUID], PeerBaselineResult]
    candidates: list[AnomalyCandidate]


def _parse_sort_spec(sort: str | None, whitelist: set[str], default_sort: str) -> tuple[str, bool]:
    raw = sort.strip() if sort is not None else default_sort
    if not raw:
        raw = default_sort
    descending = raw.startswith("-")
    field = raw[1:] if descending else raw
    if field not in whitelist:
        raise ValidationDomainError("INVALID_SORT", f"Недопустимое поле сортировки: {field}.")
    return field, descending


def _sort_with_nulls_last(
    items: list[Any],
    *,
    value_fn: Callable[[Any], Any],
    tie_fn: Callable[[Any], Any],
    descending: bool,
) -> list[Any]:
    non_null: list[Any] = []
    nulls: list[Any] = []
    for item in items:
        if value_fn(item) is None:
            nulls.append(item)
        else:
            non_null.append(item)
    ordered_non_null = sorted(non_null, key=tie_fn)
    ordered_non_null = sorted(ordered_non_null, key=value_fn, reverse=descending)
    ordered_nulls = sorted(nulls, key=tie_fn)
    return [*ordered_non_null, *ordered_nulls]


class AnalyticsService:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def get_dashboard(
        self,
        auth: AuthenticatedContext,
        *,
        month: str,
        branch_id: UUID | None,
        region_id: UUID | None,
        settlement_id: UUID | None,
        resource_id: str | None,
        now: datetime,
    ) -> DashboardDTO:
        authorize_role_action(auth.scope, PermissionAction.ANALYTICS_READ)
        self._validate_not_future_month(month, now)
        snapshot = auth.snapshot
        sliced = self._evaluate_slice(
            snapshot,
            auth.scope,
            month=month,
            branch_id=branch_id,
            region_id=region_id,
            settlement_id=settlement_id,
            resource_id=resource_id,
        )
        report = sliced.filtered_report

        costs = [
            CostPartDTO(
                resource_id=part.resource_id,
                name=part.name,
                quantity=(
                    format_decimal_up_to_6(part.quantity) if part.quantity is not None else None
                ),
                unit=part.unit,
                cost_rub=format_money_str(part.cost_rub) if part.cost_rub is not None else None,
                known_total_rub=format_money_str(part.known_total_rub),
                quality=part.quality,
                reason=part.reason,
            )
            for part in report.resource_breakdown
        ]

        trailing_months = self._trailing_months(month, count=6)
        dynamics: list[CostPeriodDTO] = []
        for dyn_month in trailing_months:
            dyn_report = report if dyn_month == month else build_consumption_report(
                snapshot,
                auth.scope,
                month=dyn_month,
                branch_id=branch_id,
                region_id=region_id,
                settlement_id=settlement_id,
                resource_id=resource_id,
            )
            dynamics.append(
                CostPeriodDTO(
                    month=dyn_month,
                    cost_rub=(
                        format_money_str(dyn_report.total_cost_rub)
                        if dyn_report.total_cost_rub is not None
                        else None
                    ),
                    known_total_rub=format_money_str(dyn_report.known_total_rub),
                    quality=dyn_report.quality,
                )
            )

        anomalies_count = len(sliced.candidates)
        known_savings = [
            c.potential_saving_rub for c in sliced.candidates if c.potential_saving_rub is not None
        ]
        saving_known_sum = sum(known_savings, Decimal("0.00"))
        if anomalies_count == 0 or len(known_savings) == anomalies_count:
            potential_saving_str: str | None = format_money_str(saving_known_sum)
        else:
            potential_saving_str = None
        saving_known_str = format_money_str(saving_known_sum)

        overdue_by_branch: dict[UUID, int] = {}
        overdue_count = 0
        for task in snapshot.maintenance_tasks:
            if (
                task.archived_at is None
                and task.branch_id in sliced.filtered_branch_ids
                and task.status in (TaskStatus.PLANNED, TaskStatus.IN_PROGRESS)
                and task.due_at < now
            ):
                overdue_count += 1
                overdue_by_branch[task.branch_id] = overdue_by_branch.get(task.branch_id, 0) + 1

        attention = self._build_attention_items(
            snapshot,
            auth,
            sliced.filtered_branch_ids,
            report,
            sliced.candidates,
            overdue_by_branch,
        )

        return DashboardDTO(
            month=month,
            branch_count=len(sliced.filtered_branch_ids),
            total_cost_rub=(
                format_money_str(report.total_cost_rub)
                if report.total_cost_rub is not None
                else None
            ),
            known_total_rub=format_money_str(report.known_total_rub),
            complete_count=report.complete_count,
            total_count=report.expected_count,
            costs=costs,
            dynamics=dynamics,
            anomalies_count=anomalies_count,
            potential_saving_rub=potential_saving_str,
            saving_known_total_rub=saving_known_str,
            overdue_count=overdue_count,
            attention=attention,
            quality=report.quality,
            source_revision=snapshot.revision,
            methodology_version=METHODOLOGY_VERSION,
            is_demo=snapshot.is_demo,
        )

    def list_consumption(
        self,
        auth: AuthenticatedContext,
        *,
        month: str,
        branch_id: UUID | None,
        region_id: UUID | None,
        settlement_id: UUID | None,
        resource_id: str | None,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
        now: datetime,
    ) -> ListPage[ConsumptionDTO]:
        authorize_role_action(auth.scope, PermissionAction.ANALYTICS_READ)
        self._validate_not_future_month(month, now)
        _, descending = _parse_sort_spec(sort, {"branch_id"}, "branch_id")
        snapshot = auth.snapshot
        sliced = self._evaluate_slice(
            snapshot,
            auth.scope,
            month=month,
            branch_id=branch_id,
            region_id=region_id,
            settlement_id=settlement_id,
            resource_id=resource_id,
            include_candidates=False,
        )
        branches_by_id = {b.id: b for b in snapshot.branches}
        needle = q.strip().lower() if q else ""

        matching_rows = []
        for row in sliced.filtered_report.rows:
            if needle:
                baseline = sliced.baselines.get((row.branch_id, row.resource_type_id))
                comparison_reason = (
                    baseline.reason if baseline and baseline.expected is None else None
                )
                branch = branches_by_id.get(row.branch_id)
                haystack = " ".join(
                    part.lower()
                    for part in (
                        branch.postal_code if branch else "",
                        branch.address if branch else "",
                        row.resource_code,
                        row.resource_name,
                        row.quality.value,
                        row.reason or "",
                        comparison_reason or "",
                    )
                    if part
                )
                if needle not in haystack:
                    continue
            matching_rows.append(row)

        branch_order = -1 if descending else 1
        matching_rows.sort(
            key=lambda row: (branch_order * row.branch_id.int, row.resource_type_id.int)
        )

        rows: list[ConsumptionDTO] = []
        for row in matching_rows[offset : offset + limit]:
            baseline = sliced.baselines.get((row.branch_id, row.resource_type_id))
            expected_val = baseline.expected if baseline is not None else None
            deviation_val = baseline.deviation_pct if baseline is not None else None
            comparison_reason = (
                baseline.reason if baseline is not None and expected_val is None else None
            )
            reason = row.reason
            if reason is None and baseline and auth.scope.role_code == RoleCode.EMPLOYEE:
                reason = "peer_wider_area_band" if baseline.wider_area_band else baseline.reason
            rows.append(
                ConsumptionDTO(
                    branch_id=row.branch_id,
                    resource_id=str(row.resource_type_id),
                    month=row.month,
                    quantity=(
                        format_decimal_up_to_6(row.quantity) if row.quantity is not None else None
                    ),
                    cost_rub=(
                        format_money_str(row.cost_rub) if row.cost_rub is not None else None
                    ),
                    intensity_area=(
                        format_decimal_up_to_6(row.intensity_area)
                        if row.intensity_area is not None
                        else None
                    ),
                    intensity_visitors=(
                        format_decimal_up_to_6(row.intensity_visitors)
                        if row.intensity_visitors is not None
                        else None
                    ),
                    expected=(
                        format_decimal_up_to_6(expected_val)
                        if expected_val is not None
                        else None
                    ),
                    deviation_pct=(
                        format_decimal_up_to_6(deviation_val)
                        if deviation_val is not None
                        else None
                    ),
                    quality=row.quality,
                    reason=reason,
                    comparison_reason=comparison_reason,
                )
            )

        return ListPage(
            items=rows,
            total=len(matching_rows),
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
        )

    def list_anomalies(
        self,
        auth: AuthenticatedContext,
        *,
        month: str,
        branch_id: UUID | None,
        region_id: UUID | None,
        settlement_id: UUID | None,
        resource_id: str | None,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
        now: datetime,
    ) -> ListPage[AnomalyDTO]:
        authorize_role_action(auth.scope, PermissionAction.ANALYTICS_READ)
        self._validate_not_future_month(month, now)
        _, descending = _parse_sort_spec(sort, {"deviation_pct"}, "-deviation_pct")
        snapshot = auth.snapshot
        sliced = self._evaluate_slice(
            snapshot,
            auth.scope,
            month=month,
            branch_id=branch_id,
            region_id=region_id,
            settlement_id=settlement_id,
            resource_id=resource_id,
        )
        branches_by_id = {b.id: b for b in snapshot.branches}
        needle = q.strip().lower() if q else ""

        filtered: list[AnomalyCandidate] = []
        for item in sliced.candidates:
            if needle:
                branch = branches_by_id.get(item.branch_id)
                haystack = " ".join(
                    part.lower()
                    for part in (
                        branch.postal_code if branch else "",
                        branch.address if branch else "",
                        item.resource_code,
                        item.problem,
                    )
                    if part
                )
                if needle not in haystack:
                    continue
            filtered.append(item)

        ordered = _sort_with_nulls_last(
            filtered,
            value_fn=lambda item: item.deviation_pct,
            tie_fn=lambda item: str(item.id),
            descending=descending,
        )
        total = len(ordered)
        page_items = [
            AnomalyDTO(
                id=item.id,
                branch_id=item.branch_id,
                resource_id=item.resource_id,
                month=item.month,
                observed=format_decimal_up_to_6(item.observed),
                expected=format_decimal_up_to_6(item.expected),
                deviation_pct=format_decimal_up_to_6(item.deviation_pct),
                method=METHOD_NAME,
                source_revision=item.source_revision,
                quality=item.quality,
            )
            for item in ordered[offset : offset + limit]
        ]
        return ListPage(
            items=page_items,
            total=total,
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
        )

    def list_recommendations(
        self,
        auth: AuthenticatedContext,
        *,
        month: str,
        branch_id: UUID | None,
        region_id: UUID | None,
        settlement_id: UUID | None,
        resource_id: str | None,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
        now: datetime,
    ) -> ListPage[RecommendationDTO]:
        authorize_role_action(auth.scope, PermissionAction.ANALYTICS_READ)
        self._validate_not_future_month(month, now)
        _, descending = _parse_sort_spec(sort, {"potential_saving_rub"}, "-potential_saving_rub")
        snapshot = auth.snapshot
        sliced = self._evaluate_slice(
            snapshot,
            auth.scope,
            month=month,
            branch_id=branch_id,
            region_id=region_id,
            settlement_id=settlement_id,
            resource_id=resource_id,
        )
        branches_by_id = {b.id: b for b in snapshot.branches}
        needle = q.strip().lower() if q else ""

        filtered: list[AnomalyCandidate] = []
        for item in sliced.candidates:
            if needle:
                branch = branches_by_id.get(item.branch_id)
                haystack = " ".join(
                    part.lower()
                    for part in (
                        branch.postal_code if branch else "",
                        branch.address if branch else "",
                        item.resource_code,
                        item.problem,
                        item.hypothesis,
                        item.action,
                        item.reason or "",
                    )
                    if part
                )
                if needle not in haystack:
                    continue
            filtered.append(item)

        ordered = _sort_with_nulls_last(
            filtered,
            value_fn=lambda item: item.potential_saving_rub,
            tie_fn=lambda item: str(
                uuid5(NAMESPACE_DNS, f"postcode:recommendation:{item.anomaly_key}")
            ),
            descending=descending,
        )
        total = len(ordered)
        page_items = [
            RecommendationDTO(
                id=uuid5(NAMESPACE_DNS, f"postcode:recommendation:{item.anomaly_key}"),
                anomaly_key=item.anomaly_key,
                branch_id=item.branch_id,
                resource_id=item.resource_id,
                month=item.month,
                problem=item.problem,
                observed=format_decimal_up_to_6(item.observed),
                expected=format_decimal_up_to_6(item.expected),
                deviation_pct=format_decimal_up_to_6(item.deviation_pct),
                hypothesis=item.hypothesis,
                action=item.action,
                potential_saving_rub=(
                    format_money_str(item.potential_saving_rub)
                    if item.potential_saving_rub is not None
                    else None
                ),
                formula=item.formula,
                assumptions=list(item.assumptions),
                reason=item.reason,
                method_version=METHODOLOGY_VERSION,
                source_revision=item.source_revision,
                quality=item.quality,
            )
            for item in ordered[offset : offset + limit]
        ]
        return ListPage(
            items=page_items,
            total=total,
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
        )

    @staticmethod
    def _validate_not_future_month(month: str, now: datetime) -> None:
        year, mon = parse_month_ym(month)
        if (year, mon) > (now.year, now.month):
            raise ValidationDomainError(
                "FUTURE_PERIOD",
                "Аналитика недоступна для будущего расчётного месяца.",
            )

    @staticmethod
    def _trailing_months(month: str, *, count: int) -> list[str]:
        months = [month]
        cursor = month
        for _ in range(count - 1):
            prev_month, _ = adjacent_months(cursor)
            if prev_month < "1970-01":
                break
            months.append(prev_month)
            cursor = prev_month
        months.reverse()
        return months

    @staticmethod
    def _evaluate_slice(
        snapshot: ReadSnapshot,
        scope: AccessScope,
        *,
        month: str,
        branch_id: UUID | None,
        region_id: UUID | None,
        settlement_id: UUID | None,
        resource_id: str | None,
        include_candidates: bool = True,
    ) -> _AnalyticsSlice:
        filtered_branch_ids = resolve_scoped_branch_ids(
            scope,
            snapshot,
            region_id=region_id,
            settlement_id=settlement_id,
            branch_id=branch_id,
            include_archived=False,
        )
        resolve_resource_type(snapshot, resource_id)

        peer_scope = scope
        employee_branch_id = (
            scope.primary_branch_id if scope.role_code == RoleCode.EMPLOYEE else None
        )
        if employee_branch_id in filtered_branch_ids:
            own_branch = next(
                branch for branch in snapshot.branches if branch.id == employee_branch_id
            )
            if own_branch.network_id is not None:
                peer_scope = replace(
                    scope,
                    allowed_branch_ids=frozenset(
                        branch.id
                        for branch in snapshot.branches
                        if branch.network_id == own_branch.network_id and branch.archived_at is None
                    ),
                )
        full_scoped_report = build_consumption_report(
            snapshot,
            peer_scope,
            month=month,
            resource_id=resource_id,
        )
        baselines = compute_peer_baselines(
            list(full_scoped_report.rows),
            snapshot,
            wider_area_for=employee_branch_id,
        )

        filtered_report = full_scoped_report
        if peer_scope is not scope or any(
            value is not None for value in (branch_id, region_id, settlement_id)
        ):
            filtered_report = build_consumption_report(
                snapshot,
                scope,
                month=month,
                branch_id=branch_id,
                region_id=region_id,
                settlement_id=settlement_id,
                resource_id=resource_id,
            )
        candidates = build_anomalies_and_recommendations(
            list(filtered_report.rows),
            baselines,
            snapshot.revision,
        ) if include_candidates else []
        return _AnalyticsSlice(
            snapshot=snapshot,
            filtered_branch_ids=filtered_branch_ids,
            filtered_report=filtered_report,
            baselines={
                key: baseline
                for key, baseline in baselines.items()
                if key[0] in filtered_branch_ids
            },
            candidates=candidates,
        )

    @staticmethod
    def _build_attention_items(
        snapshot: ReadSnapshot,
        auth: AuthenticatedContext,
        filtered_branch_ids: frozenset[UUID],
        report: ConsumptionReport,
        candidates: list[AnomalyCandidate],
        overdue_by_branch: dict[UUID, int],
    ) -> list[AttentionDTO]:
        branches_by_id = {b.id: b for b in snapshot.branches}
        anomaly_branches = {item.branch_id for item in candidates}
        data_issue_reason: dict[UUID, str] = {}
        for row in report.rows:
            if row.quality != QualityStatus.COMPLETE and row.branch_id not in data_issue_reason:
                data_issue_reason[row.branch_id] = row.reason or "incomplete_data"

        attention_ids = (
            set(anomaly_branches) | set(overdue_by_branch.keys()) | set(data_issue_reason.keys())
        ) & set(filtered_branch_ids)

        def sort_key(bid: UUID) -> tuple[int, str, str]:
            has_anom = 0 if bid in anomaly_branches else 1
            has_overdue = 0 if bid in overdue_by_branch else 1
            branch = branches_by_id[bid]
            return (has_anom * 2 + has_overdue, branch.postal_code, str(bid))

        items: list[AttentionDTO] = []
        for bid in sorted(attention_ids, key=sort_key)[:10]:
            branch = branches_by_id[bid]
            if bid in anomaly_branches:
                reason = "anomaly_detected"
            elif bid in overdue_by_branch:
                reason = "overdue_maintenance"
            else:
                reason = data_issue_reason[bid]
            items.append(
                AttentionDTO(
                    branch_id=bid,
                    postal_code=branch.postal_code,
                    reason=reason,
                    can_open=auth.scope.allows_branch_id(bid),
                )
            )
        return items
