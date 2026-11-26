import argparse
import csv
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
from pathlib import Path
import sys

from tools.energy_dataset.config import (
    DEFAULT_CONFIG,
    DESCRIPTIVE_PASSPORT_FIELDS,
    FORBIDDEN_PUBLIC_COLUMNS,
    NOT_APPLICABLE_TOKEN,
    PUBLIC_TABLE_SCHEMAS,
    REQUIRED_PASSPORT_FIELDS,
    SYNTHETIC_FALSE_TOKEN,
    SYNTHETIC_TRUE_TOKEN,
    VALID_ACCOUNTING_BOUNDARIES,
    VALID_ADJACENT_SPACES,
    VALID_COST_STATUSES,
    VALID_HEATING_TYPES,
    VALID_INSULATION_LEVELS,
    VALID_METER_SCOPES,
    VALID_OBJECT_TYPES,
    VALID_PAYMENT_SCHEMES,
    VALID_PLACEMENT_TYPES,
    VALID_READING_STATUSES,
    VALID_WALL_MATERIALS,
    VALID_WEATHER_AUTOMATION,
    VALID_WEEKLY_SCHEDULES,
    VALID_WINDOW_TYPES,
)


@dataclass
class ValidationReport:
    input_dir: str
    rule_violations: dict[str, int]
    violation_samples: dict[str, list[str]]
    table_row_counts: dict[str, int]
    metrics: dict[str, object]

    @property
    def total_violations(self) -> int:
        return sum(self.rule_violations.values())

    @property
    def passed(self) -> bool:
        return self.total_violations == 0

    def to_dict(self) -> dict[str, object]:
        return {
            "input_dir": self.input_dir,
            "passed": self.passed,
            "total_violations": self.total_violations,
            "rule_violations": self.rule_violations,
            "violation_samples": self.violation_samples,
            "table_row_counts": self.table_row_counts,
            "metrics": self.metrics,
        }


def _parse_decimal(text: str) -> Decimal | None:
    if text == "" or text == NOT_APPLICABLE_TOKEN:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _parse_date(text: str) -> date | None:
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _quantize(val: Decimal, decimals: int) -> Decimal:
    step = Decimal("1") if decimals == 0 else Decimal(f"1e-{decimals}")
    res = val.quantize(step, rounding=ROUND_HALF_UP)
    if res == 0:
        return Decimal("0").quantize(step)
    return res


def _read_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    return fieldnames, rows


