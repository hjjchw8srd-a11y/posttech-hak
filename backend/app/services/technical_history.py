from collections import defaultdict
from csv import DictReader
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
from io import TextIOWrapper
from pathlib import Path
from statistics import median
from zipfile import ZipFile

from app.domain.calculations import evaluate_branch_resource_month, month_period_bounds_utc
from app.domain.clock import resolve_timezone
from app.domain.common import BranchRecord, ReadingQuality, ReadingSource, ReadSnapshot
from app.domain.improvement_finance import bill, month_at
from app.schemas.engineering import ForecastValidation, ResourcePoint, TechnicalProfile
from app.schemas.improvements import MonthlyTariff, Resource, ResourceTariff
from app.services.equipment_energy import calculate_month
from app.storage.dataset_base import DatasetBase

D = Decimal
ZERO = D(0)
RESOURCES: tuple[Resource, ...] = ("electricity", "heat", "water", "gas")
UNITS = {"electricity": "кВт·ч", "heat": "Гкал", "water": "м³", "gas": "м³"}
DATASET = (
    Path(__file__).resolve().parents[3]
    / "data"
    / "synthetic"
    / "energy_v2_network_gas_personnel"
    / "heat-operations-v2-network-public.zip"
)
TABLES = "data/synthetic/energy_v2_network/public"


@lru_cache(maxsize=1)
def synthetic_drivers():
    weather = defaultdict(Decimal)
    hours = {}
    if DATASET.is_file():
        with ZipFile(DATASET) as archive:
            with TextIOWrapper(archive.open(f"{TABLES}/weather_daily.csv"), encoding="utf-8") as f:
                for row in DictReader(f):
                    weather[(row["location_id"], row["date"][:7])] += D(row["hdd_18"])
            with TextIOWrapper(
                archive.open(f"{TABLES}/heat_operation_hours.csv"),
                encoding="utf-8",
            ) as f:
                for row in DictReader(f):
                    hours[(row["branch_id"], row["month"][:7])] = D(row["working_hours"])
    return weather, hours


def local_month(when: datetime, branch: BranchRecord) -> str:
    return when.astimezone(resolve_timezone(branch.timezone)).strftime("%Y-%m")


@dataclass
class Observation:
    point: ResourcePoint
    known_at: datetime | None
    model_expected: Decimal | None = None
    model_source: str | None = None


