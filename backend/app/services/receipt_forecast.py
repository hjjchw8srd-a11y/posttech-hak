import json
import re
import subprocess
from collections.abc import Callable
from contextlib import closing
from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from sqlite3 import connect
from threading import Lock
from uuid import UUID

from app.config import Settings
from app.domain.calculations import (
    adjacent_months,
    build_consumption_report,
    format_decimal_up_to_6,
    format_money_str,
    month_period_bounds_utc,
)
from app.domain.clock import resolve_timezone
from app.domain.common import (
    AnalyticKind,
    BranchRecord,
    ReadingSource,
    ReadSnapshot,
    ResourceTypeRecord,
)
from app.schemas.receipts import (
    ElectricityExpectationDTO,
    ReceiptExpectationDTO,
    ReceiptForecastDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.equipment_energy import calculate_month
from app.services.receipt_peers import estimate_receipt_from_peers
from app.storage.dataset_base import DatasetBase

PROJECT_ROOT = Path(__file__).resolve().parents[3]
MIN_MONTHS = 12
MAX_MONTHS = 36
CACHE_LOCKS = tuple(Lock() for _ in range(32))


@lru_cache(maxsize=4)
def _read_frozen_forecasts(path: Path, modified_ns: int) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def frozen_forecasts(settings: Settings, base: DatasetBase | None, month: str) -> dict | None:
    path = settings.forecast_demo_file
    if base is None or base.holdout_month != month or path is None:
        return None
    try:
        data = _read_frozen_forecasts(path, path.stat().st_mtime_ns)
        if (
            data["month"] == month and data["as_of"] == f"{month}-01"
            and data["synthetic"] is True and isinstance(data["predictions"], dict)
        ):
            return data
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def forecast_charge(
    snapshot: ReadSnapshot,
    branch: BranchRecord,
    resource: ResourceTypeRecord,
    month: str,
    quantity: Decimal,
) -> str | None:
    start, end = month_period_bounds_utc(month, branch.timezone)
    tariffs = [
        item
        for item in snapshot.tariffs
        if item.branch_id == branch.id
        and item.resource_type_id == resource.id
        and item.archived_at is None
        and item.valid_from < end
        and (item.valid_to is None or item.valid_to > start)
    ]
    if len(tariffs) != 1:
        return None
    tariff = tariffs[0]
    if tariff.valid_from > start or (tariff.valid_to is not None and tariff.valid_to < end):
        return None
    return format_money_str(quantity * tariff.price_per_unit + tariff.fixed_monthly_rub)


def known_history(
    base: DatasetBase | None,
    auth: AuthenticatedContext,
    branch: BranchRecord,
    resource: ResourceTypeRecord,
    month: str,
    live_periods: set[str] | None = None,
) -> tuple[dict[str, str], list[str]]:
    view = base.branch_view(branch.id) if base else None
    archive = view["months"] if view else {}
    resource_key = resource.analytic_kind.value
    facts = {
        period: entry[resource_key]["actual"]
        for period, entry in archive.items()
        if period <= month and entry.get(resource_key, {}).get("actual") is not None
    }
    for receipt in auth.snapshot.monthly_receipts:
        if (
            receipt.branch_id == branch.id
            and receipt.resource_type_id == resource.id
            and receipt.month <= month
            and receipt.archived_at is None
            and receipt.quantity is not None
        ):
            facts[receipt.month] = str(receipt.quantity)
            if live_periods is not None:
                live_periods.add(receipt.month)
    required = [month]
    for _ in range(MAX_MONTHS - 1):
        previous = adjacent_months(required[-1])[0]
        if previous < "1970-01" or (
            len(required) >= MIN_MONTHS and previous < min(facts, default=month)
        ):
            break
        required.append(previous)
    required.reverse()

    meter_ids = {
        meter.id
        for meter in auth.snapshot.meters
        if meter.branch_id == branch.id and meter.resource_type_id == resource.id
    }
    readings = [
        reading
        for reading in auth.snapshot.meter_readings
        if reading.meter_id in meter_ids and reading.archived_at is None
    ]
    for period in required:
        if period in facts or not readings:
            continue
        start, end = month_period_bounds_utc(period, branch.timezone)
        period_readings = [r for r in readings if start <= r.measured_at <= end]
        if not period_readings:
            continue
        report = build_consumption_report(
            auth.snapshot,
            auth.scope,
            month=period,
            branch_id=branch.id,
            resource_id=str(resource.id),
        )
        for entry in report.rows:
            if entry.quantity is not None and not entry.is_estimated:
                facts[period] = str(entry.quantity)
                if live_periods is not None and any(
                    reading.source != ReadingSource.SEED for reading in period_readings
                ):
                    live_periods.add(period)
    return (
        {period: facts[period] for period in required if period in facts},
        [period for period in required if period not in facts],
    )


def forecast_receipt(
    settings: Settings,
    base: DatasetBase | None,
    auth: AuthenticatedContext,
    branch: BranchRecord,
    resource: ResourceTypeRecord,
    month: str,
    now: datetime,
) -> ReceiptForecastDTO:
    _, period_end = month_period_bounds_utc(month, branch.timezone)
    _, target = adjacent_months(month)
    result = ReceiptForecastDTO(month=target, unit=resource.unit.value)
    if now < period_end:
        return result.model_copy(update={"reason": "month_open"})
    if not any(
        r.branch_id == branch.id
        and r.resource_type_id == resource.id
        and r.month == month
        and r.archived_at is None
        and r.quantity is not None
        for r in auth.snapshot.monthly_receipts
    ):
        return result.model_copy(update={"reason": "receipt_quantity_required"})

    return forecast_for_month(settings, base, auth, branch, resource, target, now)


def forecast_for_month(
    settings: Settings,
    base: DatasetBase | None,
    auth: AuthenticatedContext,
    branch: BranchRecord,
    resource: ResourceTypeRecord,
    target: str,
    now: datetime,
) -> ReceiptForecastDTO:
    result = ReceiptForecastDTO(month=target, unit=resource.unit.value)
    month, _ = adjacent_months(target)
    live_periods: set[str] = set()
    facts, missing = known_history(base, auth, branch, resource, month, live_periods)
    if missing or len(facts) < MIN_MONTHS:
        return result.model_copy(update={"reason": "missing_history", "missing_months": missing})

    code = branch.dataset_code
    if (
        settings.forecast_features_dir is None
        or settings.forecast_python is None
        or not code
        or not re.fullmatch(r"OPS-[0-9]{4,10}", code)
    ):
        return result.model_copy(update={"reason": "features_unavailable"})
    feature_file = settings.forecast_features_dir / resource.analytic_kind.value / f"{code}.csv"
    if not feature_file.is_file():
        return result.model_copy(update={"reason": "features_unavailable"})

    demo = frozen_forecasts(settings, base, target)
    local_date = now.astimezone(resolve_timezone(branch.timezone)).date()
    as_of = demo["as_of"] if demo else local_date.isoformat()
    adjustment = Decimal(0)
    if resource.analytic_kind == AnalyticKind.ELECTRICITY:
        equipment = tuple(
            item
            for item in auth.snapshot.equipment
            if item.branch_id == branch.id and item.energy_history
        )
        for period in sorted(live_periods.intersection(facts)):
            _, items = calculate_month(equipment, period)
            normalized = Decimal(facts[period]) - sum((energy for _, energy in items), Decimal(0))
            if normalized < 0:
                return result.model_copy(update={"reason": "equipment_exceeds_history"})
            facts[period] = str(normalized)
        _, items = calculate_month(equipment, target)
        adjustment = sum((energy for _, energy in items), Decimal(0))

    def predict() -> ReceiptForecastDTO:
        try:
            completed = subprocess.run(
                [
                    str(settings.forecast_python.resolve()),
                    "-m",
                    "tools.energy_dataset.forecast_next_month",
                    "--branch-code",
                    code,
                    "--resource",
                    resource.analytic_kind.value,
                    "--as-of",
                    as_of,
                    "--features",
                    str(feature_file.resolve()),
                    "--forecast-month",
                    target,
                ],
                input=json.dumps(facts).encode("utf-8"),
                capture_output=True,
                cwd=PROJECT_ROOT,
                timeout=15,
                check=True,
            )
            reply = json.loads(completed.stdout)
            if reply.get("reason") == "features_unavailable":
                return result.model_copy(update={"reason": "features_unavailable"})
            quantity = Decimal(reply["forecast"])
            if not quantity.is_finite() or not 0 <= quantity < Decimal("1e12"):
                return result.model_copy(update={"reason": "prediction_unavailable"})
        except (
            OSError,
            subprocess.SubprocessError,
            json.JSONDecodeError,
            KeyError,
            InvalidOperation,
            TypeError,
            UnicodeDecodeError,
        ):
            return result.model_copy(update={"reason": "prediction_unavailable"})
        return result.model_copy(
            update={
                "calculated_on": as_of,
                "quantity": format_decimal_up_to_6(quantity),
            }
        )

    kind = resource.analytic_kind.value
    bundle = (
        "energy_v2_network_gas_personnel_training"
        if kind in ("gas", "personnel")
        else "energy_v2_network_training"
    )
    model_dir = PROJECT_ROOT / "data" / "synthetic" / bundle / "forecast_ml"
    paths = [
        feature_file,
        model_dir / f"{kind}.txt",
        model_dir / f"{kind}.joblib",
        model_dir / "metrics.json",
        PROJECT_ROOT / "tools/energy_dataset/forecast_next_month.py",
        PROJECT_ROOT / "tools/energy_dataset/train_ml.py",
    ]
    identities = []
    for path in paths:
        try:
            stat = path.stat()
            identities.append((str(path.resolve()), stat.st_size, stat.st_mtime_ns))
        except FileNotFoundError:
            identities.append((str(path.resolve()),))
    key_data = [
        str(branch.id),
        str(resource.id),
        target,
        as_of,
        facts,
        identities,
        str(settings.forecast_python.resolve()),
    ]
    key = sha256(json.dumps(key_data, sort_keys=True).encode()).hexdigest()
    assert settings.state_file is not None
    result = cached_prediction(
        settings.state_file.with_suffix(".forecasts.sqlite3"),
        key,
        predict,
        ops_dsn=settings.ops_database_dsn.get_secret_value()
        if settings.storage_backend == "postgres" else None,
    )
    if result.quantity is None:
        return result
    quantity = Decimal(result.quantity) + adjustment
    if quantity < 0:
        return result.model_copy(update={"quantity": None, "reason": "equipment_exceeds_history"})
    return result.model_copy(
        update={
            "quantity": format_decimal_up_to_6(quantity),
            "cost_rub": forecast_charge(auth.snapshot, branch, resource, target, quantity),
        }
    )


def receipt_equipment_kwh(snapshot: ReadSnapshot, branch_id: UUID, month: str) -> Decimal:
    equipment = tuple(item for item in snapshot.equipment if item.branch_id == branch_id)
    _, items = calculate_month(equipment, month)
    return sum((energy for _, energy in items), Decimal(0))


def compare_receipt(
    settings: Settings,
    base: DatasetBase | None,
    auth: AuthenticatedContext,
    branch: BranchRecord,
    resource: ResourceTypeRecord,
    month: str,
    now: datetime,
    archived_forecast: str | None,
    equipment_kwh: Decimal | None = None,
) -> ReceiptExpectationDTO:
    receipt = next(
        (
            item
            for item in auth.snapshot.monthly_receipts
            if item.branch_id == branch.id
            and item.resource_type_id == resource.id
            and item.month == month
            and item.archived_at is None
        ),
        None,
    )
    actual = receipt.quantity if receipt else None
    result = ReceiptExpectationDTO(
        month=month,
        unit=resource.unit.value,
        actual_quantity=format_decimal_up_to_6(actual) if actual is not None else None,
    )
    _, end = month_period_bounds_utc(month, branch.timezone)
    if now < end:
        return result.model_copy(update={"reason": "month_open"})
    if base is not None and base.holdout_month == month and branch.dataset_code:
        frozen = frozen_forecasts(settings, base, month)
        by_resource = frozen["predictions"].get(branch.dataset_code, {}) if frozen else {}
        raw = by_resource.get(resource.analytic_kind.value)
        if raw is None:
            return result.model_copy(update={"reason": "features_unavailable"})
        predicted = Decimal(raw)
        return result.model_copy(update={
            "source": "model",
            "is_frozen": True,
            "calculated_on": frozen["as_of"],
            "quantity": format_decimal_up_to_6(predicted),
            "deviation_quantity": (
                format_decimal_up_to_6(actual - predicted) if actual is not None else None
            ),
            "deviation_pct": (
                format_decimal_up_to_6(100 * (actual - predicted) / predicted)
                if actual is not None and predicted else None
            ),
        })
    if branch.dataset_code is None and branch.placement_type and branch.heated_area_m2 is not None:
        estimate = estimate_receipt_from_peers(base, auth, branch, resource, month)
        expected = estimate.quantity
        if expected is not None and resource.analytic_kind is AnalyticKind.ELECTRICITY:
            expected += (
                equipment_kwh if equipment_kwh is not None
                else receipt_equipment_kwh(auth.snapshot, branch.id, month)
            )
            if expected < 0:
                return result.model_copy(update={"reason": "equipment_exceeds_baseline"})
        difference = actual - expected if actual is not None and expected is not None else None
        return result.model_copy(update={
            "source": "peer_median" if expected is not None else None,
            "quantity": format_decimal_up_to_6(expected) if expected is not None else None,
            "deviation_quantity": (
                format_decimal_up_to_6(difference) if difference is not None else None
            ),
            "deviation_pct": (
                format_decimal_up_to_6(difference * 100 / expected)
                if difference is not None and expected else None
            ),
            "peer_count": estimate.count,
            "peer_month": estimate.month,
            "peer_relaxed": estimate.relaxed,
            "reason": estimate.reason,
        })
    prediction = (
        forecast_for_month(settings, base, auth, branch, resource, month, now)
        if settings.forecast_features_dir and settings.forecast_python
        else ReceiptForecastDTO(
            month=month, unit=resource.unit.value, reason="features_unavailable"
        )
    )
    quantity = Decimal(prediction.quantity) if prediction.quantity is not None else None
    source = "model" if quantity is not None else None
    if (
        quantity is None
        and archived_forecast is not None
        and prediction.reason != "equipment_exceeds_history"
    ):
        if resource.analytic_kind is AnalyticKind.ELECTRICITY and equipment_kwh is None:
            equipment_kwh = receipt_equipment_kwh(auth.snapshot, branch.id, month)
        candidate = Decimal(archived_forecast) + (equipment_kwh or Decimal(0))
        if candidate >= 0:
            quantity, source = candidate, "dataset_forecast"

    return result.model_copy(
        update={
            "dataset_forecast_quantity": archived_forecast,
            "quantity": format_decimal_up_to_6(quantity) if quantity is not None else None,
            "deviation_quantity": format_decimal_up_to_6(actual - quantity)
            if actual is not None and quantity is not None
            else None,
            "calculated_on": prediction.calculated_on if source == "model" else None,
            "reason": None if quantity is not None else prediction.reason,
            "source": source,
        }
    )


def cached_prediction(
    path: Path,
    key: str,
    predict: Callable[[], ReceiptForecastDTO],
    *, ops_dsn: str | None = None,
) -> ReceiptForecastDTO:
    if ops_dsn:
        from app.storage.relational import connection

        with connection(ops_dsn) as database:
            previous = database.execute("SELECT response FROM ops.forecast_cache WHERE key=%s",
                                        (key,)).fetchone()
        if previous:
            return ReceiptForecastDTO.model_validate_json(previous[0])
        result = predict()
        if result.quantity is not None or result.reason == "features_unavailable":
            with connection(ops_dsn) as database:
                database.execute(
                    "INSERT INTO ops.forecast_cache VALUES(%s,%s) ON CONFLICT DO NOTHING",
                    (key, result.model_dump_json()),
                )
        return result
    with CACHE_LOCKS[int(key[:2], 16) % len(CACHE_LOCKS)], closing(connect(path)) as database:
        database.execute(
            "CREATE TABLE IF NOT EXISTS forecast (key TEXT PRIMARY KEY, response TEXT NOT NULL)"
        )
        previous = database.execute(
            "SELECT response FROM forecast WHERE key = ?", (key,)
        ).fetchone()
        if previous is not None:
            return ReceiptForecastDTO.model_validate_json(previous[0])
        result = predict()
        if result.quantity is not None or result.reason == "features_unavailable":
            with database:
                database.execute(
                    "INSERT OR IGNORE INTO forecast VALUES (?, ?)", (key, result.model_dump_json())
                )
        return result


def record_expectation(
    state_file: Path,
    branch_id: UUID,
    result: ElectricityExpectationDTO,
    calculated_on: str,
    *, ops_dsn: str | None = None,
) -> str:
    data = result.model_dump_json(
        exclude={
            "actual_quantity", "deviation_kwh", "calculated_on", "deviation_pct",
            "peer_count", "peer_month", "peer_relaxed",
        },
    )
    key = sha256(f"{branch_id}:{data}".encode()).hexdigest()
    if ops_dsn:
        from app.storage.relational import connection

        with connection(ops_dsn) as database:
            database.execute(
                "INSERT INTO ops.expectation_cache VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                (key, branch_id, calculated_on, data),
            )
            return database.execute("SELECT calculated_on FROM ops.expectation_cache WHERE key=%s",
                                    (key,)).fetchone()[0]
    path = state_file.with_suffix(".forecasts.sqlite3")
    with closing(connect(path)) as database, database:
        database.execute(
            "CREATE TABLE IF NOT EXISTS expectation ("
            "key TEXT PRIMARY KEY, branch_id TEXT NOT NULL, "
            "calculated_on TEXT NOT NULL, response TEXT NOT NULL)"
        )
        database.execute(
            "INSERT OR IGNORE INTO expectation VALUES (?, ?, ?, ?)",
            (key, str(branch_id), calculated_on, data),
        )
        row = database.execute(
            "SELECT calculated_on FROM expectation WHERE key = ?", (key,)
        ).fetchone()
        assert row is not None
        return row[0]
