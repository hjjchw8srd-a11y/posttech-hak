import argparse
import csv
import hashlib
import json
import random
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path

from tools.energy_dataset_v2.config import NON_APPLICABLE_TOKENS, V2_SECONDARY_BRANCH_FIELDS

TABLE_KEYS = {
    "locations": ["location_id"], "branches": ["branch_id"], "rooms": ["room_id"],
    "boilers": ["boiler_id"], "weather_daily": ["location_id", "date"],
    "heating_seasons": ["season_id"], "meters": ["meter_id"], "readings": ["reading_id"],
    "contracts": ["contract_id"], "tariffs": ["tariff_id"], "heat_intervals": ["interval_id"],
    "heat_operation_hours": ["branch_id", "month"], "heat_room_temperatures": ["branch_id", "room_id", "month"],
    "warehouse_equipment": ["branch_id"],
}
DERIVED_BRANCH_FIELDS = {"boiler_total_power_kw", "heater_units_count", "dominant_emitter_type"}
MASK_FIELDS = {
    "branches": set(V2_SECONDARY_BRANCH_FIELDS),
    "boilers": {"rated_power_kw", "efficiency_pct", "boiler_type"},
    "rooms": {"emitter_type", "emitter_count"},
    "warehouse_equipment": {"heater_units_count", "dominant_emitter_type"},
    "heat_operation_hours": {"door_open_minutes_per_day"},
}
NUMERIC_FIELDS = {
    "branches": {"build_year", "last_overhaul_year", "cooled_area_m2", "facade_area_m2", "facade_glazing_ratio", "gate_total_area_m2", "exterior_door_total_area_m2", "curtain_installed_power_kw"},
    "boilers": {"rated_power_kw", "efficiency_pct"},
    "rooms": {"emitter_count"},
    "warehouse_equipment": {"heater_units_count"},
    "heat_operation_hours": {"door_open_minutes_per_day"},
}


def read_table(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def write_table(path: Path, rows: list[dict], fields=None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = fields or (list(rows[0]) if rows else [])
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def record_key(table: str, row: dict) -> str:
    return "|".join(str(row[field]) for field in TABLE_KEYS[table])


def digest_frame(rows: list[dict], table: str) -> str:
    ordered = sorted(rows, key=lambda row: record_key(table, row))
    return hashlib.sha256(json.dumps(ordered, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def numeric(value: str) -> bool:
    try:
        return Decimal(value).is_finite()
    except (InvalidOperation, ValueError):
        return False


def generate_raw(dataset: Path, seed: int = 20260406) -> dict:
    rng = random.Random(seed)
    tables = {p.stem: read_table(p) for p in sorted((dataset / "public").glob("*.csv"))}
    warehouses = [
        {field: row[field] for field in ["branch_id", "heater_units_count", "dominant_emitter_type"]}
        for row in tables["branches"] if row["object_type"] == "warehouse"
    ]
    tables["warehouse_equipment"] = warehouses
    tables["branches"] = [{k: v for k, v in row.items() if k not in DERIVED_BRANCH_FIELDS} for row in tables["branches"]]
    branches = {row["branch_id"]: row for row in tables["branches"]}
    schema = {}
    stats = Counter()
    masks = []
    for table, rows in tables.items():
        fields = list(rows[0]) if rows else []
        schema[table] = {"fields": fields, "numeric": [], "dates": [], "keys": TABLE_KEYS[table]}
        for field in fields:
            values = [row[field] for row in rows if row[field] and row[field] not in NON_APPLICABLE_TOKENS]
            if values and all(numeric(value) for value in values):
                schema[table]["numeric"].append(field)
            elif values and all(len(value) == 10 and value[4] == "-" and value[7] == "-" for value in values):
                schema[table]["dates"].append(field)
        masked_rows = [dict(row) for row in rows]
        for field in sorted(MASK_FIELDS.get(table, set())):
            candidates = [
                i for i, row in enumerate(rows)
                if field in row and row[field] and row[field] not in NON_APPLICABLE_TOKENS
                and not (numeric(row[field]) and Decimal(row[field]) == 0)
            ]
            target_count = round(len(candidates) * 0.10)
            weights = []
            for i in candidates:
                branch = branches.get(rows[i].get("branch_id"), {})
                source_weight = 1.8 if branch.get("missingness_profile") not in {"", "clean", None} else 1.0
                weights.append((rng.random() ** (1.0 / source_weight), i))
            selected = [i for _, i in sorted(weights, reverse=True)[:target_count]]
            for i in selected:
                masks.append({"table": table, "key": record_key(table, rows[i]), "field": field, "value": rows[i][field]})
                masked_rows[i][field] = ""
            if candidates:
                stats[f"mask:{table}.{field}:eligible"] = len(candidates)
                stats[f"mask:{table}.{field}:hidden"] = len(selected)
        for case, source in [("C", rows), ("D", masked_rows)]:
            dirty = []
            for row in source:
                altered = dict(row)
                for field, value in row.items():
                    if not value or rng.random() >= 0.08:
                        continue
                    if field in schema[table]["numeric"]:
                        if field.endswith("_kw"):
                            altered[field] = f"{Decimal(value) * 1000:f} W"
                            stats[f"{case}:units"] += 1
                        else:
                            altered[field] = " " + value.replace(".", ",") + " "
                            stats[f"{case}:numbers"] += 1
                    elif field in schema[table]["dates"]:
                        altered[field] = value.replace("-", "/")
                        stats[f"{case}:dates"] += 1
                    elif value in NON_APPLICABLE_TOKENS:
                        altered[field] = {"no_roof": " no roof ", "no_tambour": " no tambuor ", "not_applicable": " NOT_APPLICABLE "}[value]
                        stats[f"{case}:tokens"] += 1
                    elif field not in TABLE_KEYS[table] and field not in {"synthetic_address", "filial_name", "settlement_name", "region_name", "federal_district"}:
                        altered[field] = " " + value + " "
                        stats[f"{case}:spaces"] += 1
                altered["_source_version"] = "1"
                dirty.append(altered)
                if rng.random() < 0.005:
                    dirty.append(dict(altered))
                    stats[f"{case}:duplicates"] += 1
            if table == "branches" and dirty:
                conflict = dict(dirty[0])
                conflict["_source_version"] = "0"
                conflict["synthetic_address"] += " (старая версия)"
                dirty.append(conflict)
                stats[f"{case}:conflicts"] += 1
            rng.shuffle(dirty)
            write_table(dataset / "raw_import" / case / (table + "_raw.csv"), dirty, fields + ["_source_version"])
    for case in ["C", "D"]:
        (dataset / "raw_import" / case / "schema.json").write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
    report = {"seed": seed, "statistics": dict(stats), "masked_cells": len(masks)}
    evaluation = dataset / "evaluation"
    (evaluation / "masked_values.json").write_text(json.dumps(masks, ensure_ascii=False), encoding="utf-8")
    (evaluation / "corruption_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20260406)
    args = parser.parse_args()
    print(json.dumps(generate_raw(args.dataset, args.seed), ensure_ascii=False, indent=2))
