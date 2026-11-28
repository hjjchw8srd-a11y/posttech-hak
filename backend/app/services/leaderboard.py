from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from app.domain.access import (
    PermissionAction,
    authorize_role_action,
    build_scope_label,
    resolve_scoped_branch_ids,
)
from app.domain.access_scope import AccessScope
from app.domain.calculations import (
    ResourceConsumptionRow,
    evaluate_branch_resource_month,
    format_decimal_up_to_6,
    month_period_bounds_utc,
    parse_month_ym,
    resolve_resource_type,
    same_month_previous_year,
)
from app.domain.clock import Clock
from app.domain.common import (
    AnalyticKind,
    BranchRecord,
    BranchTypeRecord,
    NotFoundError,
    ReadSnapshot,
    RegionRecord,
    ResourceTypeRecord,
    SettlementRecord,
    UserRecord,
    ValidationDomainError,
)
from app.domain.reporting import ReportColumn, ReportQuery, ReportTable
from app.domain.repository import UnitOfWork
from app.schemas.leaderboard import (
    ExcludedReasonDTO,
    LeaderboardDirection,
    LeaderboardDTO,
    LeaderboardLevel,
    LeaderboardMetric,
    MethodologyDTO,
    RankRowDTO,
)
from app.services.analytics import AnalyticsService
from app.services.auth import AuthenticatedContext
from app.services.recommendations import (
    MIN_COHORT_GROUP_SIZE,
    MIN_PEERS,
    STANDARD_ANALYTIC_KINDS,
    CohortSignature,
    build_branch_cohort,
    compute_median,
    format_cohort_label,
    row_eligibility_reason,
    row_unit_intensity,
)

LEADERBOARD_METHODOLOGY_VERSION = "2"

LEVEL_MAP: dict[str, LeaderboardLevel] = {
    "country": "country",
    "region": "region",
    "city": "city",
}
METRIC_MAP: dict[str, LeaderboardMetric] = {
    "intensity_area": "intensity_area",
    "intensity_visitors": "intensity_visitors",
    "reduction_pct": "reduction_pct",
    "deviation_pct": "deviation_pct",
}


@dataclass(frozen=True)
class _MetricCandidate:
    branch: BranchRecord
    settlement_name: str
    score: Decimal


@dataclass(frozen=True)
class _GroupEvaluation:
    status: str
    ranked_rows: list[RankRowDTO]
    exact_scores: dict[UUID, Decimal]
    eligible_ids: set[UUID]
    eligible_count: int
    excluded_count: int
    excluded_reasons: dict[str, int]
    excluded_by_branch: dict[UUID, str]


