import json
import re
import subprocess
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.config import Settings
from app.domain.calculations import (
    adjacent_months,
    build_consumption_report,
    format_decimal_up_to_6,
    format_money_str,
    month_period_bounds_utc,
)
from app.domain.clock import resolve_timezone
from app.domain.common import BranchRecord, ReadSnapshot, ResourceTypeRecord
from app.schemas.receipts import ReceiptForecastDTO
from app.services.auth import AuthenticatedContext
from app.storage.dataset_base import DatasetBase

PROJECT_ROOT = Path(__file__).resolve().parents[3]
MIN_MONTHS = 12
MAX_MONTHS = 36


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
) -> tuple[dict[str, str], list[str]]:
    view = base.branch_view(branch.id) if base else None
    archive = view["months"] if view else {}
    resource_key = resource.analytic_kind.value
    facts = {
        period: entry[resource_key]["actual"]
        for period, entry in archive.items()
        if period <= month and entry.get(resource_key, {}).get("actual") is not None
    }
    facts.update(
        (r.month, str(r.quantity))
        for r in auth.snapshot.monthly_receipts
        if r.branch_id == branch.id
        and r.resource_type_id == resource.id
        and r.month <= month
        and r.archived_at is None
        and r.quantity is not None
    )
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
    times = [
        reading.measured_at
        for reading in auth.snapshot.meter_readings
        if reading.meter_id in meter_ids and reading.archived_at is None
    ]
    for period in required:
        if period in facts or not times:
            continue
        start, end = month_period_bounds_utc(period, branch.timezone)
        if not any(start <= time <= end for time in times):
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

    facts, missing = known_history(base, auth, branch, resource, month)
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

    as_of = now.astimezone(resolve_timezone(branch.timezone)).date().isoformat()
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
            "cost_rub": forecast_charge(auth.snapshot, branch, resource, target, quantity),
        }
    )