def validate_dataset(
    input_dir: Path,
    allow_custom_scale: bool = False,
    *,
    require_core_passports: bool = False,
) -> ValidationReport:
    rule_names = (
        "required_files_and_schemas",
        "no_hidden_fields_in_public",
        "synthetic_and_coordinate_markers",
        "primary_keys_unique",
        "foreign_keys_exist",
        "scale_and_period_coverage",
        "passport_physical_invariants",
        "heating_meter_contract_consistency",
        "readings_monotonic_and_endpoints",
        "weather_hdd_consistency",
        "tariffs_non_overlapping_and_covering",
        "heat_intervals_reconstruction_and_rules",
        "evaluation_consistency",
    )
    violations: dict[str, int] = {name: 0 for name in rule_names}
    samples: dict[str, list[str]] = {name: [] for name in rule_names}
    row_counts: dict[str, int] = {}

    def record(rule: str, detail: str) -> None:
        violations[rule] += 1
        if len(samples[rule]) < 10:
            samples[rule].append(detail)

    public_dir = input_dir / "public"
    tables: dict[str, list[dict[str, str]]] = {}

    for filename, expected_cols in PUBLIC_TABLE_SCHEMAS.items():
        path = public_dir / filename
        if not path.is_file():
            record("required_files_and_schemas", f"Missing file: {path}")
            tables[filename] = []
            row_counts[filename] = 0
            continue
        headers, rows = _read_csv_rows(path)
        tables[filename] = rows
        row_counts[filename] = len(rows)
        if tuple(headers) != expected_cols:
            record(
                "required_files_and_schemas",
                f"Schema mismatch in {filename}: got {headers}",
            )
        if not rows:
            record("required_files_and_schemas", f"Empty table: {filename}")
        for col in headers:
            if col in FORBIDDEN_PUBLIC_COLUMNS:
                record("no_hidden_fields_in_public", f"{filename} has forbidden column {col}")

    locations = tables["locations.csv"]
    branches = tables["branches.csv"]
    weather_daily = tables["weather_daily.csv"]
    meters = tables["meters.csv"]
    readings = tables["readings.csv"]
    contracts = tables["contracts.csv"]
    tariffs = tables["tariffs.csv"]
    heat_intervals = tables["heat_intervals.csv"]

    for loc in locations:
        if loc.get("coord_precision") != DEFAULT_CONFIG.coord_precision_label:
            record(
                "synthetic_and_coordinate_markers",
                f"locations {loc.get('location_id')} coord_precision={loc.get('coord_precision')}",
            )
        if loc.get("is_synthetic") != SYNTHETIC_TRUE_TOKEN:
            record(
                "synthetic_and_coordinate_markers",
                f"locations {loc.get('location_id')} is_synthetic={loc.get('is_synthetic')}",
            )

    for table_name in (
        "branches.csv",
        "weather_daily.csv",
        "meters.csv",
        "readings.csv",
        "contracts.csv",
        "tariffs.csv",
        "heat_intervals.csv",
    ):
        for row_idx, row in enumerate(tables[table_name], start=1):
            if row.get("is_synthetic") != SYNTHETIC_TRUE_TOKEN:
                record(
                    "synthetic_and_coordinate_markers",
                    f"{table_name} row {row_idx} is_synthetic={row.get('is_synthetic')}",
                )

    loc_by_id: dict[str, dict[str, str]] = {}
    for row in locations:
        lid = row.get("location_id", "")
        if not lid or lid in loc_by_id:
            record("primary_keys_unique", f"locations duplicate/empty location_id={lid}")
        else:
            loc_by_id[lid] = row

    branch_by_id: dict[str, dict[str, str]] = {}
    for row in branches:
        bid = row.get("branch_id", "")
        if not bid or bid in branch_by_id:
            record("primary_keys_unique", f"branches duplicate/empty branch_id={bid}")
        else:
            branch_by_id[bid] = row

    weather_by_key: dict[tuple[str, date], dict[str, str]] = {}
    for row in weather_daily:
        lid = row.get("location_id", "")
        d_val = _parse_date(row.get("date", ""))
        if not lid or d_val is None or (lid, d_val) in weather_by_key:
            record("primary_keys_unique", f"weather_daily bad/duplicate key=({lid}, {row.get('date')})")
        else:
            weather_by_key[(lid, d_val)] = row

    meter_by_id: dict[str, dict[str, str]] = {}
    meter_by_branch: dict[str, dict[str, str]] = {}
    for row in meters:
        mid = row.get("meter_id", "")
        bid = row.get("branch_id", "")
        if not mid or mid in meter_by_id:
            record("primary_keys_unique", f"meters duplicate/empty meter_id={mid}")
        else:
            meter_by_id[mid] = row
        if bid:
            if bid in meter_by_branch:
                record("primary_keys_unique", f"multiple meters for branch_id={bid}")
            else:
                meter_by_branch[bid] = row

    reading_ids: set[str] = set()
    reading_keys: set[tuple[str, str]] = set()
    readings_by_meter: dict[str, list[dict[str, str]]] = {}
    for row in readings:
        rid = row.get("reading_id", "")
        mid = row.get("meter_id", "")
        rdate = row.get("reading_date", "")
        if not rid or rid in reading_ids:
            record("primary_keys_unique", f"readings duplicate/empty reading_id={rid}")
        reading_ids.add(rid)
        if not mid or not rdate or (mid, rdate) in reading_keys:
            record("primary_keys_unique", f"readings duplicate/empty key=({mid}, {rdate})")
        reading_keys.add((mid, rdate))
        readings_by_meter.setdefault(mid, []).append(row)

    contract_by_id: dict[str, dict[str, str]] = {}
    contract_by_branch: dict[str, dict[str, str]] = {}
    for row in contracts:
        cid = row.get("contract_id", "")
        bid = row.get("branch_id", "")
        if not cid or cid in contract_by_id:
            record("primary_keys_unique", f"contracts duplicate/empty contract_id={cid}")
        else:
            contract_by_id[cid] = row
        if not bid or bid in contract_by_branch:
            record("primary_keys_unique", f"contracts duplicate/empty branch_id={bid}")
        else:
            contract_by_branch[bid] = row

    tariff_ids: set[str] = set()
    tariffs_by_contract: dict[str, list[dict[str, str]]] = {}
    for row in tariffs:
        tid = row.get("tariff_id", "")
        cid = row.get("contract_id", "")
        if not tid or tid in tariff_ids:
            record("primary_keys_unique", f"tariffs duplicate/empty tariff_id={tid}")
        tariff_ids.add(tid)
        tariffs_by_contract.setdefault(cid, []).append(row)

    interval_ids: set[str] = set()
    intervals_by_meter: dict[str, list[dict[str, str]]] = {}
    for row in heat_intervals:
        iid = row.get("interval_id", "")
        mid = row.get("meter_id", "")
        if not iid or iid in interval_ids:
            record("primary_keys_unique", f"heat_intervals duplicate/empty interval_id={iid}")
        interval_ids.add(iid)
        intervals_by_meter.setdefault(mid, []).append(row)

    for row in branches:
        lid = row.get("location_id", "")
        if lid not in loc_by_id:
            record("foreign_keys_exist", f"branches {row.get('branch_id')} unknown location_id={lid}")

    for row in weather_daily:
        lid = row.get("location_id", "")
        if lid not in loc_by_id:
            record("foreign_keys_exist", f"weather_daily unknown location_id={lid}")

    for row in meters:
        bid = row.get("branch_id", "")
        if bid not in branch_by_id:
            record("foreign_keys_exist", f"meters {row.get('meter_id')} unknown branch_id={bid}")

    for row in readings:
        mid = row.get("meter_id", "")
        if mid not in meter_by_id:
            record("foreign_keys_exist", f"readings {row.get('reading_id')} unknown meter_id={mid}")

    for row in contracts:
        bid = row.get("branch_id", "")
        if bid not in branch_by_id:
            record("foreign_keys_exist", f"contracts {row.get('contract_id')} unknown branch_id={bid}")

    for row in tariffs:
        cid = row.get("contract_id", "")
        if cid not in contract_by_id:
            record("foreign_keys_exist", f"tariffs {row.get('tariff_id')} unknown contract_id={cid}")

    for row in heat_intervals:
        iid = row.get("interval_id", "")
        mid = row.get("meter_id", "")
        bid = row.get("branch_id", "")
        lid = row.get("location_id", "")
        cid = row.get("contract_id", "")
        if mid not in meter_by_id:
            record("foreign_keys_exist", f"heat_intervals {iid} unknown meter_id={mid}")
        if bid not in branch_by_id:
            record("foreign_keys_exist", f"heat_intervals {iid} unknown branch_id={bid}")
        if lid not in loc_by_id:
            record("foreign_keys_exist", f"heat_intervals {iid} unknown location_id={lid}")
        if cid not in contract_by_id:
            record("foreign_keys_exist", f"heat_intervals {iid} unknown contract_id={cid}")
        if mid in meter_by_id and meter_by_id[mid].get("branch_id") != bid:
            record("foreign_keys_exist", f"heat_intervals {iid} meter/branch mismatch")
        if bid in branch_by_id and branch_by_id[bid].get("location_id") != lid:
            record("foreign_keys_exist", f"heat_intervals {iid} branch/location mismatch")
        if bid in contract_by_branch and contract_by_branch[bid].get("contract_id") != cid:
            record("foreign_keys_exist", f"heat_intervals {iid} branch/contract mismatch")

    if not allow_custom_scale:
        if len(locations) != DEFAULT_CONFIG.total_locations:
            record("scale_and_period_coverage", f"Expected {DEFAULT_CONFIG.total_locations} locations, got {len(locations)}")
        if len(branches) != DEFAULT_CONFIG.total_branches:
            record("scale_and_period_coverage", f"Expected {DEFAULT_CONFIG.total_branches} branches, got {len(branches)}")
        distinct_regions = {loc.get("region_name", "") for loc in locations if loc.get("region_name")}
        if len(distinct_regions) < 25:
            record("scale_and_period_coverage", f"Expected ~30 regions, got {len(distinct_regions)}")

    expected_days = (DEFAULT_CONFIG.end_date - DEFAULT_CONFIG.start_date).days
    for lid in loc_by_id:
        loc_day_count = sum(1 for k_lid, _ in weather_by_key if k_lid == lid)
        if loc_day_count != expected_days:
            record("scale_and_period_coverage", f"location {lid} has {loc_day_count} weather days, expected {expected_days}")
        if (lid, date(2024, 2, 29)) not in weather_by_key:
            record("scale_and_period_coverage", f"location {lid} missing 2024-02-29 weather day")

    total_applicable_cells = 0
    filled_applicable_cells = 0

    for row in branches:
        bid = row.get("branch_id", "")
        if require_core_passports:
            for field_name in REQUIRED_PASSPORT_FIELDS:
                if (row.get(field_name) or "").strip() in ("", NOT_APPLICABLE_TOKEN):
                    record("passport_physical_invariants", f"{bid} missing required {field_name}")
        elif not row.get("synthetic_address"):
            record("passport_physical_invariants", f"{bid} missing synthetic_address")

        for field_name in DESCRIPTIVE_PASSPORT_FIELDS:
            val = row.get(field_name, "")
            if val != NOT_APPLICABLE_TOKEN:
                total_applicable_cells += 1
                if val != "":
                    filled_applicable_cells += 1

        enum_checks = (
            ("object_type", VALID_OBJECT_TYPES),
            ("placement_type", VALID_PLACEMENT_TYPES),
            ("wall_material", VALID_WALL_MATERIALS),
            ("insulation_level", VALID_INSULATION_LEVELS),
            ("window_type", VALID_WINDOW_TYPES),
            ("adjacent_heated_spaces", VALID_ADJACENT_SPACES),
            ("heating_type", VALID_HEATING_TYPES),
            ("weather_automation", VALID_WEATHER_AUTOMATION),
            ("weekly_schedule", VALID_WEEKLY_SCHEDULES),
        )
        for field_name, allowed in enum_checks:
            val = row.get(field_name, "")
            if val != "" and val not in allowed:
                record("passport_physical_invariants", f"{bid} invalid {field_name}={val}")

        tot_area_raw = row.get("total_area_m2", "")
        heat_area_raw = row.get("heated_area_m2", "")
        tot_area = _parse_decimal(tot_area_raw) if tot_area_raw else None
        heat_area = _parse_decimal(heat_area_raw) if heat_area_raw else None

        if tot_area_raw != "":
            if tot_area is None or tot_area <= Decimal("0"):
                record("passport_physical_invariants", f"{bid} invalid total_area_m2={tot_area_raw}")
        if heat_area_raw != "":
            if heat_area is None or heat_area <= Decimal("0"):
                record("passport_physical_invariants", f"{bid} invalid heated_area_m2={heat_area_raw}")
        if tot_area is not None and heat_area is not None:
            if not (Decimal("0") < heat_area <= tot_area):
                record(
                    "passport_physical_invariants",
                    f"{bid} heated_area_m2={heat_area} > total_area_m2={tot_area}",
                )

        ceil_raw = row.get("avg_ceiling_height_m", "")
        if ceil_raw != "":
            ceil_val = _parse_decimal(ceil_raw)
            if ceil_val is None or ceil_val <= Decimal("0"):
                record("passport_physical_invariants", f"{bid} invalid avg_ceiling_height_m={ceil_raw}")

        floors_raw = row.get("building_floors", "")
        if floors_raw != "":
            try:
                floors_val = int(floors_raw)
                if floors_val < 1:
                    record("passport_physical_invariants", f"{bid} building_floors={floors_raw} < 1")
            except ValueError:
                record("passport_physical_invariants", f"{bid} non-integer building_floors={floors_raw}")

        year_raw = row.get("build_year", "")
        if year_raw != "":
            try:
                year_val = int(year_raw)
                if year_val < 1800 or year_val > DEFAULT_CONFIG.start_date.year:
                    record("passport_physical_invariants", f"{bid} build_year={year_raw} out of bounds")
            except ValueError:
                record("passport_physical_invariants", f"{bid} non-integer build_year={year_raw}")

        if row.get("placement_type") == "detached" and row.get("adjacent_heated_spaces") not in ("", NOT_APPLICABLE_TOKEN):
            record("passport_physical_invariants", f"{bid} detached branch has adjacent_heated_spaces={row.get('adjacent_heated_spaces')}")
        if row.get("heating_type") == "electric_only" and row.get("weather_automation") not in ("", NOT_APPLICABLE_TOKEN):
            record("passport_physical_invariants", f"{bid} electric_only branch has weather_automation={row.get('weather_automation')}")

    for bid, row in branch_by_id.items():
        if bid not in contract_by_branch:
            record("heating_meter_contract_consistency", f"{bid} missing contract")
            continue
        ctr = contract_by_branch[bid]
        scheme = ctr.get("payment_scheme", "")
        if scheme not in VALID_PAYMENT_SCHEMES:
            record("heating_meter_contract_consistency", f"{bid} invalid payment_scheme={scheme}")
        mtr = meter_by_branch.get(bid)
        htype = row.get("heating_type", "")
        if htype == "electric_only":
            if mtr is not None:
                record("heating_meter_contract_consistency", f"{bid} electric_only must not have Gcal meter")
            if scheme != "not_applicable_electric_only":
                record("heating_meter_contract_consistency", f"{bid} electric_only invalid scheme={scheme}")
            if ctr.get("billing_unit") != NOT_APPLICABLE_TOKEN:
                record("heating_meter_contract_consistency", f"{bid} electric_only billing_unit != not_applicable")
            for trf in tariffs_by_contract.get(ctr["contract_id"], []):
                if (
                    trf.get("fixed_part_rub_per_month") != NOT_APPLICABLE_TOKEN
                    or trf.get("variable_tariff_rub_per_gcal") != NOT_APPLICABLE_TOKEN
                ):
                    record("heating_meter_contract_consistency", f"{bid} electric_only tariff must be not_applicable")
        if mtr is not None:
            boundary = mtr.get("accounting_boundary", "")
            scope = mtr.get("meter_scope", "")
            if boundary not in VALID_ACCOUNTING_BOUNDARIES:
                record("heating_meter_contract_consistency", f"{mtr.get('meter_id')} invalid boundary={boundary}")
            if scope not in VALID_METER_SCOPES:
                record("heating_meter_contract_consistency", f"{mtr.get('meter_id')} invalid scope={scope}")
            if boundary == "whole_building_shared" and row.get("placement_type") not in ("", "embedded"):
                record("heating_meter_contract_consistency", f"{bid} shared meter on non-embedded placement={row.get('placement_type')}")
            if scheme == "not_applicable_electric_only":
                record("heating_meter_contract_consistency", f"{bid} has meter under electric_only contract")
        if scheme == "fixed_rent_all_inclusive":
            for trf in tariffs_by_contract.get(ctr["contract_id"], []):
                var_val = _parse_decimal(trf.get("variable_tariff_rub_per_gcal", ""))
                if var_val is None or var_val != Decimal("0.00"):
                    record("heating_meter_contract_consistency", f"{bid} fixed_rent tariff has non-zero variable rate")

    valid_readings_by_meter: dict[str, list[tuple[date, Decimal]]] = {}
    for mid in meter_by_id:
        m_readings = readings_by_meter.get(mid, [])
        parsed_valid: list[tuple[date, Decimal]] = []
        date_to_status: dict[date, str] = {}
        for r in m_readings:
            status = r.get("reading_status", "")
            if status not in VALID_READING_STATUSES:
                record("readings_monotonic_and_endpoints", f"{mid} invalid reading_status={status}")
                continue
            r_date = _parse_date(r.get("reading_date", ""))
            if r_date is None:
                record("readings_monotonic_and_endpoints", f"{mid} invalid reading_date={r.get('reading_date')}")
                continue
            date_to_status[r_date] = status
            raw_val = r.get("reading_gcal", "")
            if status == "missing":
                if raw_val != "":
                    record("readings_monotonic_and_endpoints", f"{mid} missing reading has non-empty value={raw_val}")
            else:
                dec_val = _parse_decimal(raw_val)
                if dec_val is None or dec_val < Decimal("0"):
                    record("readings_monotonic_and_endpoints", f"{mid} invalid reading_gcal={raw_val} on {r_date}")
                else:
                    parsed_valid.append((r_date, dec_val))

        if date_to_status.get(DEFAULT_CONFIG.start_date) != "valid":
            record("readings_monotonic_and_endpoints", f"{mid} missing valid initial reading on {DEFAULT_CONFIG.start_date}")
        if date_to_status.get(DEFAULT_CONFIG.end_date) != "valid":
            record("readings_monotonic_and_endpoints", f"{mid} missing valid final reading on {DEFAULT_CONFIG.end_date}")

        parsed_valid.sort(key=lambda pair: pair[0])
        for idx in range(len(parsed_valid) - 1):
            d1, v1 = parsed_valid[idx]
            d2, v2 = parsed_valid[idx + 1]
            if v2 < v1:
                record("readings_monotonic_and_endpoints", f"{mid} decreasing reading {d1}={v1} -> {d2}={v2}")
        valid_readings_by_meter[mid] = parsed_valid

    for (lid, d_val), row in weather_by_key.items():
        t_dec = _parse_decimal(row.get("t_mean_c", ""))
        hdd_dec = _parse_decimal(row.get("hdd_18", ""))
        if t_dec is None or hdd_dec is None:
            record("weather_hdd_consistency", f"weather ({lid}, {d_val}) invalid numeric value")
            continue
        expected_hdd = max(Decimal("0.0"), DEFAULT_CONFIG.hdd_base_temp_c - t_dec)
        if _quantize(expected_hdd, 1) != _quantize(hdd_dec, 1):
            record("weather_hdd_consistency", f"weather ({lid}, {d_val}) hdd={hdd_dec} != expected {expected_hdd}")

    parsed_tariffs_by_contract: dict[str, list[tuple[date, date, str, str]]] = {}
    for cid in contract_by_id:
        t_rows = tariffs_by_contract.get(cid, [])
        if not t_rows:
            record("tariffs_non_overlapping_and_covering", f"{cid} has no tariff periods")
            continue
        parsed_periods: list[tuple[date, date, str, str]] = []
        bad_row = False
        for t in t_rows:
            vf = _parse_date(t.get("valid_from", ""))
            vt = _parse_date(t.get("valid_to", ""))
            if vf is None or vt is None or vf >= vt:
                record("tariffs_non_overlapping_and_covering", f"{cid} invalid dates {t.get('valid_from')}..{t.get('valid_to')}")
                bad_row = True
                continue
            parsed_periods.append(
                (
                    vf,
                    vt,
                    t.get("fixed_part_rub_per_month", ""),
                    t.get("variable_tariff_rub_per_gcal", ""),
                )
            )
        if bad_row or not parsed_periods:
            continue
        parsed_periods.sort(key=lambda item: item[0])
        if parsed_periods[0][0] != DEFAULT_CONFIG.start_date or parsed_periods[-1][1] != DEFAULT_CONFIG.end_date:
            record(
                "tariffs_non_overlapping_and_covering",
                f"{cid} tariffs do not cover [{DEFAULT_CONFIG.start_date}, {DEFAULT_CONFIG.end_date})",
            )
        for idx in range(len(parsed_periods) - 1):
            if parsed_periods[idx][1] != parsed_periods[idx + 1][0]:
                record(
                    "tariffs_non_overlapping_and_covering",
                    f"{cid} gap/overlap between {parsed_periods[idx][1]} and {parsed_periods[idx + 1][0]}",
                )
        parsed_tariffs_by_contract[cid] = parsed_periods

    for mid, m_info in meter_by_id.items():
        m_intervals = intervals_by_meter.get(mid, [])
        expected_pairs = valid_readings_by_meter.get(mid, [])
        if len(expected_pairs) >= 2 and len(m_intervals) != len(expected_pairs) - 1:
            record(
                "heat_intervals_reconstruction_and_rules",
                f"{mid} interval count {len(m_intervals)} != expected {len(expected_pairs) - 1}",
            )
        m_intervals_sorted = sorted(m_intervals, key=lambda r: r.get("start_date", ""))
        for idx, row in enumerate(m_intervals_sorted):
            iid = row.get("interval_id", "")
            s_date = _parse_date(row.get("start_date", ""))
            e_date = _parse_date(row.get("end_date", ""))
            if s_date is None or e_date is None or s_date >= e_date:
                record("heat_intervals_reconstruction_and_rules", f"{iid} invalid interval dates")
                continue
            if idx < len(expected_pairs) - 1:
                exp_s, exp_sv = expected_pairs[idx]
                exp_e, exp_ev = expected_pairs[idx + 1]
                if s_date != exp_s or e_date != exp_e:
                    record("heat_intervals_reconstruction_and_rules", f"{iid} dates {s_date}..{e_date} != readings {exp_s}..{exp_e}")
                s_read = _parse_decimal(row.get("start_reading_gcal", ""))
                e_read = _parse_decimal(row.get("end_reading_gcal", ""))
                if s_read != exp_sv or e_read != exp_ev:
                    record("heat_intervals_reconstruction_and_rules", f"{iid} reading values do not match readings.csv")

            dur = (e_date - s_date).days
            if row.get("duration_days") != str(dur):
                record("heat_intervals_reconstruction_and_rules", f"{iid} duration_days={row.get('duration_days')} != {dur}")

            bid = row.get("branch_id", "")
            if bid in branch_by_id:
                if row.get("heated_area_m2", "") != branch_by_id[bid].get("heated_area_m2", ""):
                    record(
                        "heat_intervals_reconstruction_and_rules",
                        f"{iid} heated_area_m2 mismatches observable branches.csv",
                    )

            s_read = _parse_decimal(row.get("start_reading_gcal", ""))
            e_read = _parse_decimal(row.get("end_reading_gcal", ""))
            cons = _parse_decimal(row.get("consumption_gcal", ""))
            if s_read is not None and e_read is not None and cons is not None:
                if _quantize(e_read - s_read, 3) != _quantize(cons, 3):
                    record("heat_intervals_reconstruction_and_rules", f"{iid} consumption_gcal != end - start")

            lid = row.get("location_id", "")
            temps: list[Decimal] = []
            hdds: list[Decimal] = []
            missing_w = False
            for off in range(dur):
                d_cur = s_date + timedelta(days=off)
                w_row = weather_by_key.get((lid, d_cur))
                if w_row is None:
                    missing_w = True
                    break
                t_val = _parse_decimal(w_row.get("t_mean_c", ""))
                h_val = _parse_decimal(w_row.get("hdd_18", ""))
                if t_val is None or h_val is None:
                    missing_w = True
                    break
                temps.append(t_val)
                hdds.append(h_val)

            if missing_w:
                record("heat_intervals_reconstruction_and_rules", f"{iid} missing weather days for [{s_date}, {e_date})")
            elif temps:
                exp_avg = _quantize(sum(temps) / Decimal(len(temps)), 2)
                exp_hdd = _quantize(sum(hdds), 1)
                got_avg = _parse_decimal(row.get("avg_temp_c", ""))
                got_hdd = _parse_decimal(row.get("hdd_18", ""))
                if got_avg != exp_avg:
                    record("heat_intervals_reconstruction_and_rules", f"{iid} avg_temp_c={got_avg} != {exp_avg}")
                if got_hdd != exp_hdd:
                    record("heat_intervals_reconstruction_and_rules", f"{iid} hdd_18={got_hdd} != {exp_hdd}")

            boundary = row.get("accounting_boundary", "")
            if boundary == "whole_building_shared":
                if row.get("is_individual_comparable") != SYNTHETIC_FALSE_TOKEN:
                    record("heat_intervals_reconstruction_and_rules", f"{iid} shared meter marked comparable")
                if row.get("branch_attributed_gcal") != "":
                    record("heat_intervals_reconstruction_and_rules", f"{iid} shared meter has branch_attributed_gcal")
            elif boundary == "branch_individual":
                if row.get("is_individual_comparable") != SYNTHETIC_TRUE_TOKEN:
                    record("heat_intervals_reconstruction_and_rules", f"{iid} individual meter marked non-comparable")
                if row.get("branch_attributed_gcal") != row.get("consumption_gcal"):
                    record("heat_intervals_reconstruction_and_rules", f"{iid} branch_attributed_gcal != consumption_gcal")

            c_status = row.get("cost_status", "")
            if c_status not in VALID_COST_STATUSES:
                record("heat_intervals_reconstruction_and_rules", f"{iid} invalid cost_status={c_status}")
            else:
                cid = row.get("contract_id", "")
                scheme = row.get("payment_scheme", "")
                c_tariffs = parsed_tariffs_by_contract.get(cid, [])
                overlaps = [t for t in c_tariffs if t[0] < e_date and t[1] > s_date]
                if boundary == "whole_building_shared" and scheme == "shared_building_unallocated":
                    if c_status != "shared_meter_unallocated" or row.get("cost_rub") != "":
                        record("heat_intervals_reconstruction_and_rules", f"{iid} invalid cost for unallocated shared meter")
                elif scheme == "fixed_rent_all_inclusive":
                    if c_status != "exact" or row.get("cost_rub") == "":
                        record("heat_intervals_reconstruction_and_rules", f"{iid} fixed rent cost should be exact")
                elif len(overlaps) > 1 and cons is not None and cons > Decimal("0"):
                    if c_status != "uncertain_tariff_change_in_gap" or row.get("cost_rub") != "":
                        record("heat_intervals_reconstruction_and_rules", f"{iid} gap across tariff change must be uncertain")
                elif len(overlaps) == 1 and cons is not None and c_status == "exact":
                    _, _, f_str, v_str = overlaps[0]
                    f_dec = _parse_decimal(f_str)
                    v_dec = _parse_decimal(v_str)
                    if f_dec is not None and v_dec is not None:
                        months_cnt = Decimal(row.get("months_spanned", "0"))
                        exp_cost = _quantize(months_cnt * f_dec + cons * v_dec, 2)
                        got_cost = _parse_decimal(row.get("cost_rub", ""))
                        if got_cost != exp_cost:
                            record("heat_intervals_reconstruction_and_rules", f"{iid} cost_rub={got_cost} != {exp_cost}")

    eval_dir = input_dir / "evaluation"
    if eval_dir.is_dir():
        full_truth_path = eval_dir / "branches_full_truth.csv"
        if full_truth_path.is_file():
            _, full_rows = _read_csv_rows(full_truth_path)
            full_by_id = {r["branch_id"]: r for r in full_rows}
            for bid, obs in branch_by_id.items():
                if bid not in full_by_id:
                    record("evaluation_consistency", f"branches_full_truth missing {bid}")
                    continue
                truth = full_by_id[bid]
                t_area = _parse_decimal(truth.get("total_area_m2", ""))
                h_area = _parse_decimal(truth.get("heated_area_m2", ""))
                if t_area is None or h_area is None or not (Decimal("0") < h_area <= t_area):
                    record("evaluation_consistency", f"truth {bid} invalid area {h_area}/{t_area}")
                for col in DESCRIPTIVE_PASSPORT_FIELDS:
                    if obs.get(col, "") != "" and obs.get(col) != truth.get(col):
                        record("evaluation_consistency", f"truth mismatch {bid}.{col}")

        knn_path = eval_dir / "knn_heated_area_truth.csv"
        if knn_path.is_file():
            _, knn_rows = _read_csv_rows(knn_path)
            for row in knn_rows:
                bid = row.get("branch_id", "")
                obs = branch_by_id.get(bid)
                if obs is None:
                    record("evaluation_consistency", f"knn target unknown branch {bid}")
                    continue
                if obs.get("total_area_m2", "") == "":
                    record("evaluation_consistency", f"knn target {bid} missing observable total_area_m2")
                if obs.get("heated_area_m2", "") != "":
                    record("evaluation_consistency", f"knn target {bid} heated_area_m2 not hidden")

        missing_path = eval_dir / "missing_readings_truth.csv"
        if missing_path.is_file():
            _, m_rows = _read_csv_rows(missing_path)
            pub_reading_map = {(r["meter_id"], r["reading_date"]): r for r in readings}
            for row in m_rows:
                mid = row.get("meter_id", "")
                rdate_str = row.get("reading_date", "")
                key = (mid, rdate_str)
                pub_r = pub_reading_map.get(key)
                if pub_r is None or pub_r.get("reading_status") != "missing":
                    record("evaluation_consistency", f"missing truth {key} not missing in readings.csv")
                    continue
                true_val = _parse_decimal(row.get("true_reading_gcal", ""))
                rdate = _parse_date(rdate_str)
                if true_val is None or rdate is None:
                    record("evaluation_consistency", f"missing truth {key} invalid true_reading_gcal")
                    continue
                valid_list = valid_readings_by_meter.get(mid, [])
                prev_vals = [v for d, v in valid_list if d < rdate]
                next_vals = [v for d, v in valid_list if d > rdate]
                if not prev_vals or not next_vals or not (prev_vals[-1] <= true_val <= next_vals[0]):
                    record("evaluation_consistency", f"missing truth {key} violates monotonicity")

        scenarios_path = eval_dir / "scenarios_truth.json"
        if scenarios_path.is_file():
            sc_data = json.loads(scenarios_path.read_text(encoding="utf-8"))
            for sc_key in (
                "scenario_1_cold_snap",
                "scenario_2_thaw_overheating",
                "scenario_3_tariff_hike",
                "scenario_4_missed_reading",
            ):
                sc_obj = sc_data.get(sc_key, {})
                peers = sc_obj.get("comparable_peer_branch_ids", [])
                valid_peers = [
                    pid
                    for pid in peers
                    if pid in meter_by_branch
                    and meter_by_branch[pid].get("accounting_boundary") == "branch_individual"
                    and meter_by_branch[pid].get("meter_scope") == "heating_only"
                ]
                min_req_peers = 1 if allow_custom_scale else DEFAULT_CONFIG.min_peers_per_scenario
                if len(valid_peers) < min_req_peers:
                    record("evaluation_consistency", f"{sc_key} has only {len(valid_peers)} comparable peers")
            thaw = sc_data.get("scenario_2_thaw_overheating", {})
            thaw_bid = thaw.get("branch_id", "")
            if thaw_bid not in branch_by_id:
                record("evaluation_consistency", f"scenario_2 unknown branch {thaw_bid}")
            else:
                cf_gcal = _parse_decimal(str(thaw.get("counterfactual_march_2025_gcal", "")))
                act_gcal = _parse_decimal(str(thaw.get("observed_march_2025_gcal", "")))
                exc_gcal = _parse_decimal(str(thaw.get("excess_gcal", "")))
                trf_val = _parse_decimal(str(thaw.get("tariff_rub_per_gcal", "")))
                exc_cost = _parse_decimal(str(thaw.get("excess_cost_rub", "")))
                if None in (cf_gcal, act_gcal, exc_gcal, trf_val, exc_cost):
                    record("evaluation_consistency", "scenario_2 missing numeric fields")
                else:
                    if _quantize(act_gcal - cf_gcal, 3) != _quantize(exc_gcal, 3):
                        record("evaluation_consistency", "scenario_2 excess_gcal arithmetic mismatch")
                    if _quantize(exc_gcal * trf_val, 2) != _quantize(exc_cost, 2):
                        record("evaluation_consistency", "scenario_2 excess_cost_rub arithmetic mismatch")

    completeness_ratio = (
        round(filled_applicable_cells / total_applicable_cells, 6)
        if total_applicable_cells > 0
        else 0.0
    )
    usable_branches_individual = sum(
        1 for m in meters if m.get("accounting_boundary") == "branch_individual"
    )
    usable_branches_pure_heating = sum(
        1
        for m in meters
        if m.get("accounting_boundary") == "branch_individual"
        and m.get("meter_scope") == "heating_only"
    )
    usable_branches_pure_heating_with_area = sum(
        1
        for m in meters
        if m.get("accounting_boundary") == "branch_individual"
        and m.get("meter_scope") == "heating_only"
        and branch_by_id.get(m.get("branch_id", ""), {}).get("heated_area_m2", "") != ""
    )
    usable_intervals_individual = sum(
        1 for r in heat_intervals if r.get("is_individual_comparable") == SYNTHETIC_TRUE_TOKEN
    )
    usable_intervals_pure_heating = sum(
        1
        for r in heat_intervals
        if r.get("is_individual_comparable") == SYNTHETIC_TRUE_TOKEN
        and r.get("meter_scope") == "heating_only"
    )
    usable_intervals_pure_heating_with_area = sum(
        1
        for r in heat_intervals
        if r.get("is_individual_comparable") == SYNTHETIC_TRUE_TOKEN
        and r.get("meter_scope") == "heating_only"
        and r.get("heated_area_m2", "") != ""
    )

    metrics = {
        "distinct_regions": len({loc.get("region_name", "") for loc in locations if loc.get("region_name")}),
        "total_descriptive_cells": len(branches) * len(DESCRIPTIVE_PASSPORT_FIELDS),
        "applicable_descriptive_cells": total_applicable_cells,
        "filled_applicable_cells": filled_applicable_cells,
        "completeness_ratio": completeness_ratio,
        "usable_branches_individual": usable_branches_individual,
        "usable_branches_pure_heating": usable_branches_pure_heating,
        "usable_branches_pure_heating_with_area": usable_branches_pure_heating_with_area,
        "usable_intervals_individual": usable_intervals_individual,
        "usable_intervals_pure_heating": usable_intervals_pure_heating,
        "usable_intervals_pure_heating_with_area": usable_intervals_pure_heating_with_area,
        "uncertain_tariff_gap_intervals": sum(
            1 for r in heat_intervals if r.get("cost_status") == "uncertain_tariff_change_in_gap"
        ),
        "shared_unallocated_intervals": sum(
            1 for r in heat_intervals if r.get("cost_status") == "shared_meter_unallocated"
        ),
        "measured_zero_intervals": sum(
            1 for r in heat_intervals if _parse_decimal(r.get("consumption_gcal", "")) == Decimal("0.000")
        ),
        "missing_reading_rows": sum(
            1 for r in readings if r.get("reading_status") == "missing"
        ),
    }

    return ValidationReport(
        input_dir=str(input_dir),
        rule_violations=violations,
        violation_samples=samples,
        table_row_counts=row_counts,
        metrics=metrics,
    )


