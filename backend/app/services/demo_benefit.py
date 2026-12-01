import csv
from collections import defaultdict
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from functools import lru_cache
from io import TextIOWrapper
from pathlib import Path
from typing import Literal
from zipfile import ZipFile

from app.domain.calculations import adjacent_months
from app.domain.common import AnalyticKind, NotFoundError
from app.schemas.analytics import BenefitDTO
from app.services.benefit import BenefitObservation, calculate_benefit

SYNTHETIC_DIR = Path(__file__).resolve().parents[3] / "data" / "synthetic"
DATASET = "energy_v2_network"
DATASET_21 = "energy_v2_network_gas_personnel"
RESOURCE_LABELS = {
    AnalyticKind.HEAT: ("Тепло", "gcal"),
    AnalyticKind.ELECTRICITY: ("Электричество", "kwh"),
    AnalyticKind.WATER: ("Вода", "m3"),
    AnalyticKind.GAS: ("Газ", "m3"),
}


def _rows(archive: ZipFile, table: str) -> Iterator[dict[str, str]]:
    with TextIOWrapper(
        archive.open(f"data/synthetic/{DATASET}/public/{table}.csv"), encoding="utf-8"
    ) as stream:
        yield from csv.DictReader(stream)


def _demo_tariff(contract, tariffs, start, end):
    if contract is None:
        return None, "missing"
    if contract["payment_scheme"] == "fixed_rent_all_inclusive":
        return None, "fixed"
    if contract["direct_billing"] == "False":
        return None, "not_billed"
    spans = sorted(
        (
            max(start, row["valid_from"]),
            min(end, row["valid_to"]),
            row["variable_tariff_rub_per_unit"],
        )
        for row in tariffs
        if row["valid_from"] < end and start < row["valid_to"]
    )
    cursor = start
    for left, right, price in spans:
        if left != cursor or not price:
            return None, "missing"
        cursor = right
    if cursor != end:
        return None, "missing"
    prices = {price for _, _, price in spans}
    if len(prices) == 1:
        return Decimal(prices.pop()), "single"
    return None, "changed"