class LeaderboardService:
    def __init__(self, uow: UnitOfWork | None = None) -> None:
        self._uow = uow

    def get_methodology(self, auth: AuthenticatedContext) -> MethodologyDTO:
        authorize_role_action(auth.scope, PermissionAction.LEADERBOARD_READ)
        return MethodologyDTO(
            version=int(LEADERBOARD_METHODOLOGY_VERSION),
            description=(
                "Рейтинг сопоставляет отделения только внутри одной группы аналогов "
                "(тип отделения, климатическая зона, тип отопления, режим работы и площадь) "
                "при наличии минимум 5 допустимых отделений и полных фактических показаний. "
                "Места идут последовательно; при равных значениях порядок определяется "
                "индексом и ID отделения."
            ),
            min_group_size=MIN_COHORT_GROUP_SIZE,
            min_peers=MIN_PEERS,
            metrics=[
                "intensity_area",
                "intensity_visitors",
                "reduction_pct",
                "deviation_pct",
            ],
        )

    def get_leaderboard(
        self,
        auth: AuthenticatedContext,
        *,
        level: LeaderboardLevel,
        month: str,
        resource_id: str,
        metric: LeaderboardMetric,
        cohort_branch_id: UUID,
        region_id: UUID | None,
        settlement_id: UUID | None,
        direction: LeaderboardDirection,
        q: str | None,
        limit: int,
        offset: int,
        now: datetime,
    ) -> LeaderboardDTO:
        authorize_role_action(auth.scope, PermissionAction.LEADERBOARD_READ)
        return self.build_from_snapshot(
            auth.snapshot,
            auth.scope,
            user=auth.user,
            level=level,
            month=month,
            resource_id=resource_id,
            metric=metric,
            cohort_branch_id=cohort_branch_id,
            region_id=region_id,
            settlement_id=settlement_id,
            direction=direction,
            q=q,
            limit=limit,
            offset=offset,
            now=now,
        )

    def build_from_snapshot(
        self,
        snapshot: ReadSnapshot,
        scope: AccessScope,
        *,
        user: UserRecord | None,
        level: LeaderboardLevel,
        month: str,
        resource_id: str,
        metric: LeaderboardMetric,
        cohort_branch_id: UUID,
        region_id: UUID | None,
        settlement_id: UUID | None,
        direction: LeaderboardDirection,
        q: str | None,
        limit: int,
        offset: int,
        now: datetime,
    ) -> LeaderboardDTO:
        parse_month_ym(month)
        self._validate_level_geography(level, region_id, settlement_id)
        scoped_geo_branch_ids = resolve_scoped_branch_ids(
            scope,
            snapshot,
            region_id=region_id,
            settlement_id=settlement_id,
            branch_id=None,
            include_archived=False,
        )
        cohort_branch = next(
            (b for b in snapshot.branches if b.id == cohort_branch_id and b.archived_at is None),
            None,
        )
        if cohort_branch is None or not scope.allows_branch_id(cohort_branch_id):
            raise NotFoundError("NOT_FOUND", "Эталонное отделение кохорты не найдено.")

        target_resource = resolve_resource_type(snapshot, resource_id)
        if target_resource is None:
            raise NotFoundError("NOT_FOUND", "Тип ресурса не найден.")
        self._validate_metric_resource(metric, target_resource)
        self._assert_period_closed(snapshot, month, now)

        branch_types_by_id = {bt.id: bt for bt in snapshot.branch_types}
        settlements_by_id = {s.id: s for s in snapshot.settlements}
        regions_by_id = {r.id: r for r in snapshot.regions}
        cohort_sig = build_branch_cohort(
            cohort_branch, branch_types_by_id, settlements_by_id, regions_by_id
        )
        cohort_label = (
            format_cohort_label(cohort_sig)
            if cohort_sig is not None
            else "Неполные характеристики кохорты"
        )
        scope_label = self._resolve_scope_label(
            snapshot,
            scope,
            user=user,
            level=level,
            region_id=region_id,
            settlement_id=settlement_id,
            regions_by_id=regions_by_id,
            settlements_by_id=settlements_by_id,
        )

        cohort_candidates = self._select_cohort_candidates(
            snapshot,
            scoped_geo_branch_ids,
            cohort_sig,
            branch_types_by_id,
            settlements_by_id,
            regions_by_id,
        )

        current_eval = self._evaluate_group(
            snapshot,
            scope,
            cohort_candidates,
            target_resource,
            month,
            metric,
            settlements_by_id,
            branch_types_by_id,
            regions_by_id,
        )

        rows_with_history: list[RankRowDTO] = []
        if current_eval.status == "complete":
            prev_month = same_month_previous_year(month)
            prev_eval = self._evaluate_group(
                snapshot,
                scope,
                cohort_candidates,
                target_resource,
                prev_month,
                metric,
                settlements_by_id,
                branch_types_by_id,
                regions_by_id,
            )
            comparable = (
                prev_eval.status == "complete"
                and prev_eval.eligible_ids == current_eval.eligible_ids
            )
            prev_ranks = {row.branch_id: row.rank for row in prev_eval.ranked_rows}
            for row in current_eval.ranked_rows:
                if comparable and row.branch_id in prev_ranks:
                    prev_rank = prev_ranks[row.branch_id]
                    rows_with_history.append(
                        RankRowDTO(
                            branch_id=row.branch_id,
                            postal_code=row.postal_code,
                            settlement_name=row.settlement_name,
                            score=row.score,
                            rank=row.rank,
                            previous_rank=prev_rank,
                            delta_rank=prev_rank - row.rank,
                            history_reason=None,
                            can_open=row.can_open,
                        )
                    )
                else:
                    rows_with_history.append(row)

        if direction == "attention" and rows_with_history:
            descending_attention = metric != "reduction_pct"
            score_by_id = current_eval.exact_scores
            ordered_rows = sorted(
                rows_with_history,
                key=lambda item: (item.postal_code, str(item.branch_id)),
            )
            ordered_rows = sorted(
                ordered_rows,
                key=lambda item: score_by_id[item.branch_id],
                reverse=descending_attention,
            )
        else:
            ordered_rows = rows_with_history

        by_branch_id = {row.branch_id: row for row in ordered_rows}
        my_entry, my_entry_reason = self._resolve_my_entry(
            scope=scope,
            by_branch_id=by_branch_id,
            scoped_geo_branch_ids=scoped_geo_branch_ids,
            excluded_by_branch=current_eval.excluded_by_branch,
            group_status=current_eval.status,
        )

        needle = q.strip().lower() if q else ""
        if needle:
            filtered_rows = [
                row
                for row in ordered_rows
                if needle in row.postal_code.lower() or needle in row.settlement_name.lower()
            ]
        else:
            filtered_rows = ordered_rows

        excluded_reasons = [
            ExcludedReasonDTO(code=code, count=count)
            for code, count in sorted(
                current_eval.excluded_reasons.items(), key=lambda pair: (-pair[1], pair[0])
            )
        ]

        total = len(filtered_rows)
        paged_rows = filtered_rows[offset : offset + limit]
        return LeaderboardDTO(
            methodology_version=LEADERBOARD_METHODOLOGY_VERSION,
            source_revision=snapshot.revision,
            is_demo=snapshot.is_demo,
            scope_label=scope_label,
            cohort_label=cohort_label,
            eligible_count=current_eval.eligible_count,
            excluded_count=current_eval.excluded_count,
            status="complete" if current_eval.status == "complete" else "insufficient",
            rows=paged_rows,
            excluded_reasons=excluded_reasons,
            my_entry=my_entry,
            my_entry_reason=my_entry_reason,
            limit=limit,
            offset=offset,
            total=total,
        )

    @staticmethod
    def _validate_level_geography(
        level: LeaderboardLevel,
        region_id: UUID | None,
        settlement_id: UUID | None,
    ) -> None:
        if level == "country" and (region_id is not None or settlement_id is not None):
            raise ValidationDomainError(
                "INVALID_GEOGRAPHY",
                "Для уровня country фильтры region_id и settlement_id запрещены.",
            )
        if level == "region":
            if region_id is None:
                raise ValidationDomainError(
                    "REGION_REQUIRED",
                    "Для уровня region обязателен параметр region_id.",
                )
            if settlement_id is not None:
                raise ValidationDomainError(
                    "INVALID_GEOGRAPHY",
                    "Для уровня region параметр settlement_id не допускается.",
                )
        if level == "city" and (region_id is None or settlement_id is None):
            raise ValidationDomainError(
                "GEOGRAPHY_REQUIRED",
                "Для уровня city обязательны оба параметра: region_id и settlement_id.",
            )

    @staticmethod
    def _validate_metric_resource(
        metric: LeaderboardMetric,
        resource_type: ResourceTypeRecord,
    ) -> None:
        kind = resource_type.analytic_kind
        if kind not in STANDARD_ANALYTIC_KINDS and not (
            kind == AnalyticKind.CUSTOM and metric == "intensity_area"
        ):
            raise ValidationDomainError(
                "METRIC_RESOURCE_MISMATCH",
                "Для пользовательских ресурсов доступно только фактическое потребление на м².",
            )
        if metric == "intensity_area" and kind == AnalyticKind.WATER:
            raise ValidationDomainError(
                "METRIC_RESOURCE_MISMATCH",
                "Метрика intensity_area неприменима к водоснабжению.",
            )
        if metric == "intensity_visitors" and kind != AnalyticKind.WATER:
            raise ValidationDomainError(
                "METRIC_RESOURCE_MISMATCH",
                "Метрика intensity_visitors применима только к водоснабжению.",
            )

    @staticmethod
    def _assert_period_closed(snapshot: ReadSnapshot, month: str, now: datetime) -> None:
        active_branches = [b for b in snapshot.branches if b.archived_at is None]
        for branch in active_branches:
            _, period_to = month_period_bounds_utc(month, branch.timezone)
            if period_to > now:
                raise ValidationDomainError(
                    "PERIOD_NOT_CLOSED",
                    "Рейтинг доступен только для полностью закрытого расчётного месяца.",
                )

    @staticmethod
    def _resolve_scope_label(
        snapshot: ReadSnapshot,
        scope: AccessScope,
        *,
        user: UserRecord | None,
        level: LeaderboardLevel,
        region_id: UUID | None,
        settlement_id: UUID | None,
        regions_by_id: dict[UUID, RegionRecord],
        settlements_by_id: dict[UUID, SettlementRecord],
    ) -> str:
        if level == "city" and settlement_id is not None and region_id is not None:
            region = regions_by_id.get(region_id)
            settlement = settlements_by_id.get(settlement_id)
            if region is not None and settlement is not None:
                return f"{region.name} · {settlement.name}"
        if level == "region" and region_id is not None:
            region = regions_by_id.get(region_id)
            if region is not None:
                return region.name
        if scope.is_global:
            return "Вся сеть"
        if user is not None:
            return build_scope_label(user, snapshot)
        user_rec = next((u for u in snapshot.users if u.id == scope.user_id), None)
        if user_rec is not None:
            return build_scope_label(user_rec, snapshot)
        return "Доступная область"

    @staticmethod
    def _select_cohort_candidates(
        snapshot: ReadSnapshot,
        scoped_geo_branch_ids: frozenset[UUID],
        cohort_sig: CohortSignature | None,
        branch_types_by_id: dict[UUID, BranchTypeRecord],
        settlements_by_id: dict[UUID, SettlementRecord],
        regions_by_id: dict[UUID, RegionRecord],
    ) -> list[BranchRecord]:
        if cohort_sig is None:
            return []
        target_key = cohort_sig.comparison_key()
        matched: list[BranchRecord] = []
        for branch in snapshot.branches:
            if branch.archived_at is not None or branch.id not in scoped_geo_branch_ids:
                continue
            sig = build_branch_cohort(
                branch,
                branch_types_by_id,
                settlements_by_id,
                regions_by_id,
            )
            if sig is not None and sig.comparison_key() == target_key:
                matched.append(branch)
        return matched

    @staticmethod
    def _evaluate_group(
        snapshot: ReadSnapshot,
        scope: AccessScope,
        cohort_candidates: list[BranchRecord],
        resource_type: ResourceTypeRecord,
        month: str,
        metric: LeaderboardMetric,
        settlements_by_id: dict[UUID, SettlementRecord],
        branch_types_by_id: dict[UUID, BranchTypeRecord],
        regions_by_id: dict[UUID, RegionRecord],
    ) -> _GroupEvaluation:
        excluded_reasons: dict[str, int] = {}
        excluded_by_branch: dict[UUID, str] = {}
        base_rows: list[tuple[BranchRecord, ResourceConsumptionRow, Decimal]] = []

        for branch in cohort_candidates:
            cohort = build_branch_cohort(
                branch,
                branch_types_by_id,
                settlements_by_id,
                regions_by_id,
            )
            row = evaluate_branch_resource_month(branch, resource_type, month, snapshot)
            reason = row_eligibility_reason(row, branch, cohort, allow_custom=True)
            intensity = row_unit_intensity(row, branch) if reason is None else None
            if reason is not None or intensity is None or row.quantity is None:
                code = reason or "ineligible"
                excluded_reasons[code] = excluded_reasons.get(code, 0) + 1
                excluded_by_branch[branch.id] = code
                continue
            base_rows.append((branch, row, intensity))

        scored: list[_MetricCandidate] = []
        if metric in ("intensity_area", "intensity_visitors"):
            for branch, _, intensity in base_rows:
                settlement = settlements_by_id[branch.settlement_id]
                scored.append(
                    _MetricCandidate(
                        branch=branch,
                        settlement_name=str(getattr(settlement, "name", "")),
                        score=intensity,
                    )
                )
        elif metric == "reduction_pct":
            prev_month = same_month_previous_year(month)
            for branch, cur_row, _ in base_rows:
                assert cur_row.quantity is not None
                prev_row = evaluate_branch_resource_month(
                    branch, resource_type, prev_month, snapshot
                )
                cur_from, cur_to = month_period_bounds_utc(month, branch.timezone)
                prev_from, prev_to = month_period_bounds_utc(prev_month, branch.timezone)
                excl_code: str | None = None
                if (cur_to - cur_from) != (prev_to - prev_from):
                    excl_code = "incomparable_period_duration"
                elif prev_row.is_estimated:
                    excl_code = "previous_year_estimated"
                elif prev_row.quantity is None:
                    excl_code = "previous_year_missing"
                elif prev_row.quantity <= Decimal("0"):
                    excl_code = "previous_year_zero"
                elif (
                    cur_row.visitors is None
                    or prev_row.visitors is None
                    or cur_row.visitors <= 0
                    or prev_row.visitors <= 0
                ):
                    excl_code = "visitors_incomparable"
                elif (
                    Decimal(abs(cur_row.visitors - prev_row.visitors)) * Decimal("10")
                    > Decimal(prev_row.visitors)
                ):
                    excl_code = "visitors_changed_gt_10pct"

                if excl_code is not None:
                    excluded_reasons[excl_code] = excluded_reasons.get(excl_code, 0) + 1
                    excluded_by_branch[branch.id] = excl_code
                    continue
                assert prev_row.quantity is not None
                reduction = (
                    Decimal("100") * (prev_row.quantity - cur_row.quantity)
                ) / prev_row.quantity
                settlement = settlements_by_id[branch.settlement_id]
                scored.append(
                    _MetricCandidate(
                        branch=branch,
                        settlement_name=str(getattr(settlement, "name", "")),
                        score=reduction,
                    )
                )
        else:
            if len(base_rows) < MIN_PEERS + 1:
                if base_rows:
                    excluded_reasons["insufficient_peers"] = (
                        excluded_reasons.get("insufficient_peers", 0) + len(base_rows)
                    )
                    for branch, _, _ in base_rows:
                        excluded_by_branch[branch.id] = "insufficient_peers"
            else:
                for branch, cur_row, _ in base_rows:
                    assert cur_row.quantity is not None
                    peer_values = [
                        p_int for p_branch, _, p_int in base_rows if p_branch.id != branch.id
                    ]
                    median_int = compute_median(peer_values)
                    scale = (
                        Decimal(cur_row.visitors)
                        if resource_type.analytic_kind == AnalyticKind.WATER
                        and cur_row.visitors is not None
                        else branch.area_m2
                    )
                    expected = median_int * scale
                    if expected <= Decimal("0"):
                        excluded_reasons["non_positive_expected"] = (
                            excluded_reasons.get("non_positive_expected", 0) + 1
                        )
                        excluded_by_branch[branch.id] = "non_positive_expected"
                        continue
                    deviation = (Decimal("100") * (cur_row.quantity - expected)) / expected
                    settlement = settlements_by_id[branch.settlement_id]
                    scored.append(
                        _MetricCandidate(
                            branch=branch,
                            settlement_name=str(getattr(settlement, "name", "")),
                            score=deviation,
                        )
                    )

        eligible_count = len(scored)
        excluded_count = len(excluded_by_branch)
        min_needed = MIN_PEERS + 1 if metric == "deviation_pct" else MIN_COHORT_GROUP_SIZE

        if eligible_count < min_needed:
            return _GroupEvaluation(
                status="insufficient",
                ranked_rows=[],
                exact_scores={},
                eligible_ids={item.branch.id for item in scored},
                eligible_count=eligible_count,
                excluded_count=excluded_count,
                excluded_reasons=excluded_reasons,
                excluded_by_branch=excluded_by_branch,
            )

        reverse_for_leaders = metric == "reduction_pct"
        leader_sorted = sorted(
            scored,
            key=lambda item: (item.branch.postal_code, str(item.branch.id)),
        )
        leader_sorted = sorted(
            leader_sorted,
            key=lambda item: item.score,
            reverse=reverse_for_leaders,
        )

        ranked_rows: list[RankRowDTO] = []
        for idx, entry in enumerate(leader_sorted, start=1):
            ranked_rows.append(
                RankRowDTO(
                    branch_id=entry.branch.id,
                    postal_code=entry.branch.postal_code,
                    settlement_name=entry.settlement_name,
                    score=format_decimal_up_to_6(entry.score),
                    rank=idx,
                    previous_rank=None,
                    delta_rank=None,
                    history_reason="not_comparable_history",
                    can_open=scope.allows_branch_id(entry.branch.id),
                )
            )

        return _GroupEvaluation(
            status="complete",
            ranked_rows=ranked_rows,
            exact_scores={entry.branch.id: entry.score for entry in leader_sorted},
            eligible_ids={item.branch.id for item in scored},
            eligible_count=eligible_count,
            excluded_count=excluded_count,
            excluded_reasons=excluded_reasons,
            excluded_by_branch=excluded_by_branch,
        )

    @staticmethod
    def _resolve_my_entry(
        *,
        scope: AccessScope,
        by_branch_id: dict[UUID, RankRowDTO],
        scoped_geo_branch_ids: frozenset[UUID],
        excluded_by_branch: dict[UUID, str],
        group_status: str,
    ) -> tuple[RankRowDTO | None, str | None]:
        primary_id = scope.primary_branch_id
        if primary_id is None:
            return None, "no_primary_branch"
        if group_status == "complete" and primary_id in by_branch_id:
            return by_branch_id[primary_id], None
        if primary_id in excluded_by_branch:
            return None, excluded_by_branch[primary_id]
        if primary_id not in scoped_geo_branch_ids:
            return None, "outside_geography"
        if group_status != "complete":
            return None, "insufficient_cohort"
        return None, "not_in_cohort"


