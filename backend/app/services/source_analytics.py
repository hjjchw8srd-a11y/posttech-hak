import csv
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import lru_cache
from io import BytesIO, TextIOWrapper
from uuid import UUID
from zipfile import ZipFile

from app.domain.common import ValidationDomainError
from app.domain.forecasts import UNITS, ForecastResult
from app.schemas.ml_demo import ForecastAvailability
from app.schemas.source_analytics import (
    SourceAnalyticsDTO,
    SourceAnalyticsQuery,
    SourceAnalyticsRowDTO,
    SourceComparisonDTO,
    SourcePeriodStatsDTO,
)
from app.services.forecasts import ForecastLookup
from app.services.source_peers import DEMO_MONTH, REVIEW_SCOPES, peer_assessments, peer_coverage
from app.storage.forecast_codec import PUBLIC_ROOT


@dataclass(frozen=True)
class SourceBranch:
    id: UUID
    source_id: str
    settlement: str
    automation: str


@dataclass(frozen=True)
class ActualInterval:
    identifier: str
    branch: str
    start: date
    end: date
    actual: Decimal
    area: Decimal | None
    hdd: Decimal | None
    cost: Decimal | None


def value(raw: str) -> Decimal | None:
    return Decimal(raw) if raw else None


def text(number: Decimal | None) -> str | None:
    return format(number, "f") if number is not None else None


def shift_month(month: str, offset: int) -> str | None:
    start = date.fromisoformat(f"{month}-01")
    year, index = divmod(start.year * 12 + start.month - 1 + offset, 12)
    return f"{year:04d}-{index + 1:02d}" if 1 <= year <= 9999 else None


@lru_cache(maxsize=2)
def observed_months(payload: bytes) -> dict[str, tuple[ActualInterval, ...]]:
    by_month = defaultdict(list)
    with (
        ZipFile(BytesIO(payload)) as archive,
        archive.open(PUBLIC_ROOT + "heat_intervals.csv") as stream,
    ):
        for row in csv.DictReader(TextIOWrapper(stream, encoding="utf-8", newline="")):
            start, end = row["start_date"], row["end_date"]
            if (
                row["accounting_boundary"] != "branch_individual"
                or row["meter_scope"] != "heating_only"
                or not row["branch_attributed_gcal"]
                or start[8:] != "01"
                or end[8:] != "01"
                or end[:7] != shift_month(start[:7], 1)
            ):
                continue
            cost = row["cost_rub"] if (
                row["cost_status"] == "exact"
                and row["payment_scheme"] in {"gcal_metered", "two_part_gcal"}
            ) else ""
            by_month[start[:7]].append(ActualInterval(
                row["interval_id"], row["branch_id"], date.fromisoformat(start),
                date.fromisoformat(end), Decimal(row["branch_attributed_gcal"]),
                value(row["heated_area_m2"]), value(row["hdd_18"]), value(cost),
            ))
    output = {}
    for month, candidates in by_month.items():
        counts = Counter(row.branch for row in candidates)
        output[month] = tuple(row for row in candidates if counts[row.branch] == 1)
    return output


def total(amounts: list[Decimal]) -> str | None:
    return text(sum(amounts, Decimal(0))) if amounts else None


def stats(
    month: str, observations: list[ActualInterval], predictions: dict[str, ForecastResult],
) -> SourcePeriodStatsDTO:
    matched = [
        (row.actual, prediction.forecast)
        for row in observations
        if (prediction := predictions.get(row.identifier)) is not None
        and prediction.forecast is not None
    ]
    costs = [row.cost for row in observations if row.cost is not None]
    return SourcePeriodStatsDTO(
        month=month, observed_count=len(observations), priced_count=len(costs),
        paired_count=len(matched), actual=total([row.actual for row in observations]),
        known_cost=total(costs), paired_actual=total([actual for actual, _ in matched]),
        forecast=total([forecast for _, forecast in matched]),
    )


def comparison(
    month: str | None, actual: list[ActualInterval], baseline: list[ActualInterval],
) -> SourceComparisonDTO:
    known = {row.branch: row.actual for row in baseline}
    matched = [row for row in actual if row.branch in known]
    before = sum((known[row.branch] for row in matched), Decimal(0))
    after = sum((row.actual for row in matched), Decimal(0))
    return SourceComparisonDTO(
        month=month, matched_count=len(matched),
        actual=text(after) if matched else None, baseline=text(before) if matched else None,
        change_pct=text((after - before) * 100 / before) if before else None,
    )


def source_row(
    row: ActualInterval, branch: SourceBranch, prediction: ForecastResult | None,
    status: ForecastAvailability,
) -> SourceAnalyticsRowDTO:
    flagged = prediction is not None and prediction.anomaly_status == "above_threshold"
    recommendation = None
    if flagged:
        recommendation = (
            "Проверить настройки погодозависимой автоматики и график отопления."
            if branch.automation == "yes"
            else "Проверить график отопления, регулировку и подтверждение показаний."
        )
    forecast_status = prediction.forecast_status if prediction else status
    return SourceAnalyticsRowDTO(
        branch_id=branch.id, source_branch_id=row.branch, settlement=branch.settlement,
        interval_id=row.identifier, period_start=row.start, period_end=row.end,
        actual=format(row.actual, "f"), heated_area=text(row.area), hdd=text(row.hdd),
        usage_per_m2=text(row.actual / row.area) if row.area and row.area > 0 else None,
        cost=text(row.cost), forecast=text(prediction.forecast) if prediction else None,
        upper_bound=text(prediction.upper_bound) if prediction else None,
        excess=text(prediction.excess) if prediction else None,
        excess_cost=text(prediction.excess_cost) if prediction else None,
        forecast_status=forecast_status, anomaly_status=(
            prediction.anomaly_status if prediction else "unknown"
        ), recommendation=recommendation,
    )


