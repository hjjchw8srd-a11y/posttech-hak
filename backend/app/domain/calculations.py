import re
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from uuid import UUID

from app.domain.access import resolve_scoped_branch_ids
from app.domain.access_scope import AccessScope
from app.domain.clock import resolve_timezone
from app.domain.common import (
    AnalyticKind,
    BranchRecord,
    MeterRecord,
    NotFoundError,
    QualityStatus,
    ReadingQuality,
    ReadingRecord,
    ReadSnapshot,
    ResourceTypeRecord,
    ResourceUnit,
    TariffRecord,
    ValidationDomainError,
)
from app.domain.service_costs import WORK_SERVICES_ID, service_expenses

MONTH_PATTERN = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")
MONEY_QUANTUM = Decimal("0.01")
DISPLAY_QUANTUM = Decimal("0.000001")


def parse_month_ym(month: str) -> tuple[int, int]:
    trimmed = month.strip()
    if not MONTH_PATTERN.match(trimmed):
        raise ValidationDomainError("INVALID_MONTH", "Месяц должен быть в формате YYYY-MM.")
    year_str, mon_str = trimmed.split("-")
    if int(year_str) == 0:
        raise ValidationDomainError(
            "INVALID_MONTH", "Год расчётного месяца должен быть положительным."
        )
    return int(year_str), int(mon_str)


def adjacent_months(month: str) -> tuple[str, str]:
    year, mon = parse_month_ym(month)
    prev_year, prev_mon = (year - 1, 12) if mon == 1 else (year, mon - 1)
    next_year, next_mon = (year + 1, 1) if mon == 12 else (year, mon + 1)
    return f"{prev_year:04d}-{prev_mon:02d}", f"{next_year:04d}-{next_mon:02d}"


def same_month_previous_year(month: str) -> str:
    year, mon = parse_month_ym(month)
    return f"{year - 1:04d}-{mon:02d}"


@lru_cache(maxsize=256)
def month_period_bounds_utc(month: str, timezone_name: str) -> tuple[datetime, datetime]:
    year, mon = parse_month_ym(month)
    next_year, next_mon = (year + 1, 1) if mon == 12 else (year, mon + 1)
    tz = resolve_timezone(timezone_name)
    try:
        start_local = datetime(year, mon, 1, 0, 0, 0, tzinfo=tz)
        end_local = datetime(next_year, next_mon, 1, 0, 0, 0, tzinfo=tz)
        return start_local.astimezone(UTC), end_local.astimezone(UTC)
    except (ValueError, OverflowError) as exc:
        raise ValidationDomainError(
            "INVALID_MONTH", "Границы месяца выходят за поддерживаемый диапазон дат."
        ) from exc


