from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from app.domain.access import resolve_scoped_branch_ids
from app.domain.calculations import (
    adjacent_months,
    build_consumption_report,
    format_decimal_up_to_6,
    format_money_str,
    month_period_bounds_utc,
)
from app.domain.clock import resolve_timezone
from app.domain.common import AnalyticKind, CustomFieldEntityType, ReadSnapshot, RoleCode
from app.schemas.analytics import BenefitDTO, BenefitPeriodDTO, BenefitTariffStatus
from app.services.auth import AuthenticatedContext
from app.services.recommendations import recommendation_copy

ZERO = Decimal(0)
MIN_SIZE_RATIO = Decimal("0.70")
DENOMINATOR_LABELS = {
    "heated_area": "отапливаемая площадь",
    "area": "общая площадь",
    "visitors": "посещаемость",
}
MAINTENANCE_TERMS = {
    AnalyticKind.HEAT: ("отоплен", "теплов", "доводчик", "двер", "радиатор"),
    AnalyticKind.ELECTRICITY: ("освещен", "электр", "светильник"),
    AnalyticKind.WATER: ("утечк", "сантех", "водомер", "трубопровод"),
    AnalyticKind.GAS: ("котёл", "котел", "газов", "горелк"),
}


@dataclass(frozen=True)
class BenefitObservation:
    identifier: str
    label: str
    cohort: tuple[object, ...]
    area: Decimal
    quantity: Decimal | None
    heated_area: Decimal | None = None
    visitors: Decimal | None = None
    tariff: Decimal | None = None
    tariff_status: BenefitTariffStatus = "missing"
    eligible_leader: bool = True
    billing_boundary: str = ""


def calculate_benefit(
    target: BenefitObservation,
    observations: Iterable[BenefitObservation],
    *,
    resource: AnalyticKind,
    resource_name: str,
    unit: str,
    month: str,
    mode: Literal["actual", "forecast"],
    fraction_pct: int,
    evidence: str | None = None,
    is_demo: bool = False,
    source_reason: str | None = None,
) -> BenefitDTO:
    _, hypothesis, action = recommendation_copy(resource)
    peers = [
        peer
        for peer in observations
        if target.quantity is not None
        and peer.identifier != target.identifier
        and peer.cohort == target.cohort
        and target.cohort
        and peer.billing_boundary == target.billing_boundary
        and peer.quantity is not None
        and peer.eligible_leader
    ]
    peers = [
        peer
        for peer in peers
        if peer.area > ZERO
        and target.area > ZERO
        and min(peer.area, target.area) >= MIN_SIZE_RATIO * max(peer.area, target.area)
    ]
    if resource == AnalyticKind.WATER:
        denominator = "visitors"
    elif resource in (AnalyticKind.HEAT, AnalyticKind.GAS) and target.heated_area:
        denominator = "heated_area" if any(peer.heated_area for peer in peers) else "area"
    else:
        denominator = "area"
    load = getattr(target, denominator)
    comparable = []
    if load and load > ZERO:
        for peer in peers:
            peer_load = getattr(peer, denominator)
            if (
                peer_load
                and peer_load > ZERO
                and (
                    denominator != "heated_area"
                    or min(peer_load, load) >= MIN_SIZE_RATIO * max(peer_load, load)
                )
            ):
                comparable.append((peer.quantity / peer_load * load, peer))

    expected = excess = None
    leader_label = None
    amount = saving = None
    reason = None
    if target.quantity is None:
        reason = source_reason or "missing_readings"
    elif target.area <= ZERO:
        reason = "missing_area"
    elif not load or load <= ZERO:
        reason = "missing_visitors" if denominator == "visitors" else "missing_area"
    elif not comparable:
        reason = "no_peers"
    else:
        expected, leader = min(comparable, key=lambda item: (item[0], item[1].identifier))
        leader_label = leader.label
        if target.eligible_leader and target.quantity <= expected:
            expected, leader_label = target.quantity, target.label
        excess = max(ZERO, target.quantity - expected)
        if excess == ZERO or target.tariff_status in {"fixed", "not_billed"}:
            amount = saving = ZERO
        elif target.tariff_status == "single" and target.tariff is not None:
            amount = excess * target.tariff
            saving = amount * Decimal(fraction_pct) / 100

    return BenefitDTO(
        branch_label=target.label,
        resource=resource,
        resource_name=resource_name,
        unit=unit,
        month=month,
        mode=mode,
        is_demo=is_demo,
        quantity=_decimal(target.quantity),
        expected=_decimal(expected),
        excess=_decimal(excess),
        amount_rub=format_money_str(amount) if amount is not None else None,
        saving_rub=format_money_str(saving) if saving is not None else None,
        fraction_pct=fraction_pct,
        tariff=_decimal(target.tariff),
        tariff_status=target.tariff_status,
        peer_count=len(comparable),
        leader_label=leader_label,
        denominator=DENOMINATOR_LABELS[denominator],
        reason=reason,
        hypothesis=hypothesis if excess else None,
        action=action if excess else None,
        evidence=evidence if excess else None,
    )


def _decimal(value: Decimal | None) -> str | None:
    return format_decimal_up_to_6(value) if value is not None else None


def _heated_areas(snapshot: ReadSnapshot) -> dict[UUID, Decimal]:
    definitions = {
        item.id
        for item in snapshot.custom_field_definitions
        if item.key == "heated_area_m2"
        and item.entity_type == CustomFieldEntityType.BRANCH
        and item.archived_at is None
        and item.active
        and item.value_type.value == "number"
    }
    return {
        item.entity_id: Decimal(item.value)
        for item in snapshot.custom_field_values
        if item.definition_id in definitions
        and item.archived_at is None
        and isinstance(item.value, str)
        and Decimal(item.value) > ZERO
    }