def build_resource_analytics(
    payload: bytes, branches: dict[str, SourceBranch], query: SourceAnalyticsQuery,
    lookup: ForecastLookup, has_operations: bool = False,
) -> SourceAnalyticsDTO:
    source = observed_months(payload)
    months = sorted(
        source, key=lambda item: (has_operations and item == DEMO_MONTH, item), reverse=True,
    )
    month = query.month or months[0]
    try:
        preceding = shift_month(month, -1)
        prior_year = shift_month(month, -12)
    except ValueError as exc:
        raise ValidationDomainError("INVALID_SOURCE_MONTH", "Некорректный месяц.") from exc

    def observations(key: str | None) -> list[ActualInterval]:
        if query.resource != "heat" or key is None:
            return []
        return [row for row in source.get(key, ()) if row.branch in branches]

    actual = observations(month)
    predictions = (
        {row.source_interval_id: row for row in lookup.batch.results} if lookup.batch else {}
    )
    default_status = "missing" if lookup.status == "available" else lookup.status
    rows = [
        source_row(row, branches[row.branch], predictions.get(row.identifier), default_status)
        for row in actual
    ]
    peer_based = has_operations and query.resource == "heat"
    assessments = peer_assessments(payload, month) if peer_based else {}
    for row in rows:
        row.peers = assessments.get(row.source_branch_id)
    if peer_based:
        anomalies = [row for row in rows if row.peers and row.peers.alert]
        share, covered = peer_coverage([assessments[key] for key in branches if key in assessments])
        assessed = covered > 0
        excess_costs = [Decimal(row.peers.excess_cost) for row in anomalies
                        if row.peers and row.peers.excess_cost is not None]
    else:
        anomalies = [row for row in rows if row.anomaly_status == "above_threshold"]
        assessed = any(row.anomaly_status != "unknown" for row in rows)
        excess_costs = [
            Decimal(row.excess_cost) for row in anomalies if row.excess_cost is not None
        ]
        share, covered = None, None
    area_rows = [(row.actual, row.area) for row in actual if row.area is not None and row.area > 0]
    weather_rows = [
        (row.actual, row.area * row.hdd) for row in actual
        if row.area is not None and row.area > 0 and row.hdd is not None and row.hdd > 0
    ]
    selected = rows if query.view == "consumption" else anomalies
    if query.view == "recommendations":
        if peer_based:
            selected = [row for row in rows if row.peers and row.peers.review in REVIEW_SCOPES]
        else:
            selected = [row for row in selected if row.recommendation is not None]
    if peer_based and (query.view == "recommendations" or query.sort == "-excess"):
        selected.sort(key=lambda row: (
            row.peers is None or row.peers.excess_cost is None,
            -Decimal((row.peers.excess_cost if row.peers else None) or 0), row.source_branch_id,
        ))
    elif query.sort != "branch":
        attribute = {"-actual": "actual", "-cost": "cost", "-excess": "excess"}[query.sort]
        selected.sort(key=lambda row: (
            getattr(row, attribute) is None, -Decimal(getattr(row, attribute) or 0),
            row.source_branch_id,
        ))
    else:
        selected.sort(key=lambda row: row.source_branch_id)
    timeline = [item for offset in range(-5, 1) if (item := shift_month(month, offset))]
    summary = stats(month, actual, predictions)
    return SourceAnalyticsDTO(
        month=month, resource=query.resource, unit=UNITS[query.resource],
        status=("resource_not_recorded" if query.resource != "heat" else (
            "available" if actual else "missing"
        )),
        forecast_status="available" if summary.paired_count else default_status,
        months=months, branch_count=len(branches), summary=summary,
        dynamics=[
            stats(item, observations(item), predictions) for item in timeline[:-1]
        ] + [summary],
        previous_month=comparison(preceding, actual, observations(preceding)),
        previous_year=comparison(prior_year, actual, observations(prior_year)),
        usage_per_m2=text(sum(v for v, _ in area_rows) / sum(w for _, w in area_rows))
        if area_rows else None,
        intensity_count=len(area_rows),
        usage_per_m2_hdd=text(sum(v for v, _ in weather_rows) / sum(w for _, w in weather_rows))
        if weather_rows else None,
        weather_count=len(weather_rows),
        anomaly_count=len(anomalies) if assessed else None, known_excess_cost=total(excess_costs),
        peer_based=peer_based, peer_coverage=covered, peer_excess_share=text(share),
        items=selected[query.offset:query.offset + query.limit], total=len(selected),
        limit=query.limit, offset=query.offset,
    )
