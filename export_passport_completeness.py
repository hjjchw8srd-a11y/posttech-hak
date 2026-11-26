"""Export passport completeness for the demo dashboard from public CSVs."""

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
from io import TextIOWrapper
import json
from pathlib import Path
from zipfile import ZipFile

from tools.energy_dataset.config import (
    DESCRIPTIVE_PASSPORT_FIELDS,
    NOT_APPLICABLE_TOKEN,
    REQUIRED_PASSPORT_FIELDS,
)


PUBLIC_ROOT = "data/synthetic/energy_v1/public"
BRANCH_COLUMNS = ("branch_id", "filial_id", "filial_name", "location_id", "synthetic_address")
LOCATION_COLUMNS = ("location_id", "settlement_name", "region_code", "region_name")


def read_public_rows(archive, name, columns):
    with archive.open(f"{PUBLIC_ROOT}/{name}.csv") as stream:
        with TextIOWrapper(stream, encoding="utf-8", newline="") as source:
            reader = csv.DictReader(source)
            absent = set(columns).difference(reader.fieldnames or ())
            if absent:
                raise ValueError(f"{name}.csv is missing columns: {', '.join(sorted(absent))}")
            return [
                {column: (row[column] or "").strip() for column in columns}
                for row in reader
            ]


def percentage(filled, applicable):
    return round(100 * filled / applicable, 4) if applicable else None


def summarize(rows):
    filled = sum(row["filled_fields"] for row in rows)
    applicable = sum(row["applicable_fields"] for row in rows)
    return {
        "branches": len(rows),
        "filled_fields": filled,
        "applicable_fields": applicable,
        "missing_count": applicable - filled,
        "completion_pct": percentage(filled, applicable),
        "branches_with_gaps": sum(
            row["missing_count"] > 0 or row["missing_required_count"] > 0 for row in rows
        ),
        "branches_missing_required": sum(row["missing_required_count"] > 0 for row in rows),
        "is_synthetic": True,
    }


def summarize_by(rows, id_column, name_column):
    groups = defaultdict(list)
    for row in rows:
        groups[row[id_column]].append(row)
    return [
        {id_column: group_id, name_column: groups[group_id][0][name_column], **summarize(groups[group_id])}
        for group_id in sorted(groups)
    ]


def build_report(archive):
    columns = tuple(dict.fromkeys(BRANCH_COLUMNS + DESCRIPTIVE_PASSPORT_FIELDS))
    passports = read_public_rows(archive, "branches", columns)
    locations = read_public_rows(archive, "locations", LOCATION_COLUMNS)
    by_location = {row["location_id"]: row for row in locations}
    branch_ids = {row["branch_id"] for row in passports}
    if len(by_location) != len(locations) or "" in by_location:
        raise ValueError("Expected unique, nonempty location IDs")
    if not branch_ids or len(branch_ids) != len(passports) or "" in branch_ids:
        raise ValueError("Expected unique, nonempty branch IDs")

    rows = []
    filled_by_field = Counter()
    applicable_by_field = Counter()
    for passport in sorted(passports, key=lambda item: item["branch_id"]):
        location = by_location.get(passport["location_id"])
        if location is None or not location["region_code"] or not passport["filial_id"]:
            raise ValueError(f"{passport['branch_id']} must reference a known location, region and filial")
        missing_required = [
            name for name in REQUIRED_PASSPORT_FIELDS if passport[name] in ("", NOT_APPLICABLE_TOKEN)
        ]
        applicable = [
            name for name in DESCRIPTIVE_PASSPORT_FIELDS
            if passport[name] != NOT_APPLICABLE_TOKEN or name in REQUIRED_PASSPORT_FIELDS
        ]
        missing = [name for name in applicable if not passport[name] or name in missing_required]
        filled = len(applicable) - len(missing)
        applicable_by_field.update(applicable)
        filled_by_field.update(name for name in applicable if name not in missing)
        rows.append({
            **{name: passport[name] for name in BRANCH_COLUMNS},
            **location,
            "filled_fields": filled,
            "applicable_fields": len(applicable),
            "missing_count": len(missing),
            "completion_pct": percentage(filled, len(applicable)),
            "missing_fields": "|".join(missing),
            "missing_required_count": len(missing_required),
            "missing_required_fields": "|".join(missing_required),
            "is_synthetic": True,
        })

    fields = [
        {
            "field": name,
            "required": name in REQUIRED_PASSPORT_FIELDS,
            "filled_branches": filled_by_field[name],
            "applicable_branches": applicable_by_field[name],
            "missing_branches": applicable_by_field[name] - filled_by_field[name],
            "completion_pct": percentage(filled_by_field[name], applicable_by_field[name]),
            "is_synthetic": True,
        }
        for name in DESCRIPTIVE_PASSPORT_FIELDS
    ]
    return {
        "branches": rows,
        "filials": summarize_by(rows, "filial_id", "filial_name"),
        "regions": summarize_by(rows, "region_code", "region_name"),
        "fields": fields,
    }, summarize(rows)


def export(archive_path, output):
    with ZipFile(archive_path) as archive:
        reports, network = build_report(archive)

    output.mkdir(parents=True, exist_ok=True)
    for name, rows in reports.items():
        with (output / f"{name}.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)

    manifest = {
        "is_synthetic": True,
        "archive_sha256": hashlib.sha256(archive_path.read_bytes()).hexdigest(),
        "required_fields": list(REQUIRED_PASSPORT_FIELDS),
        "network": network,
    }
    (output / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8",
    )
    print(f"{network['branches']} passports, {network['completion_pct']:.2f}% complete")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    export(args.archive, args.output)


if __name__ == "__main__":
    main()