def format_validation_summary(report: ValidationReport) -> str:
    lines = [
        f"Validation target: {report.input_dir}",
        f"Status: {'PASS' if report.passed else 'FAIL'} (total violations: {report.total_violations})",
        "",
        "Rule violation counts:",
    ]
    for rule_name, count in report.rule_violations.items():
        lines.append(f"  - {rule_name}: {count}")
        for sample in report.violation_samples.get(rule_name, []):
            lines.append(f"      * {sample}")
    lines.append("")
    lines.append("Table row counts:")
    for tbl, cnt in report.table_row_counts.items():
        lines.append(f"  - {tbl}: {cnt}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate synthetic PostCode Challenge 2.0 energy dataset CSVs."
    )
    parser.add_argument("--input", required=True, help="Dataset root directory containing public/")
    parser.add_argument(
        "--allow-custom-scale",
        action="store_true",
        help="Skip fixed 100-location / 2000-branch count checks.",
    )
    parser.add_argument(
        "--require-core-passports", action="store_true",
        help="Require the fields used to create every branch passport.",
    )
    args = parser.parse_args(argv)
    report = validate_dataset(
        Path(args.input),
        allow_custom_scale=args.allow_custom_scale,
        require_core_passports=args.require_core_passports,
    )
    print(format_validation_summary(report))
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