@lru_cache(maxsize=12)
def _demo_month(
    month: str,
    resource: AnalyticKind,
    mode: Literal["actual", "forecast"],
    dataset_21: bool = False,
):
    prev, next_month = adjacent_months(month)
    start, end = f"{month}-01", f"{next_month}-01"
    forecast = mode == "forecast"
    actual_dataset = DATASET_21 if dataset_21 else DATASET
    with ZipFile(
        SYNTHETIC_DIR / actual_dataset / "heat-operations-v2-network-public.zip"
    ) as archive:
        branches = {r["branch_id"]: r for r in _rows(archive, "branches")}
        inputs = {
            r["branch_id"]: r for r in _rows(archive, "heat_operation_hours") if r["month"] == start
        }
        contracts = {
            r["branch_id"]: r
            for r in _rows(archive, "contracts")
            if r["resource"] == resource
            and r["contract_start_date"] <= start
            and end <= r["contract_end_date"]
        }
        contract_ids = {r["contract_id"] for r in contracts.values()}
        tariffs = defaultdict(list)
        for row in _rows(archive, "tariffs"):
            if row["contract_id"] in contract_ids:
                tariffs[row["contract_id"]].append(row)

        if forecast:
            model_dataset = DATASET_21 if dataset_21 and resource == AnalyticKind.GAS else DATASET
            path = (
                SYNTHETIC_DIR / f"{model_dataset}_training" / "forecast_ml" / f"{resource}_test.csv"
            )
            with path.open(encoding="utf-8", newline="") as stream:
                quantities = {
                    r["branch_id"]: Decimal(r["forecast"])
                    for r in csv.DictReader(stream)
                    if r["month"] == start
                }
        else:
            intervals = {
                r["branch_id"]: r
                for r in _rows(archive, "resource_intervals")
                if r["resource"] == resource and r["start_date"] == start and r["end_date"] == end
            }
            quantities = {bid: Decimal(row["quantity"]) for bid, row in intervals.items()}
        boundaries = {}
        if resource == AnalyticKind.HEAT:
            boundary_month = f"{prev}-01" if forecast else start
            boundaries = {
                row["branch_id"]: row["accounting_boundary"] + "/" + row["meter_scope"]
                for row in _rows(archive, "heat_intervals")
                if row["start_date"] == boundary_month
            }

        cold = {}
        if resource in (AnalyticKind.HEAT, AnalyticKind.GAS):
            comfort_month = f"{prev}-01" if forecast else start
            for row in _rows(archive, "heat_room_temperatures"):
                if (
                    row["month"] != comfort_month
                    or row["include_in_comfort_average"] != "True"
                    or row["observation_type"] != "working"
                ):
                    continue
                bid = row["branch_id"]
                minimum = Decimal(branches[bid]["target_temperature_c"]) - 2
                reading = Decimal(row["temperature_c"])
                if reading < minimum and (bid not in cold or reading < cold[bid][0]):
                    cold[bid] = reading, row

    observations = {}
    for bid, branch in branches.items():
        contract = contracts.get(bid)
        tariff, status = _demo_tariff(
            contract, tariffs.get(contract["contract_id"], ()) if contract else (), start, end
        )
        cohort = tuple(branch[k] for k in ("location_id", "object_type", "weekly_schedule"))
        if resource in (AnalyticKind.HEAT, AnalyticKind.GAS):
            cohort += tuple(
                branch[k] for k in ("heating_type", "placement_type", "building_archetype")
            )
        visits = inputs.get(bid, {}).get("planned_visitors" if forecast else "visitors")
        observations[bid] = BenefitObservation(
            bid,
            bid,
            cohort,
            Decimal(branch["total_area_m2"]),
            quantities.get(bid),
            heated_area=Decimal(branch["heated_area_m2"]),
            visitors=Decimal(visits) if visits else None,
            tariff=tariff,
            tariff_status=status,
            eligible_leader=bid not in cold,
            billing_boundary=boundaries.get(bid, ""),
        )
    return observations, cold, inputs


def demo_benefit(
    branch: str,
    resource: AnalyticKind,
    month: str,
    mode: Literal["actual", "forecast"],
    fraction_pct: int,
    *,
    dataset_21: bool = False,
    allowed_codes: set[str] | None = None,
) -> BenefitDTO:
    observations, cold, inputs = _demo_month(month, resource, mode, dataset_21)
    if allowed_codes is not None:
        observations = {key: value for key, value in observations.items() if key in allowed_codes}
    target = observations.get(branch)
    if target is None:
        raise NotFoundError("DEMO_BRANCH_NOT_FOUND", "Демонстрационное отделение не найдено.")
    name, unit = RESOURCE_LABELS[resource]
    evidence = None
    if branch in cold:
        reading, row = cold[branch]
        day = date.fromisoformat(row["measured_at"][:10])
        evidence = f"{day:%d.%m.%Y} в рабочее время зафиксировано {reading:g} °C."
    elif (
        mode == "actual" and resource in (AnalyticKind.HEAT, AnalyticKind.GAS) and branch in inputs
    ):
        operation = inputs[branch]
        actual = Decimal(operation["door_open_minutes_day"])
        planned = Decimal(operation["planned_door_open_minutes_day"])
        if planned > 0 and actual > planned * Decimal("1.3"):
            evidence = (
                f"Входная дверь была открыта в среднем {actual:.1f} мин/день "
                f"при плане {planned:.1f}. Стоит проверить доводчик и режим входной группы."
            )
    return calculate_benefit(
        target,
        observations.values(),
        resource=resource,
        resource_name=name,
        unit=unit,
        month=month,
        mode=mode,
        fraction_pct=fraction_pct,
        is_demo=True,
        evidence=evidence,
        source_reason="forecast_unavailable" if mode == "forecast" else None,
    )