def round_money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def format_decimal_up_to_6(value: Decimal) -> str:
    rounded = value.quantize(DISPLAY_QUANTUM, rounding=ROUND_HALF_UP)
    rendered = format(rounded, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    if rendered == "-0":
        return "0"
    return rendered


def format_money_str(value: Decimal) -> str:
    return format(round_money(value), "f")


def calculate_delta(
    current: Decimal | None,
    previous: Decimal | None,
) -> tuple[Decimal | None, Decimal | None]:
    if current is None or previous is None:
        return None, None
    delta_abs = current - previous
    if previous <= Decimal("0"):
        return delta_abs, None
    delta_pct = (Decimal("100") * delta_abs) / previous
    return delta_abs, delta_pct


@dataclass(frozen=True)
class IntervalConsumptionResult:
    actual_quantity: Decimal | None
    estimated_quantity: Decimal | None
    is_estimated: bool
    reason: str | None


@dataclass(frozen=True)
class TariffSegmentCost:
    valid_from: datetime
    valid_to: datetime
    price_per_unit: Decimal
    quantity: Decimal
    cost_rub: Decimal


@dataclass(frozen=True)
class ResourceConsumptionRow:
    branch_id: UUID
    resource_type_id: UUID
    resource_code: str
    resource_name: str
    unit: ResourceUnit
    analytic_kind: AnalyticKind
    month: str
    period_from: datetime
    period_to: datetime
    quantity: Decimal | None
    estimated_quantity: Decimal | None
    cost_rub: Decimal | None
    estimated_cost_rub: Decimal | None
    intensity_area: Decimal | None
    intensity_visitors: Decimal | None
    visitors: int | None
    is_estimated: bool
    single_tariff_price: Decimal | None
    tariff_segments: tuple[TariffSegmentCost, ...]
    quality: QualityStatus
    reason: str | None
    fixed_monthly_rub: Decimal = Decimal(0)


@dataclass(frozen=True)
class BranchMonthSummary:
    branch_id: UUID
    month: str
    items: tuple[ResourceConsumptionRow, ...]
    total_cost_rub: Decimal | None
    known_total_rub: Decimal
    complete_count: int
    expected_count: int
    quality: QualityStatus


@dataclass(frozen=True)
class NetworkCostPart:
    resource_id: str
    resource_type_id: UUID
    name: str
    unit: ResourceUnit
    quantity: Decimal | None
    cost_rub: Decimal | None
    known_total_rub: Decimal
    quality: QualityStatus
    reason: str | None


@dataclass(frozen=True)
class ConsumptionReport:
    month: str
    source_revision: int
    rows: tuple[ResourceConsumptionRow, ...]
    branch_summaries: tuple[BranchMonthSummary, ...]
    resource_breakdown: tuple[NetworkCostPart, ...]
    total_cost_rub: Decimal | None
    known_total_rub: Decimal
    complete_count: int
    expected_count: int
    quality: QualityStatus


def _meter_overlaps(meter: MeterRecord, iv_from: datetime, iv_to: datetime) -> bool:
    if meter.archived_at is not None:
        return False
    return meter.installed_at < iv_to and (meter.retired_at is None or meter.retired_at > iv_from)


def _tariff_overlaps(tariff: TariffRecord, iv_from: datetime, iv_to: datetime) -> bool:
    if tariff.archived_at is not None:
        return False
    return tariff.valid_from < iv_to and (tariff.valid_to is None or tariff.valid_to > iv_from)


def _build_meter_chains(meters: list[MeterRecord]) -> tuple[list[list[MeterRecord]], bool]:
    active_meters = [item for item in meters if item.archived_at is None]
    by_id = {item.id: item for item in active_meters}
    children_by_parent: dict[UUID, list[MeterRecord]] = {}
    roots: list[MeterRecord] = []

    for meter in active_meters:
        if meter.replacement_of_id is not None and meter.replacement_of_id in by_id:
            children_by_parent.setdefault(meter.replacement_of_id, []).append(meter)
        else:
            roots.append(meter)

    for child_list in children_by_parent.values():
        if len(child_list) > 1:
            return [], True

    chains: list[list[MeterRecord]] = []
    visited: set[UUID] = set()
    for root in sorted(roots, key=lambda item: (item.installed_at, str(item.id))):
        chain: list[MeterRecord] = []
        current: MeterRecord | None = root
        while current is not None:
            if current.id in visited:
                return [], True
            visited.add(current.id)
            chain.append(current)
            next_list = children_by_parent.get(current.id, [])
            current = next_list[0] if next_list else None
        chains.append(chain)

    if len(visited) != len(active_meters):
        return [], True
    return chains, False


def evaluate_interval_consumption(
    meters: list[MeterRecord],
    readings: list[ReadingRecord],
    iv_from: datetime,
    iv_to: datetime,
) -> IntervalConsumptionResult:
    if iv_to <= iv_from:
        raise ValidationDomainError("INVALID_PERIOD", "Конец периода должен быть позже начала.")

    chains, structural_error = _build_meter_chains(meters)
    if structural_error:
        return IntervalConsumptionResult(
            actual_quantity=None,
            estimated_quantity=None,
            is_estimated=False,
            reason="replacement_chain_broken",
        )

    readings_by_meter: dict[UUID, dict[datetime, ReadingRecord]] = {}
    for reading in readings:
        if reading.archived_at is None:
            readings_by_meter.setdefault(reading.meter_id, {})[reading.measured_at] = reading

    relevant_chains = [
        chain for chain in chains if any(_meter_overlaps(meter, iv_from, iv_to) for meter in chain)
    ]
    if not relevant_chains:
        return IntervalConsumptionResult(
            actual_quantity=None,
            estimated_quantity=None,
            is_estimated=False,
            reason="no_active_meter",
        )

    total_qty = Decimal("0")
    has_estimated = False

    for chain in relevant_chains:
        if chain[0].installed_at > iv_from:
            return IntervalConsumptionResult(
                actual_quantity=None,
                estimated_quantity=None,
                is_estimated=False,
                reason="incomplete_period_coverage",
            )
        if chain[-1].retired_at is not None and chain[-1].retired_at < iv_to:
            return IntervalConsumptionResult(
                actual_quantity=None,
                estimated_quantity=None,
                is_estimated=False,
                reason="incomplete_period_coverage",
            )

        for idx in range(len(chain) - 1):
            prev_meter = chain[idx]
            next_meter = chain[idx + 1]
            if prev_meter.retired_at is None:
                return IntervalConsumptionResult(
                    actual_quantity=None,
                    estimated_quantity=None,
                    is_estimated=False,
                    reason="replacement_chain_broken",
                )
            transition_relevant = (
                _meter_overlaps(prev_meter, iv_from, iv_to)
                or _meter_overlaps(next_meter, iv_from, iv_to)
            ) and (
                iv_from < prev_meter.retired_at < iv_to or iv_from < next_meter.installed_at < iv_to
            )
            if transition_relevant and next_meter.installed_at != prev_meter.retired_at:
                return IntervalConsumptionResult(
                    actual_quantity=None,
                    estimated_quantity=None,
                    is_estimated=False,
                    reason="replacement_chain_broken",
                )

        for meter in chain:
            if not _meter_overlaps(meter, iv_from, iv_to):
                continue
            seg_from = max(iv_from, meter.installed_at)
            seg_to = min(iv_to, meter.retired_at) if meter.retired_at is not None else iv_to
            meter_readings = readings_by_meter.get(meter.id, {})
            r_from = meter_readings.get(seg_from)
            r_to = meter_readings.get(seg_to)
            if r_from is None or r_to is None:
                return IntervalConsumptionResult(
                    actual_quantity=None,
                    estimated_quantity=None,
                    is_estimated=False,
                    reason="missing_boundary_reading",
                )
            if (
                r_from.quality == ReadingQuality.ESTIMATED
                or r_to.quality == ReadingQuality.ESTIMATED
            ):
                has_estimated = True
            delta = r_to.value - r_from.value
            if delta < Decimal("0"):
                return IntervalConsumptionResult(
                    actual_quantity=None,
                    estimated_quantity=None,
                    is_estimated=False,
                    reason="negative_reading_delta",
                )
            total_qty += delta * meter.multiplier

    if has_estimated:
        return IntervalConsumptionResult(
            actual_quantity=None,
            estimated_quantity=total_qty,
            is_estimated=True,
            reason="estimated_reading",
        )
    return IntervalConsumptionResult(
        actual_quantity=total_qty,
        estimated_quantity=None,
        is_estimated=False,
        reason=None,
    )


def _build_tariff_segments(
    tariffs: list[TariffRecord],
    period_from: datetime,
    period_to: datetime,
) -> tuple[list[tuple[datetime, datetime, Decimal]], str | None]:
    overlapping = sorted(
        (t for t in tariffs if _tariff_overlaps(t, period_from, period_to)),
        key=lambda t: (t.valid_from, str(t.id)),
    )
    if not overlapping:
        return [], "tariff_gap"

    segments: list[tuple[datetime, datetime, Decimal]] = []
    cursor = period_from
    for tariff in overlapping:
        seg_start = max(tariff.valid_from, period_from)
        seg_end = min(tariff.valid_to, period_to) if tariff.valid_to is not None else period_to
        if seg_start > cursor:
            return [], "tariff_gap"
        if seg_start < cursor:
            return [], "tariff_overlap"
        if seg_end > seg_start:
            segments.append((seg_start, seg_end, tariff.price_per_unit))
            cursor = seg_end

    if cursor < period_to or not segments:
        return [], "tariff_gap"
    return segments, None


def evaluate_branch_resource_month(
    branch: BranchRecord,
    resource_type: ResourceTypeRecord,
    month: str,
    snapshot: ReadSnapshot,
) -> ResourceConsumptionRow:
    period_from, period_to = month_period_bounds_utc(month, branch.timezone)
    branch_meters = [
        item
        for item in snapshot.meters
        if item.archived_at is None
        and item.branch_id == branch.id
        and item.resource_type_id == resource_type.id
    ]
    meter_ids = {item.id for item in branch_meters}
    branch_readings = [
        item
        for item in snapshot.meter_readings
        if item.archived_at is None and item.meter_id in meter_ids
    ]
    branch_tariffs = [
        item
        for item in snapshot.tariffs
        if item.archived_at is None
        and item.branch_id == branch.id
        and item.resource_type_id == resource_type.id
    ]
    visitor_entry = next(
        (
            item
            for item in snapshot.visitor_statistics
            if item.archived_at is None and item.branch_id == branch.id and item.month == month
        ),
        None,
    )
    visitors_count = visitor_entry.visitors if visitor_entry is not None else None
    month_fee = sum(
        (
            tariff.fixed_monthly_rub
            for tariff in branch_tariffs
            if tariff.valid_from <= period_from
            and (tariff.valid_to is None or tariff.valid_to >= period_to)
        ),
        Decimal(0),
    )

    interval_result = evaluate_interval_consumption(
        branch_meters, branch_readings, period_from, period_to
    )
    segments_raw, tariff_error = _build_tariff_segments(branch_tariffs, period_from, period_to)
    single_tariff_price = (
        segments_raw[0][2] if len(segments_raw) == 1 and tariff_error is None else None
    )

    if interval_result.actual_quantity is None:
        estimated_cost: Decimal | None = None
        if interval_result.estimated_quantity is not None and tariff_error is None:
            if len(segments_raw) == 1:
                estimated_cost = round_money(
                    interval_result.estimated_quantity * segments_raw[0][2] + month_fee
                )
            else:
                seg_total = Decimal("0.00")
                all_segments_ok = True
                for seg_from, seg_to, price in segments_raw:
                    seg_res = evaluate_interval_consumption(
                        branch_meters, branch_readings, seg_from, seg_to
                    )
                    seg_qty = (
                        seg_res.actual_quantity
                        if seg_res.actual_quantity is not None
                        else seg_res.estimated_quantity
                    )
                    if seg_qty is None:
                        all_segments_ok = False
                        break
                    seg_total += round_money(seg_qty * price)
                if all_segments_ok:
                    estimated_cost = seg_total

        return ResourceConsumptionRow(
            branch_id=branch.id,
            resource_type_id=resource_type.id,
            resource_code=resource_type.code,
            resource_name=resource_type.name,
            unit=resource_type.unit,
            analytic_kind=resource_type.analytic_kind,
            month=month,
            period_from=period_from,
            period_to=period_to,
            quantity=None,
            estimated_quantity=interval_result.estimated_quantity,
            cost_rub=None,
            estimated_cost_rub=estimated_cost,
            intensity_area=None,
            intensity_visitors=None,
            visitors=visitors_count,
            is_estimated=interval_result.is_estimated,
            single_tariff_price=single_tariff_price,
            tariff_segments=(),
            quality=QualityStatus.INSUFFICIENT,
            reason=interval_result.reason,
            fixed_monthly_rub=month_fee,
        )

    actual_qty = interval_result.actual_quantity
    intensity_area = actual_qty / branch.area_m2 if branch.area_m2 > Decimal("0") else None
    intensity_visitors = (
        actual_qty / Decimal(visitors_count)
        if visitors_count is not None and visitors_count > 0
        else None
    )

    cost_rub: Decimal | None = None
    built_segments: list[TariffSegmentCost] = []
    reason: str | None = tariff_error

    if tariff_error is None:
        if len(segments_raw) == 1:
            seg_from, seg_to, price = segments_raw[0]
            seg_cost = round_money(actual_qty * price + month_fee)
            published = (snapshot.dataset_rounding or {}).get((branch.id, resource_type.id, month))
            if published is not None and published[:3] == (actual_qty, price, month_fee):
                seg_cost = published[3]
            built_segments.append(
                TariffSegmentCost(
                    valid_from=seg_from,
                    valid_to=seg_to,
                    price_per_unit=price,
                    quantity=actual_qty,
                    cost_rub=seg_cost,
                )
            )
            cost_rub = seg_cost
        else:
            running_cost = Decimal("0.00")
            missing_tariff_boundary = False
            for seg_from, seg_to, price in segments_raw:
                seg_res = evaluate_interval_consumption(
                    branch_meters, branch_readings, seg_from, seg_to
                )
                if seg_res.actual_quantity is None:
                    missing_tariff_boundary = True
                    break
                seg_cost = round_money(seg_res.actual_quantity * price)
                built_segments.append(
                    TariffSegmentCost(
                        valid_from=seg_from,
                        valid_to=seg_to,
                        price_per_unit=price,
                        quantity=seg_res.actual_quantity,
                        cost_rub=seg_cost,
                    )
                )
                running_cost += seg_cost
            if missing_tariff_boundary:
                reason = "tariff_boundary_reading_missing"
                built_segments = []
            else:
                cost_rub = running_cost

    if (
        reason is None
        and resource_type.analytic_kind == AnalyticKind.WATER
        and intensity_visitors is None
    ):
        reason = "zero_visitors" if visitors_count == 0 else "visitors_missing"

    if cost_rub is None or (
        resource_type.analytic_kind == AnalyticKind.WATER and intensity_visitors is None
    ):
        quality = QualityStatus.PARTIAL
    else:
        quality = QualityStatus.COMPLETE

    return ResourceConsumptionRow(
        branch_id=branch.id,
        resource_type_id=resource_type.id,
        resource_code=resource_type.code,
        resource_name=resource_type.name,
        unit=resource_type.unit,
        analytic_kind=resource_type.analytic_kind,
        month=month,
        period_from=period_from,
        period_to=period_to,
        quantity=actual_qty,
        estimated_quantity=None,
        cost_rub=cost_rub,
        estimated_cost_rub=None,
        intensity_area=intensity_area,
        intensity_visitors=intensity_visitors,
        visitors=visitors_count,
        is_estimated=False,
        single_tariff_price=single_tariff_price,
        tariff_segments=tuple(built_segments),
        quality=quality,
        reason=reason,
        fixed_monthly_rub=month_fee,
    )


def resolve_resource_type(
    snapshot: ReadSnapshot,
    resource_id: str | None,
) -> ResourceTypeRecord | None:
    if resource_id is None:
        return None
    trimmed = resource_id.strip()
    if not trimmed:
        return None
    matches = [
        item for item in snapshot.resource_types if str(item.id) == trimmed or item.code == trimmed
    ]
    matched = next((item for item in matches if item.archived_at is None), None) or (
        matches[0] if matches else None
    )
    if matched is None:
        raise NotFoundError("NOT_FOUND", "Тип ресурса не найден.")
    return matched


def build_consumption_report(
    snapshot: ReadSnapshot,
    scope: AccessScope,
    *,
    month: str,
    branch_id: UUID | None = None,
    region_id: UUID | None = None,
    settlement_id: UUID | None = None,
    resource_id: str | None = None,
) -> ConsumptionReport:
    parse_month_ym(month)
    scoped_branch_ids = resolve_scoped_branch_ids(
        scope,
        snapshot,
        region_id=region_id,
        settlement_id=settlement_id,
        branch_id=branch_id,
        include_archived=False,
    )
    target_resource = resolve_resource_type(snapshot, resource_id)
    branches = sorted(
        (b for b in snapshot.branches if b.archived_at is None and b.id in scoped_branch_ids),
        key=lambda b: (b.postal_code, str(b.id)),
    )
    resource_types = (
        [target_resource]
        if target_resource is not None
        else sorted(
            snapshot.resource_types,
            key=lambda rt: (rt.code, str(rt.id)),
        )
    )
    rt_by_id = {rt.id: rt for rt in resource_types}
    branch_by_id = {b.id: b for b in branches}

    active_pairs: set[tuple[UUID, UUID]] = set()
    meters_by_branch = defaultdict(list)
    meter_periods: dict[UUID, tuple[UUID, datetime, datetime]] = {}
    for meter in snapshot.meters:
        if meter.archived_at is not None:
            continue
        branch = branch_by_id.get(meter.branch_id)
        rt = rt_by_id.get(meter.resource_type_id)
        if branch is None or rt is None:
            continue
        meters_by_branch[branch.id].append(meter)
        p_from, p_to = month_period_bounds_utc(month, branch.timezone)
        if _meter_overlaps(meter, p_from, p_to):
            active_pairs.add((branch.id, rt.id))
            meter_periods[meter.id] = (branch.id, p_from, p_to)

    all_rows: list[ResourceConsumptionRow] = []
    branch_summaries: list[BranchMonthSummary] = []
    readings_by_branch = defaultdict(list)
    if meter_periods:
        earliest = min(start for _, start, _ in meter_periods.values())
        latest = max(end for _, _, end in meter_periods.values())
        for reading in snapshot.meter_readings:
            if not earliest <= reading.measured_at <= latest or reading.archived_at is not None:
                continue
            period = meter_periods.get(reading.meter_id)
            if period is not None:
                bid, p_from, p_to = period
                if p_from <= reading.measured_at <= p_to:
                    readings_by_branch[bid].append(reading)
    tariffs_by_branch = defaultdict(list)
    for tariff in snapshot.tariffs:
        if tariff.branch_id in branch_by_id and tariff.resource_type_id in rt_by_id:
            tariffs_by_branch[tariff.branch_id].append(tariff)
    visitors_by_branch = defaultdict(list)
    for visitor in snapshot.visitor_statistics:
        if visitor.month == month and visitor.branch_id in branch_by_id:
            visitors_by_branch[visitor.branch_id].append(visitor)

    for branch in branches:
        local_snapshot = replace(
            snapshot,
            meters=tuple(meters_by_branch[branch.id]),
            meter_readings=tuple(readings_by_branch[branch.id]),
            tariffs=tuple(tariffs_by_branch[branch.id]),
            visitor_statistics=tuple(visitors_by_branch[branch.id]),
        )
        branch_rows: list[ResourceConsumptionRow] = []
        for rt in resource_types:
            if (branch.id, rt.id) not in active_pairs:
                continue
            row = evaluate_branch_resource_month(branch, rt, month, local_snapshot)
            branch_rows.append(row)
            all_rows.append(row)

        if WORK_SERVICES_ID in rt_by_id:
            expense_total, receipt_count = service_expenses(snapshot, branch.id, month)
            if receipt_count:
                rt = rt_by_id[WORK_SERVICES_ID]
                p_from, p_to = month_period_bounds_utc(month, branch.timezone)
                row = ResourceConsumptionRow(
                    branch_id=branch.id,
                    resource_type_id=rt.id,
                    resource_code=rt.code,
                    resource_name=rt.name,
                    unit=rt.unit,
                    analytic_kind=rt.analytic_kind,
                    month=month,
                    period_from=p_from,
                    period_to=p_to,
                    quantity=None,
                    estimated_quantity=None,
                    cost_rub=expense_total,
                    estimated_cost_rub=None,
                    intensity_area=None,
                    intensity_visitors=None,
                    visitors=None,
                    is_estimated=False,
                    single_tariff_price=None,
                    tariff_segments=(),
                    quality=QualityStatus.COMPLETE,
                    reason=None,
                )
                branch_rows.append(row)
                all_rows.append(row)
        if not branch_rows:
            branch_summaries.append(
                BranchMonthSummary(
                    branch_id=branch.id,
                    month=month,
                    items=(),
                    total_cost_rub=Decimal("0.00"),
                    known_total_rub=Decimal("0.00"),
                    complete_count=0,
                    expected_count=0,
                    quality=QualityStatus.COMPLETE,
                )
            )
            continue

        known_costs = [row.cost_rub for row in branch_rows if row.cost_rub is not None]
        known_total = sum(known_costs, Decimal("0.00"))
        complete_count = len(known_costs)
        expected_count = len(branch_rows)
        if complete_count == expected_count:
            b_total: Decimal | None = known_total
            b_quality = QualityStatus.COMPLETE
        elif complete_count > 0:
            b_total = None
            b_quality = QualityStatus.PARTIAL
        else:
            b_total = None
            b_quality = QualityStatus.INSUFFICIENT

        branch_summaries.append(
            BranchMonthSummary(
                branch_id=branch.id,
                month=month,
                items=tuple(branch_rows),
                total_cost_rub=b_total,
                known_total_rub=known_total,
                complete_count=complete_count,
                expected_count=expected_count,
                quality=b_quality,
            )
        )

    breakdown: list[NetworkCostPart] = []
    for rt in resource_types:
        rt_rows = [row for row in all_rows if row.resource_type_id == rt.id]
        if not rt_rows:
            continue
        known_qtys = [row.quantity for row in rt_rows if row.quantity is not None]
        known_costs = [row.cost_rub for row in rt_rows if row.cost_rub is not None]
        known_cost_sum = sum(known_costs, Decimal("0.00"))
        all_qty_known = len(known_qtys) == len(rt_rows)
        all_cost_known = len(known_costs) == len(rt_rows)
        total_qty: Decimal | None = sum(known_qtys, Decimal("0")) if all_qty_known else None
        total_cost: Decimal | None = known_cost_sum if all_cost_known else None
        if all_cost_known:
            r_quality = QualityStatus.COMPLETE
            r_reason: str | None = None
        elif known_costs:
            r_quality = QualityStatus.PARTIAL
            r_reason = next(
                (row.reason for row in rt_rows if row.cost_rub is None and row.reason), None
            )
        else:
            r_quality = QualityStatus.INSUFFICIENT
            r_reason = next((row.reason for row in rt_rows if row.reason), None)

        breakdown.append(
            NetworkCostPart(
                resource_id=str(rt.id),
                resource_type_id=rt.id,
                name=rt.name,
                unit=rt.unit,
                quantity=total_qty,
                cost_rub=total_cost,
                known_total_rub=known_cost_sum,
                quality=r_quality,
                reason=r_reason,
            )
        )

    net_known_total = sum(
        (row.cost_rub for row in all_rows if row.cost_rub is not None), Decimal("0.00")
    )
    net_complete_count = sum(1 for row in all_rows if row.cost_rub is not None)
    net_expected_count = len(all_rows)
    if net_expected_count == 0:
        net_total: Decimal | None = Decimal("0.00")
        net_quality = QualityStatus.COMPLETE
    elif net_complete_count == net_expected_count:
        net_total = net_known_total
        net_quality = QualityStatus.COMPLETE
    elif net_complete_count > 0:
        net_total = None
        net_quality = QualityStatus.PARTIAL
    else:
        net_total = None
        net_quality = QualityStatus.INSUFFICIENT

    return ConsumptionReport(
        month=month,
        source_revision=snapshot.revision,
        rows=tuple(all_rows),
        branch_summaries=tuple(branch_summaries),
        resource_breakdown=tuple(breakdown),
        total_cost_rub=net_total,
        known_total_rub=net_known_total,
        complete_count=net_complete_count,
        expected_count=net_expected_count,
        quality=net_quality,
    )
