from dataclasses import replace
from decimal import Decimal
from uuid import UUID

from app.domain.access import PermissionAction
from app.domain.calculations import build_consumption_report, month_period_bounds_utc
from app.domain.common import ForbiddenError, RoleCode
from app.domain.improvement_finance import month_at
from app.schemas.improvements import ClosureInput, ClosureResult
from app.services.recommendations import build_branch_cohort
from app.services.technical_condition import (
    engineering_branch,
    engineering_history,
    engineering_scope,
)
from app.services.technical_history import RESOURCES

D = Decimal


def halfyear_costs(monthly):
    halves = (monthly[:6], monthly[6:])
    return tuple(
        sum(cost for cost, _ in rows) / sum(visitors for _, visitors in rows) for rows in halves
    )


def peer_percentiles(snapshot, scope, branch, periods, ours):
    arguments = (
        {row.id: row for row in snapshot.branch_types},
        {row.id: row for row in snapshot.settlements},
        {row.id: row for row in snapshot.regions},
    )
    anchor = build_branch_cohort(branch, *arguments)
    if not anchor:
        return None
    ids = set()
    for candidate in snapshot.branches:
        if (
            candidate.id == branch.id
            or candidate.archived_at is not None
            or not scope.allows_branch_id(candidate.id)
        ):
            continue
        cohort = build_branch_cohort(candidate, *arguments)
        if cohort and cohort.comparison_key() == anchor.comparison_key():
            ids.add(candidate.id)
    if len(ids) < 3:
        return None
    peers = replace(scope, allowed_branch_ids=frozenset(ids))
    monthly = {identifier: [] for identifier in ids}
    for month in periods:
        report = build_consumption_report(snapshot, peers, month=month)
        visits = {
            v.branch_id: v.visitors
            for v in snapshot.visitor_statistics
            if v.archived_at is None and v.month == month and v.branch_id in ids and v.visitors > 0
        }
        for summary in report.branch_summaries:
            if visits.get(summary.branch_id) and summary.total_cost_rub is not None:
                monthly[summary.branch_id].append(
                    (summary.total_cost_rub, visits[summary.branch_id])
                )
    comparable = [halfyear_costs(months) for months in monthly.values() if len(months) == 12]
    if len(comparable) < 3:
        return None
    return tuple(
        D(sum(row[index] <= ours[index] for row in comparable)) * 100 / len(comparable)
        for index in range(2)
    )


def assess_closure(auth, branch_id: UUID, payload: ClosureInput, now, base) -> ClosureResult:
    snapshot = auth.snapshot
    scope = engineering_scope(auth, snapshot, PermissionAction.ENGINEERING_READ)
    if scope.role_code != RoleCode.NETWORK_OWNER:
        raise ForbiddenError("FORBIDDEN", "Анализ вариантов сети доступен владельцу.")
    branch = engineering_branch(snapshot, scope, branch_id)
    alternative = (
        engineering_branch(snapshot, scope, payload.transfer.destination_id)
        if payload.transfer
        else None
    )
    history = engineering_history(snapshot, branch, base)
    periods = [month_at(payload.month, offset) for offset in range(-11, 1)]
    monthly = []
    for month in periods:
        start, end = month_period_bounds_utc(month, branch.timezone)
        if end > now:
            continue
        actual = {resource: history.observe(resource, month).point for resource in RESOURCES}
        visitors = next((p.visitors for p in actual.values() if p.visitors), 0)
        by_id = {r.id: key for key, r in history.resources.items()}
        required = {
            by_id[m.resource_type_id]
            for m in history.snapshot.meters
            if m.resource_type_id in by_id
            and m.archived_at is None
            and m.installed_at < end
            and (m.retired_at is None or m.retired_at > start)
        }
        required.update(key for key, point in actual.items() if point.actual is not None)
        if (
            visitors
            and required
            and all(
                actual[key].actual is not None and actual[key].cost_rub is not None
                for key in required
            )
        ):
            monthly.append((sum((actual[key].cost_rub for key in required), D(0)), visitors))
    full = len(monthly)
    result = ClosureResult(
        status="investigate",
        reasons=[],
        scores_rub={},
        full_months=full,
        peak_monthly_visitors=max((visitors for _, visitors in monthly), default=None),
    )
    if full < 12:
        result.reasons.append("Нужны 12 полных месяцев с расходами и посещаемостью.")
    if not payload.keep:
        result.reasons.append("Введите затраты и маржинальный вклад действующего отделения.")
    if not (payload.improve or payload.improve_unavailable_reason):
        result.reasons.append(
            "Оцените лучший допустимый пакет улучшений или объясните его отсутствие."
        )
    if not (payload.relocate or payload.relocate_unavailable_reason):
        result.reasons.append("Оцените смену помещения или формата.")
    if not payload.transfer:
        result.reasons.append("Заполните экономику и доступность точки переноса.")
    if result.reasons:
        return result

    transfer = payload.transfer
    if alternative.id == branch.id:
        result.reasons.append("Выберите другое ОПС для переноса.")
    else:
        result.destination = f"{alternative.postal_code} · {alternative.address}"
    if transfer.mandatory_presence:
        result.reasons.append("В этом населённом пункте требуется сохранить отделение.")
    if not transfer.preserves_services or not transfer.accessible:
        result.reasons.append("Точка переноса должна сохранить обязательные услуги и доступность.")
    if transfer.travel_minutes > transfer.max_travel_minutes:
        result.reasons.append("Время пути превышает предел сети.")
    if transfer.monthly_capacity < result.peak_monthly_visitors:
        result.reasons.append("Свободной мощности точки переноса меньше пикового потока.")
    if result.reasons:
        result.status = "blocked"
        return result

    result.screen_percentiles = peer_percentiles(
        snapshot, scope, branch, periods, halfyear_costs(monthly)
    )
    if result.screen_percentiles and min(result.screen_percentiles) > 90:
        result.reasons.append("Расходы на посетителя выше 90-го перцентиля в обоих полугодиях.")
    discount = sum(
        1 / (1 + payload.discount_rate) ** year for year in range(1, payload.horizon_years + 1)
    )
    for label, scenario in (
        ("keep", payload.keep),
        ("improve", payload.improve),
        ("relocate", payload.relocate),
    ):
        if scenario is not None:
            result.scores_rub[label] = (
                scenario.annual_contribution_rub - scenario.annual_cost_rub
            ) * discount - scenario.capital_rub

    transfer_initial = transfer.exit_rub + transfer.move_rub + transfer.lease_obligations_rub
    transfer_annual = (
        transfer.annual_retained_contribution_rub
        - transfer.annual_remaining_cost_rub
        - transfer.annual_destination_cost_rub
    )
    conservative = (
        transfer_annual - transfer.conservative_extra_cost_rub
    ) * discount - transfer_initial
    best = max(result.scores_rub.values())
    result.scores_rub["transfer"] = transfer_annual * discount - transfer_initial
    result.scores_rub["transfer_conservative"] = conservative
    if conservative > best:
        result.status = "review_closure"
        result.reasons.append("Рассмотрите закрытие с переносом обслуживания в указанное ОПС.")
    else:
        result.status = "keep"
        result.reasons.append("Лучший вариант сохранения даёт больший или равный эффект для сети.")
    return result