def actual_branch_benefits(
    auth: AuthenticatedContext,
    branch_id: UUID,
    month: str,
    fraction_pct: int,
    now: datetime,
) -> list[BenefitDTO]:
    snapshot = auth.snapshot
    resolve_scoped_branch_ids(
        auth.scope,
        snapshot,
        branch_id=branch_id,
        include_archived=False,
    )
    branches = {branch.id: branch for branch in snapshot.branches}
    target_branch = branches[branch_id]
    peer_scope = auth.scope
    if auth.scope.role_code == RoleCode.EMPLOYEE and target_branch.network_id is not None:
        peer_scope = replace(
            auth.scope,
            allowed_branch_ids=frozenset(
                branch.id
                for branch in snapshot.branches
                if branch.network_id == target_branch.network_id and branch.archived_at is None
            ),
        )
    report = build_consumption_report(snapshot, peer_scope, month=month)
    settlements = {item.id: item.region_id for item in snapshot.settlements}
    climates = {item.id: item.climate_zone.strip() for item in snapshot.regions}
    heated_areas = _heated_areas(snapshot)
    observations: dict[UUID, list[BenefitObservation]] = {}
    for row in report.rows:
        if row.analytic_kind not in MAINTENANCE_TERMS:
            continue
        branch = branches[row.branch_id]
        climate = climates.get(settlements.get(branch.settlement_id), "")
        cohort = (branch.branch_type_id, climate, branch.weekly_open_hours)
        if row.analytic_kind in (AnalyticKind.HEAT, AnalyticKind.GAS):
            cohort += (branch.heating_kind.value,)
        tariff = row.single_tariff_price
        tariff_status: BenefitTariffStatus = "missing"
        if tariff == ZERO:
            tariff_status = "fixed" if row.fixed_monthly_rub > ZERO else "not_billed"
            tariff = None
        elif tariff is not None:
            tariff_status = "single"
        elif len(row.tariff_segments) > 1 or row.reason == "tariff_boundary_reading_missing":
            tariff_status = "changed"
        heated_area = heated_areas.get(branch.id)
        observation = BenefitObservation(
            str(branch.id),
            branch.postal_code,
            cohort if climate and branch.weekly_open_hours > ZERO else (),
            branch.area_m2,
            row.quantity if not row.is_estimated and now >= row.period_to else None,
            heated_area=heated_area if heated_area and heated_area <= branch.area_m2 else None,
            visitors=Decimal(row.visitors) if row.visitors else None,
            tariff=tariff,
            tariff_status=tariff_status,
        )
        observations.setdefault(row.resource_type_id, []).append(observation)

    tasks = {
        task.id: task
        for task in snapshot.maintenance_tasks
        if task.branch_id == branch_id and task.archived_at is None
    }
    result = []
    for row in report.rows:
        if row.branch_id != branch_id or row.resource_type_id not in observations:
            continue
        group = observations[row.resource_type_id]
        target = next(obs for obs in group if obs.identifier == str(branch_id))
        relevant = [
            entry
            for entry in snapshot.maintenance_logs
            if entry.archived_at is None
            and entry.task_id in tasks
            and row.period_from <= entry.performed_at < min(now, row.period_to)
            and any(term in entry.note.lower() for term in MAINTENANCE_TERMS[row.analytic_kind])
        ]
        latest = max(relevant, key=lambda entry: (entry.performed_at, str(entry.id)), default=None)
        evidence = None
        if latest is not None:
            evidence = f"{latest.performed_at.date():%d.%m.%Y} — {latest.note[:250]}"
        item = calculate_benefit(
            target,
            group,
            resource=row.analytic_kind,
            resource_name=row.resource_name,
            unit=row.unit.value,
            month=month,
            mode="actual",
            fraction_pct=fraction_pct,
            evidence=evidence,
            source_reason="month_open" if now < row.period_to else None,
        )
        if auth.scope.role_code == RoleCode.EMPLOYEE and item.leader_label != item.branch_label:
            item = item.model_copy(update={"leader_label": None})
        result.append(item)
    return result


def latest_benefit_period(
    auth: AuthenticatedContext, branch_id: UUID, now: datetime
) -> BenefitPeriodDTO:
    snapshot = auth.snapshot
    resolve_scoped_branch_ids(auth.scope, snapshot, branch_id=branch_id, include_archived=False)
    branch = next(branch for branch in snapshot.branches if branch.id == branch_id)
    timezone = resolve_timezone(branch.timezone)
    current_month = now.astimezone(timezone).strftime("%Y-%m")
    candidates = {
        receipt.month
        for receipt in snapshot.monthly_receipts
        if receipt.branch_id == branch_id and receipt.archived_at is None
    }
    meters = {
        meter.id
        for meter in snapshot.meters
        if meter.branch_id == branch_id and meter.archived_at is None
    }
    for reading in snapshot.meter_readings:
        if (
            reading.meter_id in meters
            and reading.archived_at is None
            and reading.measured_at <= now
        ):
            month = reading.measured_at.astimezone(timezone).strftime("%Y-%m")
            candidates.update((month, adjacent_months(month)[0]))
    for month in sorted(candidates, reverse=True):
        if month_period_bounds_utc(month, branch.timezone)[1] > now:
            continue
        report = build_consumption_report(snapshot, auth.scope, month=month, branch_id=branch_id)
        if any(
            row.analytic_kind in MAINTENANCE_TERMS
            and row.quantity is not None
            and not row.is_estimated
            for row in report.rows
        ):
            return BenefitPeriodDTO(month=month, has_actual=True)
    return BenefitPeriodDTO(month=adjacent_months(current_month)[0], has_actual=False)
