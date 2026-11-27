"""Build a monthly synthetic utilities ledger for the 2025 demonstration network."""

import argparse
import csv
import hashlib
import json
import random
from calendar import Calendar, monthrange
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

from export_passport_completeness import read_public_rows
from heat_leaderboard import month_bounds
from tools.energy_dataset.physics import quantize_decimal


SCHEDULES = {
    "daily_8_20": (range(7), 12),
    "mon_sat_8_20": (range(6), 12),
    "mon_fri_9_18": (range(5), 9),
    "rural_5d_short": (range(5), 6),
    "rural_3d_week": ((0, 2, 4), 5),
}
VISITS_PER_HOUR = {
    "urban_main": 25, "district_hub": 18, "urban_standard": 14, "urban_compact": 10,
    "rural_standard": 5, "rural_small": 3,
}
UNITS = {"electricity": "kWh", "water": "m3", "heat": "Gcal"}
SEED = 42


def work_time(year, month, schedule):
    weekdays, hours = SCHEDULES[schedule]
    days = sum(
        1 for day, weekday in Calendar().itermonthdays2(year, month) if day and weekday in weekdays
    )
    return days, days * hours


def consumption(opening, closing):
    if not (opening.is_finite() and closing.is_finite() and 0 <= opening <= closing):
        raise ValueError(f"Invalid cumulative readings: {opening}, {closing}")
    return closing - opening


def rates(region_code):
    rng = random.Random(f"utilities-v1/{SEED}/tariff/{region_code}")
    return {
        "electricity": quantize_decimal(rng.uniform(6, 10), 2),
        "water": quantize_decimal(rng.uniform(30, 60), 2),
    }


def synthetic_meters(branch, month_number, weather, tariffs):
    bid = branch["branch_id"]
    area = float(branch["total_area_m2"])
    heated_area = float(branch["heated_area_m2"])
    if not 0 < heated_area <= area:
        raise ValueError(f"{bid}: invalid passport areas")
    rng = random.Random(f"utilities-v1/{SEED}/branch/{bid}")
    demand = VISITS_PER_HOUR[branch["object_type"]] * rng.uniform(0.8, 1.2)
    staff = max(1, round(area / 40))
    base_kw = area * rng.uniform(0.001, 0.003)
    open_kw = area * rng.uniform(0.006, 0.012) + staff * 0.12
    heating_factor = 0.0
    if branch["heating_type"] == "electric_only":
        heating_rng = random.Random(f"utilities-v1/{SEED}/electric-heat/{bid}")
        heating_factor = heating_rng.uniform(0.045, 0.085)
    current = {
        "electricity": Decimal(rng.randint(500, 50000)),
        "water": Decimal(rng.randint(50, 3000)),
    }
    # Replay from the same opening readings so adjacent exports meet at the boundary.
    for m in range(1, month_number + 1):
        days, hours = work_time(2025, m, branch["weekly_schedule"])
        visitors = round(demand * hours * rng.uniform(0.90, 1.10))
        hdd = weather[(branch["location_id"], m)]
        kwh = base_kw * 24 * monthrange(2025, m)[1] + open_kw * hours + heated_area * heating_factor * hdd
        litres = 23 * staff * days + 0.4 * visitors + 0.35 * area * days
        opening = current.copy()
        current["electricity"] += quantize_decimal(kwh * rng.uniform(0.97, 1.03), 3)
        current["water"] += quantize_decimal(litres / 1000 * rng.uniform(0.97, 1.03), 3)

    rows = {}
    for resource, closing in current.items():
        amount = consumption(opening[resource], closing)
        rate = tariffs[resource]
        rows[resource] = {
            "meter_id": f"{resource}-{bid}", "opening": opening[resource], "closing": closing,
            "usage": amount, "rate_rub": rate, "cost_rub": quantize_decimal(amount * rate, 2),
            "cost_status": "exact", "payment_scheme": "metered", "status": "measured",
        }
    return visitors, rows


