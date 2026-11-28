import argparse
import copy
import hashlib
import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import numpy as np
from sklearn.neighbors import NearestNeighbors
from sklearn.preprocessing import OneHotEncoder, RobustScaler

from tools.energy_dataset_v2.config import NON_APPLICABLE_TOKENS, V2_PUBLIC_TABLE_SCHEMAS
from tools.energy_dataset_v2.raw_import import MASK_FIELDS, NUMERIC_FIELDS, read_table, record_key, write_table


def is_holdout(branch_id: str) -> bool:
    return int(hashlib.sha256(branch_id.encode()).hexdigest()[:8], 16) % 10 == 0


def normalize(value: str, field: str, schema: dict) -> str:
    text = value.strip()
    if not text:
        return ""
    alias = {"no roof": "no_roof", "no tambuor": "no_tambour", "no tambour": "no_tambour", "not_applicable": "not_applicable"}
    if text.lower() in alias:
        return alias[text.lower()]
    if field in schema["dates"]:
        return text.replace("/", "-")
    if field in schema["numeric"]:
        cleaned = text.replace(" ", "").replace(",", ".")
        if cleaned.endswith("W"):
            return format(Decimal(cleaned[:-1]) / 1000, "f")
        return format(Decimal(cleaned), "f")
    return text


def load_raw(raw_dir: Path) -> tuple[dict, list]:
    if raw_dir.name not in {"C", "D"}:
        raise ValueError("Expected an isolated raw_import/C or raw_import/D directory")
    schema = json.loads((raw_dir / "schema.json").read_text(encoding="utf-8"))
    tables = {}
    conflicts = []
    for table, definition in schema.items():
        unique = {}
        for source in read_table(raw_dir / (table + "_raw.csv")):
            row = {field: normalize(source[field], field, definition) for field in definition["fields"]}
            key = record_key(table, row)
            version = int(source.get("_source_version", "1"))
            previous = unique.get(key)
            if previous and previous[1] != row:
                if previous[0] == version:
                    raise ValueError(f"Unresolved equal-version conflict: {table}/{key}")
                conflicts.append({"table": table, "key": key, "discarded_version": min(previous[0], version)})
            if previous is None or version > previous[0]:
                unique[key] = (version, row)
        tables[table] = [entry[1] for _, entry in sorted(unique.items())]
    return tables, conflicts


def context(row: dict, branches: dict) -> tuple[list, list]:
    branch = branches.get(row.get("branch_id"), row)
    numbers = [
        float(branch.get(field) or 0)
        for field in ["heated_area_m2", "heated_volume_m3", "avg_ceiling_height_m", "boiler_count", "gate_count"]
    ]
    numbers += [float(row.get(field) or 0) for field in ["area_m2", "height_m"]]
    categories = [branch.get(field, "unknown") for field in ["object_type", "placement_type", "heating_type"]]
    categories += [row.get("room_purpose", "unknown")]
    return numbers, categories


def compatible_group(table: str, field: str, row: dict, branches: dict) -> tuple:
    branch = branches.get(row.get("branch_id"), row)
    flags = {
        "roof_material": "roof_in_thermal_envelope", "roof_insulated": "roof_in_thermal_envelope",
        "vestibule_heated": "has_vestibule", "vestibule_state": "has_vestibule",
        "curtain_installed_power_kw": "has_heat_curtain", "curtain_operational": "has_heat_curtain",
        "last_overhaul_year": "has_major_overhaul", "gate_total_area_m2": "gate_count",
        "window_airtightness": "window_type",
    }
    return (branch.get("heating_type", ""), branch.get(flags.get(field, ""), ""), row.get("room_purpose", "") if table == "rooms" else "")


def canonical_imputation(field: str, value: float, branch: dict) -> str:
    if field in {"build_year", "last_overhaul_year", "emitter_count", "heater_units_count"}:
        number = round(value)
        if field == "build_year" and branch.get("last_overhaul_year") and branch["last_overhaul_year"] not in NON_APPLICABLE_TOKENS:
            number = min(number, int(float(branch["last_overhaul_year"])))
        if field == "last_overhaul_year":
            number = max(int(float(branch.get("build_year") or 1950)), min(2022, number))
        return str(number)
    if field == "facade_glazing_ratio":
        return f"{min(0.9, max(0, value)):.3f}"
    if field == "cooled_area_m2":
        return f"{min(float(branch['total_area_m2']), max(0, value)):.1f}"
    if field in {"door_open_minutes_per_day", "facade_area_m2", "efficiency_pct"}:
        return f"{value:.1f}"
    return f"{value:.2f}"