class TechnicalHistory:
    def __init__(
        self,
        snapshot: ReadSnapshot,
        branch: BranchRecord,
        base: DatasetBase | None,
        profile: TechnicalProfile,
    ):
        self.branch = branch
        self.profile = profile
        meters = tuple(m for m in snapshot.meters if m.branch_id == branch.id)
        meter_ids = {m.id for m in meters}
        self.snapshot = replace(
            snapshot,
            meters=meters,
            meter_readings=tuple(r for r in snapshot.meter_readings if r.meter_id in meter_ids),
            tariffs=tuple(t for t in snapshot.tariffs if t.branch_id == branch.id),
            visitor_statistics=tuple(
                v for v in snapshot.visitor_statistics if v.branch_id == branch.id
            ),
        )
        self.resources = {
            r.analytic_kind.value: r
            for r in snapshot.resource_types
            if r.archived_at is None and r.analytic_kind.value in RESOURCES
        }
        receipt_pairs = {r.id: r.analytic_kind.value for r in self.resources.values()}
        self.receipts = {
            (receipt_pairs[r.resource_type_id], r.month): r
            for r in snapshot.monthly_receipts
            if r.branch_id == branch.id
            and r.archived_at is None
            and r.resource_type_id in receipt_pairs
        }
        self.regimes = {m.month: m for m in profile.regimes}
        self.equipment = tuple(e for e in snapshot.equipment if e.branch_id == branch.id)
        self.schedule_events = sorted(
            (
                e
                for e in snapshot.audit_logs
                if e.entity_id == branch.id
                and e.action == "branch.update"
                and e.before
                and e.after
                and e.before.get("schedule") != e.after.get("schedule")
            ),
            key=lambda e: e.created_at,
        )
        view = (base.branch_view(branch.id) or {}) if base else {}
        self.archive = view.get("months", {})
        self.passport = view.get("passport", {})
        self._observations: dict[tuple[Resource, str], Observation] = {}

    def tariff(self, resource: Resource, month: str) -> MonthlyTariff | None:
        if resource == "heat" and self.profile.heating_billing == "fixed":
            return MonthlyTariff(
                kind="fixed", reference="Фиксированная плата за тепло по профилю ОПС"
            )
        kind = self.resources.get(resource)
        if kind is None:
            return None
        start, end = month_period_bounds_utc(month, self.branch.timezone)
        rows = sorted(
            (
                t
                for t in self.snapshot.tariffs
                if t.resource_type_id == kind.id
                and t.archived_at is None
                and t.valid_from < end
                and (t.valid_to is None or t.valid_to > start)
            ),
            key=lambda t: t.valid_from,
        )
        if not rows:
            return None
        first = rows[0]
        cursor = start
        for row in rows:
            if (
                max(start, row.valid_from) != cursor
                or row.price_per_unit != first.price_per_unit
                or row.fixed_monthly_rub != first.fixed_monthly_rub
            ):
                return None
            cursor = min(end, row.valid_to or end)
        if cursor != end:
            return None
        return MonthlyTariff(
            kind="fixed" if not first.price_per_unit else "linear",
            unit_price=first.price_per_unit,
            fixed_rub=first.fixed_monthly_rub,
            reference=f"Тариф ОПС за {month} · "
            + ", ".join(f"{str(row.id)[:8]}/v{row.version}" for row in rows),
        )

    def quote_tariffs(self, month: str) -> dict[Resource, ResourceTariff]:
        return {
            kind: ResourceTariff(rate=rate)
            for kind in RESOURCES
            if (rate := self.tariff(kind, month)) is not None
        }

    def drivers(self, month: str) -> tuple[Decimal | None, Decimal | None, str | None]:
        if regime := self.regimes.get(month):
            return regime.opening_hours, regime.hdd, regime.source
        if month in self.archive and self.passport:
            weather, hours = synthetic_drivers()
            hdd = weather.get((self.passport.get("location_id"), month))
            opened = hours.get((self.branch.dataset_code, month))
            if opened is not None or hdd is not None:
                return opened, hdd, "Датасет 2.1"
        return None, None, None

    def observe(self, resource: Resource, month: str) -> Observation:
        key = (resource, month)
        if key in self._observations:
            return self._observations[key]
        kind = self.resources.get(resource)
        if kind is None:
            return Observation(ResourcePoint(month=month), None)

        start, end = month_period_bounds_utc(month, self.branch.timezone)
        meter_ids = {m.id for m in self.snapshot.meters if m.resource_type_id == kind.id}
        readings = [
            r
            for r in self.snapshot.meter_readings
            if r.meter_id in meter_ids
            and r.archived_at is None
            and r.quality == ReadingQuality.ACTUAL
            and r.measured_at <= end
        ]
        live = any(r.source != ReadingSource.SEED and start <= r.measured_at for r in readings)
        archive = self.archive.get(month, {}).get(resource, {})
        receipt = self.receipts.get(key)
        row = None
        if (not archive or live or receipt) and readings:
            row = evaluate_branch_resource_month(
                self.branch,
                kind,
                month,
                replace(self.snapshot, meter_readings=tuple(readings)),
            )
        meter = row.quantity if row and not row.is_estimated else None
        archived = archive.get("actual")
        compare = meter if meter is not None else D(archived) if archived is not None else None
        tariff = self.tariff(resource, month)
        visitors = next(
            (
                v.visitors
                for v in self.snapshot.visitor_statistics
                if v.archived_at is None and v.month == month
            ),
            None,
        )
        hours, hdd, driver_source = self.drivers(month)
        flags = []
        if any(start <= event.created_at < end for event in self.schedule_events):
            flags.append("Изменился график ОПС")
        adjustment = ZERO
        if resource == "electricity":
            if any(
                any(
                    revision.profile.effective_on.isoformat()[:7] == month
                    for revision in e.energy_history
                )
                or (e.installed_on is not None and e.installed_on.isoformat()[:7] == month)
                for e in self.equipment
            ):
                flags.append("Изменилось оборудование")
            if live or receipt:
                _, tracked = calculate_month(
                    tuple(e for e in self.equipment if e.energy_history),
                    month,
                )
                adjustment = sum((value for _, value in tracked), ZERO)

        point = ResourcePoint(
            month=month,
            flags=flags,
            visitors=visitors,
            opening_hours=hours,
            hdd=hdd,
            driver_source=driver_source,
            equipment_adjustment=adjustment,
            unit_price=tariff.unit_price if tariff else None,
        )
        known_at = end
        if receipt and receipt.quantity is not None:
            point.actual, point.source = receipt.quantity, "receipt"
            known_at = max(receipt.updated_at, end)
            if compare is not None and abs(compare - receipt.quantity) >= D(".001"):
                point.disagree_quantity = compare
                point.flags.append("Подтверждённая квитанция расходится с учётом")
            point.cost_rub = receipt.cost_rub
        elif meter is not None:
            point.actual, point.source, point.cost_rub = (
                meter,
                "meter" if live else "dataset",
                row.cost_rub,
            )
            known_at = max(
                (r.updated_at for r in readings if r.source != ReadingSource.SEED),
                default=end,
            )
        elif archived is not None:
            point.actual, point.source = D(archived), "dataset"
            if archive.get("cost_rub") is not None:
                point.cost_rub = D(archive["cost_rub"])
        if (
            point.actual is not None and point.cost_rub is None and tariff
            and not (tariff.kind == "fixed" and tariff.unit_price is None)
        ):
            point.cost_rub = bill(point.actual, tariff)
        archived_prediction = archive.get("forecast") if point.source == "dataset" else None
        cached = Observation(
            point,
            known_at,
            D(archived_prediction) if archived_prediction is not None else None,
            f"Модель датасета {archive.get('forecast_source', '2.1')}"
            if archived_prediction
            else None,
        )
        self._observations[key] = cached
        return cached

    def before(self, resource: Resource, month: str, now: datetime, count=36) -> list[Observation]:
        return [
            self.observe(resource, period)
            for offset in range(1 - count, 1)
            if (period := month_at(month, offset)) >= "1970-01"
            and month_period_bounds_utc(period, self.branch.timezone)[1] <= now
        ]