def heat_meter(branch, meter, interval):
    result = {
        "meter_id": meter["meter_id"] if meter else None, "opening": None, "closing": None,
        "usage": None, "rate_rub": None, "cost_rub": None, "cost_status": None, "payment_scheme": None,
    }
    if branch["heating_type"] == "electric_only":
        status = "heating_in_electricity"
    elif not meter:
        status = "no_heat_meter"
    elif meter["accounting_boundary"] != "branch_individual":
        status = "shared_meter"
    elif meter["meter_scope"] != "heating_only":
        status = "heat_and_hot_water"
    elif not interval:
        status = "missing_month_boundary"
    else:
        opening = Decimal(interval["start_reading_gcal"])
        closing = Decimal(interval["end_reading_gcal"])
        amount = consumption(opening, closing)
        if amount != Decimal(interval["branch_attributed_gcal"]) or interval["meter_id"] != meter["meter_id"]:
            raise ValueError(f"Inconsistent heat interval for {branch['branch_id']}")
        result.update(
            opening=opening, closing=closing, usage=amount, cost_rub=interval["cost_rub"] or None,
            cost_status=interval["cost_status"], payment_scheme=interval["payment_scheme"],
        )
        status = "measured"
    return dict(result, status=status)


def unique_rows(rows, key):
    index = {row[key]: row for row in rows}
    if len(index) != len(rows) or "" in index:
        raise ValueError(f"Expected a unique, nonempty {key}")
    return index


def build_usage(archive, month):
    start, end = month_bounds(month)
    if start[:4] != "2025":
        raise ValueError("Select a month in the 2025 demonstration year")
    number = int(start[5:7])
    branches = unique_rows(read_public_rows(archive, "branches", (
        "branch_id", "location_id", "object_type", "weekly_schedule",
        "total_area_m2", "heated_area_m2", "heating_type",
    )), "branch_id")
    locations = unique_rows(read_public_rows(archive, "locations", ("location_id", "region_code")), "location_id")
    meters = unique_rows(read_public_rows(archive, "meters", (
        "branch_id", "meter_id", "accounting_boundary", "meter_scope",
    )), "branch_id")
    intervals = read_public_rows(archive, "heat_intervals", (
        "branch_id", "meter_id", "start_date", "end_date", "start_reading_gcal", "end_reading_gcal",
        "branch_attributed_gcal", "cost_rub", "cost_status", "payment_scheme",
    ))
    monthly_heat = unique_rows([
        r for r in intervals if r["start_date"] == start and r["end_date"] == end
    ], "branch_id")
    weather = {}
    for r in read_public_rows(archive, "weather_daily", ("location_id", "date", "t_mean_c", "hdd_18")):
        if "2025-01-01" <= r["date"] < end:
            key = (r["location_id"], int(r["date"][5:7]))
            weather[key] = weather.get(key, 0.0) + (float(r["hdd_18"]) if float(r["t_mean_c"]) <= 8 else 0)
    tariffs = {r["region_code"]: rates(r["region_code"]) for r in locations.values()}
    rows = []
    for bid, branch in sorted(branches.items()):
        lid = branch["location_id"]
        region = locations[lid]["region_code"]
        visitors, readings = synthetic_meters(branch, number, weather, tariffs[region])
        readings["heat"] = heat_meter(branch, meters.get(bid), monthly_heat.get(bid))
        for resource, reading in readings.items():
            area_field = "heated_area_m2" if resource == "heat" else "total_area_m2"
            area = Decimal(branch[area_field])
            amount = reading["usage"]
            rows.append({
                "branch_id": bid, "location_id": lid, "region_code": region, "month": month,
                "start_date": start, "end_date": end, "resource": resource, "unit": UNITS[resource],
                **reading, "area_basis": area_field, "area_m2": area, "visitors": visitors,
                "usage_per_m2": quantize_decimal(amount / area, 6) if amount is not None else None,
                "usage_per_visitor": quantize_decimal(amount / visitors, 6) if amount is not None and visitors else None,
                "is_synthetic": True,
            })
    return rows


def export(archive_path, month, output):
    with ZipFile(archive_path) as archive:
        rows = build_usage(archive, month)
    folder = output / month
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "usage.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    manifest = {
        "month": month, "is_synthetic": True, "seed": SEED, "generator": "utilities-v1",
        "archive_sha256": hashlib.sha256(archive_path.read_bytes()).hexdigest(),
        "measured_branches": {
            resource: sum(r["resource"] == resource and r["usage"] is not None for r in rows)
            for resource in UNITS
        },
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"{folder}: {len(rows)} rows, measured branches {manifest['measured_branches']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--month", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    export(args.archive, args.month, args.output)