class PrimaryImputer:
    def __init__(self, strategy: str):
        if strategy not in {"knn", "group", "native"}:
            raise ValueError(strategy)
        self.strategy = strategy
        self.banks = {}
        self.metadata = []

    def fit(self, tables: dict) -> "PrimaryImputer":
        branches = {r["branch_id"]: r for r in tables["branches"]}
        self.train_ids = {bid for bid, row in branches.items() if row["active_from"] <= "2023-01-01" and not is_holdout(bid)}
        for table, fields in MASK_FIELDS.items():
            rows = tables.get(table, [])
            train = [r for r in rows if r.get("branch_id") in self.train_ids and ("month" not in r or r["month"] < "2024-01")]
            for field in sorted(fields):
                grouped = defaultdict(list)
                for row in train:
                    if row.get(field) and row[field] not in NON_APPLICABLE_TOKENS:
                        grouped[compatible_group(table, field, row, branches)].append(row)
                for group, donors in grouped.items():
                    numbers, categories = zip(*(context(r, branches) for r in donors))
                    scaler = RobustScaler().fit(np.log1p(np.asarray(numbers)))
                    encoder = OneHotEncoder(handle_unknown="ignore", sparse_output=False).fit(np.asarray(categories))
                    vectors = np.column_stack([scaler.transform(np.log1p(numbers)), encoder.transform(categories)])
                    search = NearestNeighbors(n_neighbors=min(5, len(donors)), algorithm="brute", n_jobs=1).fit(vectors)
                    self.banks[(table, field, group)] = (donors, scaler, encoder, search)
        return self

    def transform(self, tables: dict) -> dict:
        output = copy.deepcopy(tables)
        branches = {r["branch_id"]: r for r in output["branches"]}
        self.metadata = []
        if self.strategy == "native":
            return output
        for table, fields in MASK_FIELDS.items():
            for field in sorted(fields):
                targets = defaultdict(list)
                for row in output.get(table, []):
                    if field in row and row[field] == "":
                        targets[compatible_group(table, field, row, branches)].append(row)
                for group, missing in targets.items():
                    bank = self.banks.get((table, field, group))
                    if bank is None:
                        continue
                    donors, scaler, encoder, search = bank
                    numbers, categories = zip(*(context(r, branches) for r in missing))
                    vectors = np.column_stack([scaler.transform(np.log1p(numbers)), encoder.transform(categories)])
                    distances, neighbors = search.kneighbors(vectors)
                    for index, row in enumerate(missing):
                        selected = donors if self.strategy == "group" or len(donors) < 5 else [donors[j] for j in neighbors[index]]
                        weights = np.ones(len(selected)) if len(selected) != len(neighbors[index]) or self.strategy == "group" else 1 / (distances[index] + 1e-6)
                        branch = branches.get(row.get("branch_id"), row)
                        if field in NUMERIC_FIELDS.get(table, set()):
                            values = np.array([float(r[field]) for r in selected])
                            value = float(np.median(values)) if self.strategy == "group" or len(donors) < 5 else float(np.average(values, weights=weights))
                            row[field] = canonical_imputation(field, value, branch)
                        else:
                            votes = Counter()
                            for donor, weight in zip(selected, weights):
                                votes[donor[field]] += float(weight)
                            row[field] = min(votes, key=lambda category: (-votes[category], category))
                        self.metadata.append({"table": table, "key": record_key(table, row), "field": field, "value": row[field], "imputation_method": self.strategy if len(donors) >= 5 else "group_fallback", "donor_count": len(selected), "transform_version": "v2-1"})
        return output


def aggregate(tables: dict) -> dict:
    output = copy.deepcopy(tables)
    rooms = defaultdict(list)
    boilers = defaultdict(list)
    warehouses = {r["branch_id"]: r for r in output.pop("warehouse_equipment", [])}
    for row in output["rooms"]:
        rooms[row["branch_id"]].append(row)
    for row in output["boilers"]:
        boilers[row["branch_id"]].append(row)
    for branch in output["branches"]:
        bid = branch["branch_id"]
        powers = [r["rated_power_kw"] for r in boilers[bid]]
        branch["boiler_total_power_kw"] = f"{sum(Decimal(v) for v in powers):.2f}" if all(powers) else ""
        if branch["object_type"] == "warehouse":
            branch.update({field: warehouses[bid][field] for field in ["heater_units_count", "dominant_emitter_type"]})
            continue
        children = rooms[bid]
        counts = [r["emitter_count"] for r in children]
        branch["heater_units_count"] = str(sum(int(v) for v in counts)) if all(counts) else ""
        if not all(r["emitter_type"] and r["emitter_count"] for r in children):
            branch["dominant_emitter_type"] = ""
        else:
            areas = defaultdict(Decimal)
            for row in children:
                if int(row["emitter_count"]) > 0 and row["emitter_type"] != "none":
                    areas[row["emitter_type"]] += Decimal(row["area_m2"])
            if not areas:
                branch["dominant_emitter_type"] = "radiators"
            else:
                top = max(areas, key=lambda key: (areas[key], key))
                branch["dominant_emitter_type"] = top if areas[top] >= sum(areas.values()) * Decimal("0.65") else "mixed"
    return output


def clean(raw_dir: Path, output_dir: Path, strategy: str = "knn") -> dict:
    tables, conflicts = load_raw(raw_dir)
    imputer = PrimaryImputer(strategy).fit(tables)
    result = aggregate(imputer.transform(tables))
    for table, rows in result.items():
        write_table(output_dir / (table + ".csv"), rows, V2_PUBLIC_TABLE_SCHEMAS[table + ".csv"])
    report = {"strategy": strategy, "train_branch_ids": sorted(imputer.train_ids), "imputed_cells": len(imputer.metadata), "conflicts": conflicts}
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "cleaning_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "imputation.json").write_text(json.dumps(imputer.metadata, ensure_ascii=False), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--strategy", choices=["knn", "group", "native"], default="knn")
    args = parser.parse_args()
    print(json.dumps(clean(args.raw, args.output, args.strategy), ensure_ascii=False))