def normalized(point: ResourcePoint, resource: Resource) -> tuple[Decimal, Decimal] | None:
    if point.actual is None:
        return None
    if resource == "water":
        scale = D(point.visitors or 0)
    elif resource in ("heat", "gas"):
        scale = point.hdd or ZERO
    else:
        scale = point.opening_hours or ZERO
    quantity = point.actual - point.equipment_adjustment
    return (quantity / scale, scale) if scale > 0 and quantity >= 0 else None


def predict(
    prior: list[ResourcePoint],
    current: ResourcePoint,
    resource: Resource,
) -> tuple[Decimal | None, Decimal | None]:
    usable = [p for p in prior if p.actual is not None]
    seasonal = next((p.actual for p in usable if p.month == month_at(current.month, -12)), None)
    if len(usable) < 3:
        return None, seasonal
    current_scale = (
        D(current.visitors or 0)
        if resource == "water"
        else current.hdd
        if resource in ("heat", "gas")
        else current.opening_hours
    )
    if current_scale:
        normalized_usable = [(p, normalized(p, resource)) for p in usable]
        samples = [
            item[0]
            for p, item in normalized_usable
            if item and (resource not in ("heat", "gas") or complex_season(p.month, current.month))
        ]
        if len(samples) >= 3:
            return max(
                ZERO, median(samples[-12:]) * current_scale + current.equipment_adjustment
            ), seasonal
    if resource == "water" and not current.visitors:
        return None, seasonal
    similar = [
        p.actual - p.equipment_adjustment
        for p in usable
        if p.actual is not None
        and p.actual >= p.equipment_adjustment
        and (resource in ("electricity", "water") or p.month[-2:] == current.month[-2:])
    ]
    if resource in ("heat", "gas") and not similar:
        return None, seasonal
    if not similar:
        return None, seasonal
    return median(similar[-6:]) + current.equipment_adjustment, seasonal


def complex_season(left: str, right: str) -> bool:
    distance = abs(int(left[-2:]) - int(right[-2:]))
    return min(distance, 12 - distance) <= 2


def forecast_history(
    observations: list[Observation],
    resource: Resource,
    timezone: str,
    exclude_from_training: str | None = None,
) -> tuple[list[ResourcePoint], ForecastValidation]:
    points = []
    errors = []
    paired = []
    covered = []
    for index, observed in enumerate(observations):
        point = observed.point.model_copy(deep=True)
        period_start, _ = month_period_bounds_utc(point.month, timezone)
        usable = [
            item.point
            for item in observations[:index]
            if (item.known_at is None or item.known_at <= period_start)
            and (exclude_from_training is None or item.point.month < exclude_from_training)
        ]
        expected, seasonal = predict(usable, point, resource)
        if observed.model_expected is not None and (
            exclude_from_training is None or point.month < exclude_from_training
        ):
            expected = observed.model_expected
            point.expected_source = observed.model_source
        elif expected is not None:
            point.expected_source = "Предыдущие сопоставимые месяцы ОПС"
        point.expected = expected
        if expected is not None:
            comparable_errors = [
                error
                for error, known_at, month in errors
                if known_at <= period_start
                and (exclude_from_training is None or month < exclude_from_training)
                and month < month_at(point.month, -1)
            ]
            prior_errors = sorted(comparable_errors[-8:])
            if len(prior_errors) >= 3:
                radius = max(expected * D(".10"), prior_errors[(9 * len(prior_errors) - 1) // 10])
                point.lower, point.upper = max(ZERO, expected - radius), expected + radius
            if point.actual is not None:
                absolute = abs(point.actual - expected)
                errors.append((absolute, observed.known_at or period_start, point.month))
                if seasonal is not None:
                    paired.append((absolute, abs(point.actual - seasonal)))
                if point.upper is not None and point.lower is not None:
                    covered.append(point.lower <= point.actual <= point.upper)
        points.append(point)
    return points, ForecastValidation(
        observations=len(paired),
        mae=sum(a for a, _ in paired) / D(len(paired)) if paired else None,
        seasonal_mae=sum(b for _, b in paired) / D(len(paired)) if paired else None,
        interval_count=len(covered),
        interval_coverage=D(sum(covered)) / len(covered) if covered else None,
    )