class AnalyticsReportingService:
    def __init__(self, clock: Clock | None = None) -> None:
        self._clock = clock

    def build(
        self,
        dataset: str,
        query: ReportQuery,
        scope: AccessScope,
        snapshot: ReadSnapshot,
    ) -> ReportTable:
        now = self._clock.now() if self._clock is not None else datetime.now(UTC)
        if dataset == "consumption":
            return self._build_consumption_table(query, scope, snapshot, now)
        if dataset == "leaderboard":
            return self._build_leaderboard_table(query, scope, snapshot, now)
        raise ValidationDomainError("INVALID_DATASET", f"Неподдерживаемый набор данных: {dataset}.")

    @staticmethod
    def _build_consumption_table(
        query: ReportQuery,
        scope: AccessScope,
        snapshot: ReadSnapshot,
        now: datetime,
    ) -> ReportTable:
        authorize_role_action(scope, PermissionAction.ANALYTICS_READ)
        AnalyticsService._validate_not_future_month(query.month, now)
        sliced = AnalyticsService._evaluate_slice(
            snapshot,
            scope,
            month=query.month,
            branch_id=None,
            region_id=query.region_id,
            settlement_id=query.settlement_id,
            resource_id=query.resource_id,
        )
        branches_by_id = {b.id: b for b in snapshot.branches}
        needle = query.q.strip().lower() if query.q else ""
        sort_raw = query.sort.strip() if query.sort else "branch_id"
        descending = sort_raw.startswith("-")
        sort_field = sort_raw[1:] if descending else sort_raw
        if sort_field != "branch_id":
            raise ValidationDomainError(
                "INVALID_SORT",
                f"Недопустимое поле сортировки: {sort_field}.",
            )

        raw_rows: list[dict[str, str | int | bool | None]] = []
        for row in sliced.filtered_report.rows:
            branch = branches_by_id.get(row.branch_id)
            if needle:
                haystack = " ".join(
                    part.lower()
                    for part in (
                        branch.postal_code if branch else "",
                        branch.address if branch else "",
                        row.resource_code,
                        row.resource_name,
                        row.quality.value,
                        row.reason or "",
                    )
                    if part
                )
                if needle not in haystack:
                    continue
            baseline = sliced.baselines.get((row.branch_id, row.resource_type_id))
            expected_val = baseline.expected if baseline is not None else None
            deviation_val = baseline.deviation_pct if baseline is not None else None
            raw_rows.append(
                {
                    "branch_id": str(row.branch_id),
                    "postal_code": branch.postal_code if branch else None,
                    "resource_id": str(row.resource_type_id),
                    "month": row.month,
                    "quantity": (
                        format_decimal_up_to_6(row.quantity) if row.quantity is not None else None
                    ),
                    "cost_rub": (
                        f"{row.cost_rub:.2f}" if row.cost_rub is not None else None
                    ),
                    "intensity_area": (
                        format_decimal_up_to_6(row.intensity_area)
                        if row.intensity_area is not None
                        else None
                    ),
                    "intensity_visitors": (
                        format_decimal_up_to_6(row.intensity_visitors)
                        if row.intensity_visitors is not None
                        else None
                    ),
                    "expected": (
                        format_decimal_up_to_6(expected_val)
                        if expected_val is not None
                        else None
                    ),
                    "deviation_pct": (
                        format_decimal_up_to_6(deviation_val)
                        if deviation_val is not None
                        else None
                    ),
                    "quality": row.quality.value,
                    "reason": row.reason,
                }
            )

        ordered = sorted(
            raw_rows,
            key=lambda item: (str(item["branch_id"]), str(item["resource_id"])),
        )
        ordered = sorted(
            ordered,
            key=lambda item: str(item["branch_id"]),
            reverse=descending,
        )
        columns = [
            ReportColumn("branch_id", "ID отделения", "text"),
            ReportColumn("postal_code", "Индекс", "text"),
            ReportColumn("resource_id", "Ресурс", "text"),
            ReportColumn("month", "Месяц", "text"),
            ReportColumn("quantity", "Объём", "decimal"),
            ReportColumn("cost_rub", "Стоимость, ₽", "decimal"),
            ReportColumn("intensity_area", "Уд. расход / м²", "decimal"),
            ReportColumn("intensity_visitors", "Уд. расход / посетитель", "decimal"),
            ReportColumn("expected", "Ожидаемый уровень", "decimal"),
            ReportColumn("deviation_pct", "Отклонение, %", "decimal"),
            ReportColumn("quality", "Качество", "text"),
            ReportColumn("reason", "Причина", "text"),
        ]
        return ReportTable(
            columns=columns,
            rows=ordered,
            source_revision=snapshot.revision,
            metadata={"dataset": "consumption", "month": query.month},
        )

    @staticmethod
    def _build_leaderboard_table(
        query: ReportQuery,
        scope: AccessScope,
        snapshot: ReadSnapshot,
        now: datetime,
    ) -> ReportTable:
        authorize_role_action(scope, PermissionAction.LEADERBOARD_READ)
        resolved_level = LEVEL_MAP.get(query.level or "")
        resolved_metric = METRIC_MAP.get(query.metric or "")
        if (
            resolved_level is None
            or query.resource_id is None
            or resolved_metric is None
            or query.cohort_branch_id is None
        ):
            raise ValidationDomainError(
                "INVALID_REPORT_QUERY",
                "Для экспорта leaderboard обязательны level, month, "
                "resource_id, metric и cohort_branch_id.",
            )
        direction: LeaderboardDirection = (
            "attention" if query.direction == "attention" else "leaders"
        )
        service = LeaderboardService()
        board = service.build_from_snapshot(
            snapshot,
            scope,
            user=None,
            level=resolved_level,
            month=query.month,
            resource_id=query.resource_id,
            metric=resolved_metric,
            cohort_branch_id=query.cohort_branch_id,
            region_id=query.region_id,
            settlement_id=query.settlement_id,
            direction=direction,
            q=query.q,
            limit=10000,
            offset=0,
            now=now,
        )
        rows: list[dict[str, str | int | bool | None]] = [
            {
                "rank": row.rank,
                "branch_id": str(row.branch_id),
                "postal_code": row.postal_code,
                "settlement_name": row.settlement_name,
                "score": row.score,
                "previous_rank": row.previous_rank,
                "delta_rank": row.delta_rank,
                "history_reason": row.history_reason,
                "can_open": row.can_open,
            }
            for row in board.rows
        ]
        columns = [
            ReportColumn("rank", "Место", "integer"),
            ReportColumn("branch_id", "ID отделения", "text"),
            ReportColumn("postal_code", "Индекс", "text"),
            ReportColumn("settlement_name", "Населённый пункт", "text"),
            ReportColumn("score", "Значение", "decimal"),
            ReportColumn("previous_rank", "Прошлое место", "integer"),
            ReportColumn("delta_rank", "Изменение места", "integer"),
            ReportColumn("history_reason", "Статус истории", "text"),
            ReportColumn("can_open", "Доступ к карточке", "boolean"),
        ]
        return ReportTable(
            columns=columns,
            rows=rows,
            source_revision=board.source_revision,
            metadata={
                "dataset": "leaderboard",
                "status": board.status,
                "scope_label": board.scope_label,
                "cohort_label": board.cohort_label,
                "eligible_count": board.eligible_count,
                "excluded_count": board.excluded_count,
                "methodology_version": board.methodology_version,
            },
        )
