import argparse
import csv
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
from pathlib import Path
import sys

from tools.energy_dataset.physics import TariffPeriod, calculate_interval_cost, count_calendar_months

from tools.energy_dataset_v2.config import (
    AIR_TEMPERATURE_KIND,
    DEFAULT_V2_CONFIG,
    NON_APPLICABLE_TOKENS,
    NOT_APPLICABLE_TOKEN,
    NO_ROOF_TOKEN,
    NO_TAMBOUR_TOKEN,
    SYNTHETIC_FALSE_TOKEN,
    SYNTHETIC_TRUE_TOKEN,
    V2_CORE_BRANCH_FIELDS,
    V2_FORBIDDEN_PUBLIC_COLUMNS,
    V2_PUBLIC_TABLE_SCHEMAS,
    V2_SECONDARY_BRANCH_FIELDS,
    V2_VALID_AIRTIGHTNESS,
    V2_VALID_BOILER_TYPES,
    V2_VALID_BOOL,
    V2_VALID_BOOL_OR_NA,
    V2_VALID_BUILDING_ARCHETYPES,
    V2_VALID_EMITTER_TYPES,
    V2_VALID_FLOOR_MATERIALS,
    V2_VALID_FUEL_TYPES,
    V2_VALID_INSULATION_MATERIALS,
    V2_VALID_OBJECT_TYPES,
    V2_VALID_PIPE_INSULATION,
    V2_VALID_ROOF_MATERIALS,
    V2_VALID_ROOM_EMITTER_TYPES,
    V2_VALID_ROOM_PURPOSES,
    V2_VALID_THERMAL_BRIDGES,
    V2_VALID_VESTIBULE_STATES,
    V2_VALID_WAREHOUSE_EMITTER_TYPES,
    V2_VALID_WINDOW_AIRTIGHTNESS,
    V2_VALID_WINDOW_TYPES,
    V2_VALID_YES_PARTIAL_NO,
    V2_VALID_YES_PARTIAL_NO_NA,
    VALID_ACCOUNTING_BOUNDARIES,
    VALID_ADJACENT_SPACES,
    VALID_COST_STATUSES,
    VALID_HEATING_TYPES,
    VALID_INSULATION_LEVELS,
    VALID_METER_SCOPES,
    VALID_PAYMENT_SCHEMES,
    VALID_PLACEMENT_TYPES,
    VALID_READING_STATUSES,
    VALID_WALL_MATERIALS,
    VALID_WEATHER_AUTOMATION,
    VALID_WEEKLY_SCHEDULES,
    WAREHOUSE_OBJECT_TYPE,
    WAREHOUSE_ROOM_ID,
)


@dataclass
class ValidationV2Report:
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
    if text == "" or text in NON_APPLICABLE_TOKENS:
        return None
    try:
        value = Decimal(text)
        return value if value.is_finite() else None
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


def validate_dataset_v2(
    input_dir: Path,
    allow_custom_scale: bool = False,
) -> ValidationV2Report:
    rule_names = (
        "required_files_and_schemas",
        "no_hidden_fields_in_public",
        "synthetic_and_coordinate_markers",
        "primary_keys_unique",
        "foreign_keys_exist",
        "scale_and_period_coverage",
        "passport_core_and_enum_invariants",
        "passport_physical_and_applicability_invariants",
        "rooms_boilers_and_warehouse_balances",
        "weather_seasons_operations_temperatures",
        "heating_meter_contract_consistency",
        "readings_monotonic_and_endpoints",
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

    for filename, expected_cols in V2_PUBLIC_TABLE_SCHEMAS.items():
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
            record("required_files_and_schemas", f"Schema mismatch in {filename}")
        if not rows and filename not in ("boilers.csv", "rooms.csv"):
            record("required_files_and_schemas", f"Empty table: {filename}")
        for col in headers:
            if col in V2_FORBIDDEN_PUBLIC_COLUMNS:
                record("no_hidden_fields_in_public", f"{filename} has forbidden column {col}")

    locations = tables["locations.csv"]
    branches = tables["branches.csv"]
    rooms = tables["rooms.csv"]
    boilers = tables["boilers.csv"]
    weather_daily = tables["weather_daily.csv"]
    heating_seasons = tables["heating_seasons.csv"]
    meters = tables["meters.csv"]
    readings = tables["readings.csv"]
    contracts = tables["contracts.csv"]
    tariffs = tables["tariffs.csv"]
    heat_intervals = tables["heat_intervals.csv"]
    op_hours = tables["heat_operation_hours.csv"]
    room_temps = tables["heat_room_temperatures.csv"]

    for loc in locations:
        if loc.get("coord_precision") != DEFAULT_V2_CONFIG.coord_precision_label:
            record("synthetic_and_coordinate_markers", f"locations {loc.get('location_id')} coord_precision")
        if loc.get("is_synthetic") != SYNTHETIC_TRUE_TOKEN:
            record("synthetic_and_coordinate_markers", f"locations {loc.get('location_id')} is_synthetic")

    for table_name in V2_PUBLIC_TABLE_SCHEMAS:
        if table_name == "locations.csv":
            continue
        for row_idx, row in enumerate(tables[table_name], start=1):
            if row.get("is_synthetic") != SYNTHETIC_TRUE_TOKEN:
                record("synthetic_and_coordinate_markers", f"{table_name} row {row_idx} is_synthetic")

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

    room_by_id: dict[str, dict[str, str]] = {}
    rooms_by_branch: dict[str, list[dict[str, str]]] = {}
    for row in rooms:
        rid = row.get("room_id", "")
        bid = row.get("branch_id", "")
        if not rid or rid in room_by_id:
            record("primary_keys_unique", f"rooms duplicate/empty room_id={rid}")
        else:
            room_by_id[rid] = row
        rooms_by_branch.setdefault(bid, []).append(row)

    boiler_ids: set[str] = set()
    boilers_by_branch: dict[str, list[dict[str, str]]] = {}
    for row in boilers:
        blid = row.get("boiler_id", "")
        bid = row.get("branch_id", "")
        if not blid or blid in boiler_ids:
            record("primary_keys_unique", f"boilers duplicate/empty boiler_id={blid}")
        boiler_ids.add(blid)
        boilers_by_branch.setdefault(bid, []).append(row)

    season_by_id: dict[str, dict[str, str]] = {}
    for row in heating_seasons:
        sid = row.get("season_id", "")
        if not sid or sid in season_by_id:
            record("primary_keys_unique", f"heating_seasons duplicate/empty season_id={sid}")
        else:
            season_by_id[sid] = row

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

    op_by_key: dict[tuple[str, str], dict[str, str]] = {}
    for row in op_hours:
        key = (row.get("branch_id", ""), row.get("month", ""))
        if not key[0] or not key[1] or key in op_by_key:
            record("primary_keys_unique", f"heat_operation_hours bad/duplicate {key}")
        else:
            op_by_key[key] = row

    temp_obs_ids: set[str] = set()
    temp_keys: set[tuple[str, str, str]] = set()
    for row in room_temps:
        tid = row.get("temp_obs_id", "")
        tkey = (row.get("branch_id", ""), row.get("room_id", ""), row.get("month", ""))
        if not tid or tid in temp_obs_ids:
            record("primary_keys_unique", f"heat_room_temperatures duplicate/empty temp_obs_id={tid}")
        temp_obs_ids.add(tid)
        if not all(tkey) or tkey in temp_keys:
            record("primary_keys_unique", f"heat_room_temperatures bad/duplicate key={tkey}")
        temp_keys.add(tkey)

    for row in branches:
        if row.get("location_id", "") not in loc_by_id:
            record("foreign_keys_exist", f"branches {row.get('branch_id')} unknown location_id")
    for row in rooms:
        if row.get("branch_id", "") not in branch_by_id:
            record("foreign_keys_exist", f"rooms {row.get('room_id')} unknown branch_id")
    for row in boilers:
        if row.get("branch_id", "") not in branch_by_id:
            record("foreign_keys_exist", f"boilers {row.get('boiler_id')} unknown branch_id")
    for row in heating_seasons:
        if row.get("location_id", "") not in loc_by_id:
            record("foreign_keys_exist", f"heating_seasons {row.get('season_id')} unknown location_id")
    for row in weather_daily:
        if row.get("location_id", "") not in loc_by_id:
            record("foreign_keys_exist", "weather_daily unknown location_id")
        sid = row.get("season_id", "")
        if row.get("heating_season_active") == SYNTHETIC_TRUE_TOKEN:
            if sid not in season_by_id or season_by_id[sid].get("location_id") != row.get("location_id"):
                record("foreign_keys_exist", f"weather_daily invalid season_id={sid}")
        elif sid != NOT_APPLICABLE_TOKEN:
            record("weather_seasons_operations_temperatures", f"weather_daily inactive day has season_id={sid}")
    for row in meters:
        if row.get("branch_id", "") not in branch_by_id:
            record("foreign_keys_exist", f"meters {row.get('meter_id')} unknown branch_id")
    for row in readings:
        if row.get("meter_id", "") not in meter_by_id:
            record("foreign_keys_exist", f"readings {row.get('reading_id')} unknown meter_id")
    for row in contracts:
        if row.get("branch_id", "") not in branch_by_id:
            record("foreign_keys_exist", f"contracts {row.get('contract_id')} unknown branch_id")
    for row in tariffs:
        if row.get("contract_id", "") not in contract_by_id:
            record("foreign_keys_exist", f"tariffs {row.get('tariff_id')} unknown contract_id")
    for row in op_hours:
        if row.get("branch_id", "") not in branch_by_id:
            record("foreign_keys_exist", f"heat_operation_hours unknown branch_id={row.get('branch_id')}")
    for row in room_temps:
        bid = row.get("branch_id", "")
        rid = row.get("room_id", "")
        if bid not in branch_by_id:
            record("foreign_keys_exist", f"heat_room_temperatures unknown branch_id={bid}")
        elif branch_by_id[bid].get("object_type") == WAREHOUSE_OBJECT_TYPE:
            if rid != WAREHOUSE_ROOM_ID:
                record("foreign_keys_exist", f"warehouse room_temp {bid} invalid room_id={rid}")
        else:
            if rid not in room_by_id or room_by_id[rid].get("branch_id") != bid:
                record("foreign_keys_exist", f"room_temp {bid} unknown/foreign room_id={rid}")

    for row in heat_intervals:
        iid = row.get("interval_id", "")
        mid = row.get("meter_id", "")
        bid = row.get("branch_id", "")
        lid = row.get("location_id", "")
        cid = row.get("contract_id", "")
        if mid not in meter_by_id or bid not in branch_by_id or lid not in loc_by_id or cid not in contract_by_id:
            record("foreign_keys_exist", f"heat_intervals {iid} broken FK")
        if mid in meter_by_id and meter_by_id[mid].get("branch_id") != bid:
            record("foreign_keys_exist", f"heat_intervals {iid} meter/branch mismatch")
        if bid in branch_by_id and branch_by_id[bid].get("location_id") != lid:
            record("foreign_keys_exist", f"heat_intervals {iid} branch/location mismatch")
        if bid in contract_by_branch and contract_by_branch[bid].get("contract_id") != cid:
            record("foreign_keys_exist", f"heat_intervals {iid} branch/contract mismatch")

    warehouse_count = sum(1 for r in branches if r.get("object_type") == WAREHOUSE_OBJECT_TYPE)
    new_branch_count = sum(
        1 for r in branches if (_parse_date(r.get("active_from", "")) or DEFAULT_V2_CONFIG.start_date) > DEFAULT_V2_CONFIG.start_date
    )
    if not allow_custom_scale:
        if len(locations) != DEFAULT_V2_CONFIG.total_locations:
            record("scale_and_period_coverage", f"Expected {DEFAULT_V2_CONFIG.total_locations} locations, got {len(locations)}")
        if len(branches) != DEFAULT_V2_CONFIG.total_branches:
            record("scale_and_period_coverage", f"Expected {DEFAULT_V2_CONFIG.total_branches} branches, got {len(branches)}")
        distinct_regions = {loc.get("region_name", "") for loc in locations if loc.get("region_name")}
        if len(distinct_regions) < 25:
            record("scale_and_period_coverage", f"Expected ~30 regions, got {len(distinct_regions)}")
    if warehouse_count == 0:
        record("scale_and_period_coverage", "Expected at least one warehouse object")
    if new_branch_count == 0:
        record("scale_and_period_coverage", "Expected at least one new branch with active_from > 2023-01-01")

    expected_days = (DEFAULT_V2_CONFIG.end_date - DEFAULT_V2_CONFIG.start_date).days
    for lid in loc_by_id:
        loc_day_count = sum(1 for k_lid, _ in weather_by_key if k_lid == lid)
        if loc_day_count != expected_days:
            record("scale_and_period_coverage", f"location {lid} has {loc_day_count} weather days")
        if (lid, date(2024, 2, 29)) not in weather_by_key:
            record("scale_and_period_coverage", f"location {lid} missing 2024-02-29 weather day")

    for row in branches:
        bid = row.get("branch_id", "")
        for field_name in V2_CORE_BRANCH_FIELDS:
            val = (row.get(field_name) or "").strip()
            if val == "" or (
                field_name != "branch_on_top_floor" and val in NON_APPLICABLE_TOKENS
            ):
                record("passport_core_and_enum_invariants", f"{bid} missing/invalid core {field_name}={val}")
        for field_name in V2_SECONDARY_BRANCH_FIELDS:
            if (row.get(field_name) or "").strip() == "":
                record("passport_core_and_enum_invariants", f"{bid} empty field {field_name} in clean v2")

        enum_checks = (
            ("object_type", V2_VALID_OBJECT_TYPES),
            ("placement_type", VALID_PLACEMENT_TYPES),
            ("building_archetype", V2_VALID_BUILDING_ARCHETYPES),
            ("branch_on_top_floor", V2_VALID_BOOL_OR_NA),
            ("has_major_overhaul", V2_VALID_BOOL),
            ("wall_material", VALID_WALL_MATERIALS),
            ("insulation_level", VALID_INSULATION_LEVELS),
            ("insulation_material", V2_VALID_INSULATION_MATERIALS),
            ("window_type", V2_VALID_WINDOW_TYPES),
            ("adjacent_heated_spaces", VALID_ADJACENT_SPACES),
            ("door_airtightness", V2_VALID_AIRTIGHTNESS),
            ("window_airtightness", V2_VALID_WINDOW_AIRTIGHTNESS),
            ("roof_in_thermal_envelope", V2_VALID_BOOL),
            ("roof_material", V2_VALID_ROOF_MATERIALS),
            ("roof_insulated", V2_VALID_YES_PARTIAL_NO_NA),
            ("floor_material", V2_VALID_FLOOR_MATERIALS),
            ("floor_insulated", V2_VALID_YES_PARTIAL_NO),
            ("thermal_bridges_level", V2_VALID_THERMAL_BRIDGES),
            ("has_vestibule", V2_VALID_BOOL),
            ("vestibule_state", V2_VALID_VESTIBULE_STATES),
            ("vestibule_heated", V2_VALID_BOOL_OR_NA),
            ("gates_included_in_door_minutes", V2_VALID_BOOL),
            ("has_heat_curtain", V2_VALID_BOOL),
            ("curtain_operational", V2_VALID_BOOL_OR_NA),
            ("heating_type", VALID_HEATING_TYPES),
            ("weather_automation", VALID_WEATHER_AUTOMATION),
            ("weekly_schedule", VALID_WEEKLY_SCHEDULES),
            ("fuel_type", V2_VALID_FUEL_TYPES),
            ("dominant_emitter_type", V2_VALID_EMITTER_TYPES),
            ("zonal_control_capable", V2_VALID_BOOL),
            ("hydraulic_balancing_present", V2_VALID_BOOL_OR_NA),
            ("pipe_insulation_state", V2_VALID_PIPE_INSULATION),
        )
        for field_name, allowed in enum_checks:
            val = row.get(field_name, "")
            if val not in allowed:
                record("passport_core_and_enum_invariants", f"{bid} invalid {field_name}={val}")

        tot_area = _parse_decimal(row.get("total_area_m2", ""))
        heat_area = _parse_decimal(row.get("heated_area_m2", ""))
        tot_vol = _parse_decimal(row.get("total_volume_m3", ""))
        heat_vol = _parse_decimal(row.get("heated_volume_m3", ""))
        cooled_area = _parse_decimal(row.get("cooled_area_m2", ""))
        facade_area = _parse_decimal(row.get("facade_area_m2", ""))
        glazing = _parse_decimal(row.get("facade_glazing_ratio", ""))
        gate_area = _parse_decimal(row.get("gate_total_area_m2", ""))
        door_area = _parse_decimal(row.get("exterior_door_total_area_m2", ""))
        curtain_kw = _parse_decimal(row.get("curtain_installed_power_kw", ""))
        boiler_kw = _parse_decimal(row.get("boiler_total_power_kw", ""))
        target_c = _parse_decimal(row.get("target_indoor_temp_c", ""))

        if (
            tot_area is None
            or heat_area is None
            or not (Decimal("0") < heat_area <= tot_area)
            or tot_vol is None
            or heat_vol is None
            or not (Decimal("0") < heat_vol <= tot_vol)
            or cooled_area is None
            or not (Decimal("0") <= cooled_area <= tot_area)
            or facade_area is None
            or facade_area <= Decimal("0")
            or glazing is None
            or not (Decimal("0") <= glazing <= Decimal("0.900"))
            or door_area is None
            or door_area <= Decimal("0")
            or target_c is None
            or not (Decimal("14.0") <= target_c <= Decimal("23.0"))
        ):
            record("passport_physical_and_applicability_invariants", f"{bid} numeric geometry/bounds violation")

        try:
            b_year = int(row.get("build_year", ""))
            floors = int(row.get("building_floors", ""))
            gate_cnt = int(row.get("gate_count", ""))
            door_cnt = int(row.get("exterior_door_count", ""))
            boiler_cnt = int(row.get("boiler_count", ""))
            heater_cnt = int(row.get("heater_units_count", ""))
        except ValueError:
            record("passport_physical_and_applicability_invariants", f"{bid} invalid integer field")
            continue

        if floors < 1 or not (1800 <= b_year <= 2022) or door_cnt < 1 or gate_cnt < 0 or boiler_cnt < 0 or heater_cnt < 0:
            record("passport_physical_and_applicability_invariants", f"{bid} out-of-range integer field")

        if row.get("has_major_overhaul") == SYNTHETIC_FALSE_TOKEN:
            if row.get("last_overhaul_year") != NOT_APPLICABLE_TOKEN:
                record("passport_physical_and_applicability_invariants", f"{bid} overhaul false requires not_applicable")
        else:
            try:
                ov_year = int(row.get("last_overhaul_year", ""))
                if not (b_year <= ov_year <= 2022):
                    record("passport_physical_and_applicability_invariants", f"{bid} overhaul year {ov_year} vs build {b_year}")
            except ValueError:
                record("passport_physical_and_applicability_invariants", f"{bid} invalid last_overhaul_year")

        if row.get("placement_type") == "detached":
            if (
                row.get("adjacent_heated_spaces") != NOT_APPLICABLE_TOKEN
                or row.get("branch_on_top_floor") != NOT_APPLICABLE_TOKEN
                or row.get("roof_in_thermal_envelope") != SYNTHETIC_TRUE_TOKEN
            ):
                record("passport_physical_and_applicability_invariants", f"{bid} detached roof/adjacent mismatch")
        else:
            if row.get("branch_on_top_floor") not in V2_VALID_BOOL or row.get("roof_in_thermal_envelope") != row.get("branch_on_top_floor"):
                record("passport_physical_and_applicability_invariants", f"{bid} embedded top_floor/roof mismatch")

        if row.get("roof_in_thermal_envelope") == SYNTHETIC_FALSE_TOKEN:
            if row.get("roof_material") != NO_ROOF_TOKEN or row.get("roof_insulated") != NOT_APPLICABLE_TOKEN:
                record("passport_physical_and_applicability_invariants", f"{bid} no_roof mismatch")
        else:
            if row.get("roof_material") == NO_ROOF_TOKEN or row.get("roof_insulated") == NOT_APPLICABLE_TOKEN:
                record("passport_physical_and_applicability_invariants", f"{bid} applicable roof has no_roof/NA")

        if row.get("has_vestibule") == SYNTHETIC_FALSE_TOKEN:
            if row.get("vestibule_state") != NO_TAMBOUR_TOKEN or row.get("vestibule_heated") != NOT_APPLICABLE_TOKEN:
                record("passport_physical_and_applicability_invariants", f"{bid} no_tambour mismatch")
        else:
            if row.get("vestibule_state") == NO_TAMBOUR_TOKEN or row.get("vestibule_heated") not in V2_VALID_BOOL:
                record("passport_physical_and_applicability_invariants", f"{bid} vestibule mismatch")

        if gate_cnt == 0:
            if gate_area != Decimal("0.00") or row.get("gates_included_in_door_minutes") != SYNTHETIC_FALSE_TOKEN:
                record("passport_physical_and_applicability_invariants", f"{bid} zero gates violation")
        elif gate_area is None or gate_area <= Decimal("0"):
            record("passport_physical_and_applicability_invariants", f"{bid} positive gates need positive area")

        if row.get("has_heat_curtain") == SYNTHETIC_FALSE_TOKEN:
            if row.get("curtain_operational") != NOT_APPLICABLE_TOKEN or curtain_kw != Decimal("0.00"):
                record("passport_physical_and_applicability_invariants", f"{bid} absent curtain must have 0 power and NA status")
        else:
            if row.get("curtain_operational") not in V2_VALID_BOOL or curtain_kw is None or curtain_kw <= Decimal("0"):
                record("passport_physical_and_applicability_invariants", f"{bid} installed curtain must preserve positive power")

        htype = row.get("heating_type", "")
        if htype == "electric_only":
            if (
                row.get("weather_automation") != NOT_APPLICABLE_TOKEN
                or row.get("fuel_type") != NOT_APPLICABLE_TOKEN
                or boiler_cnt != 0
                or boiler_kw != Decimal("0.00")
                or row.get("hydraulic_balancing_present") != NOT_APPLICABLE_TOKEN
                or row.get("pipe_insulation_state") != NOT_APPLICABLE_TOKEN
            ):
                record("passport_physical_and_applicability_invariants", f"{bid} electric_only inapplicable fields violation")
        elif htype == "central_water":
            if row.get("fuel_type") != NOT_APPLICABLE_TOKEN or boiler_cnt != 0 or boiler_kw != Decimal("0.00"):
                record("passport_physical_and_applicability_invariants", f"{bid} central_water must not have fuel/boilers")
        else:
            if row.get("fuel_type") == NOT_APPLICABLE_TOKEN or boiler_cnt < 1 or boiler_kw is None or boiler_kw <= Decimal("0"):
                record("passport_physical_and_applicability_invariants", f"{bid} own_boiler missing fuel/boilers")

        b_rooms = rooms_by_branch.get(bid, [])
        if row.get("object_type") == WAREHOUSE_OBJECT_TYPE:
            if b_rooms:
                record("rooms_boilers_and_warehouse_balances", f"{bid} warehouse must not have rows in rooms.csv")
            if row.get("dominant_emitter_type") not in V2_VALID_WAREHOUSE_EMITTER_TYPES or heater_cnt < 1:
                record("rooms_boilers_and_warehouse_balances", f"{bid} warehouse missing emitter metadata")
        else:
            if not b_rooms:
                record("rooms_boilers_and_warehouse_balances", f"{bid} non-warehouse must have rooms.csv rows")
            else:
                sum_area = Decimal("0")
                sum_h_area = Decimal("0")
                sum_vol = Decimal("0")
                sum_h_vol = Decimal("0")
                sum_em = 0
                for rm in b_rooms:
                    if rm.get("room_purpose") not in V2_VALID_ROOM_PURPOSES or rm.get("emitter_type") not in V2_VALID_ROOM_EMITTER_TYPES or rm.get("is_double_height") not in V2_VALID_BOOL:
                        record("rooms_boilers_and_warehouse_balances", f"{rm.get('room_id')} invalid room enum")
                        continue
                    ra = _parse_decimal(rm.get("area_m2", ""))
                    rh = _parse_decimal(rm.get("height_m", ""))
                    rs = _parse_decimal(rm.get("heated_share", ""))
                    if ra is None or rh is None or rs is None or ra <= 0 or rh <= 0 or not (Decimal("0") <= rs <= Decimal("1")):
                        record("rooms_boilers_and_warehouse_balances", f"{rm.get('room_id')} invalid room numbers")
                        continue
                    sum_area += ra
                    sum_h_area += ra * rs
                    sum_vol += ra * rh
                    sum_h_vol += ra * rs * rh
                    try:
                        sum_em += int(rm.get("emitter_count", ""))
                    except ValueError:
                        record("rooms_boilers_and_warehouse_balances", f"{rm.get('room_id')} invalid emitter_count")
                if (
                    _quantize(sum_area, 1) != tot_area
                    or _quantize(sum_h_area, 1) != heat_area
                    or _quantize(sum_vol, 2) != tot_vol
                    or _quantize(sum_h_vol, 2) != heat_vol
                    or _quantize(sum_vol / sum_area, 2) != _parse_decimal(row.get("avg_ceiling_height_m", ""))
                    or sum_em != heater_cnt
                ):
                    record("rooms_boilers_and_warehouse_balances", f"{bid} room sum balance mismatch")

        b_boilers = boilers_by_branch.get(bid, [])
        if len(b_boilers) != boiler_cnt:
            record("rooms_boilers_and_warehouse_balances", f"{bid} boiler_count {boiler_cnt} != {len(b_boilers)}")
        elif boiler_cnt > 0:
            sum_kw = Decimal("0")
            for bl in b_boilers:
                if bl.get("boiler_type") not in V2_VALID_BOILER_TYPES:
                    record("rooms_boilers_and_warehouse_balances", f"{bl.get('boiler_id')} invalid boiler_type")
                kw = _parse_decimal(bl.get("rated_power_kw", ""))
                eff = _parse_decimal(bl.get("efficiency_pct", ""))
                if kw is None or kw <= 0 or eff is None or not (Decimal("65") <= eff <= Decimal("98")):
                    record("rooms_boilers_and_warehouse_balances", f"{bl.get('boiler_id')} invalid boiler numbers")
                else:
                    sum_kw += kw
            if _quantize(sum_kw, 2) != boiler_kw:
                record("rooms_boilers_and_warehouse_balances", f"{bid} boiler_total_power_kw mismatch")

    for (lid, d_val), row in weather_by_key.items():
        tm = _parse_decimal(row.get("t_mean_c", ""))
        tn = _parse_decimal(row.get("t_min_c", ""))
        tx = _parse_decimal(row.get("t_max_c", ""))
        hd = _parse_decimal(row.get("hdd_18", ""))
        if tm is None or tn is None or tx is None or hd is None:
            record("weather_seasons_operations_temperatures", f"weather ({lid}, {d_val}) invalid numeric")
            continue
        if not (tn <= tm <= tx):
            record("weather_seasons_operations_temperatures", f"weather ({lid}, {d_val}) min/mean/max violated")
        exp_hdd = max(Decimal("0.0"), DEFAULT_V2_CONFIG.hdd_base_temp_c - tm)
        if _quantize(exp_hdd, 1) != _quantize(hd, 1):
            record("weather_seasons_operations_temperatures", f"weather ({lid}, {d_val}) hdd mismatch")

    for row in heating_seasons:
        sid = row.get("season_id", "")
        sd = _parse_date(row.get("season_start_date", ""))
        ed_raw = row.get("season_end_date", "")
        dur_raw = row.get("season_duration_days", "")
        if sd is None:
            record("weather_seasons_operations_temperatures", f"{sid} invalid season_start_date")
            continue
        if ed_raw == "" and dur_raw == "":
            continue
        ed = _parse_date(ed_raw)
        if ed is None or sd >= ed or dur_raw != str((ed - sd).days):
            record("weather_seasons_operations_temperatures", f"{sid} invalid end/duration")

    for row in op_hours:
        bid = row.get("branch_id", "")
        if bid not in branch_by_id:
            continue
        b = branch_by_id[bid]
        max_doors = int(b["exterior_door_count"]) + (
            int(b["gate_count"]) if b["gates_included_in_door_minutes"] == SYNTHETIC_TRUE_TOKEN else 0
        )
        try:
            oh = int(row.get("operating_hours", ""))
        except ValueError:
            record("weather_seasons_operations_temperatures", f"op_hours {bid} {row.get('month')} invalid hours")
            continue
        dm = _parse_decimal(row.get("door_open_minutes_per_day", ""))
        if not (0 <= oh <= 744) or dm is None or not (Decimal("0") <= dm <= Decimal(1440 * max_doors)):
            record("weather_seasons_operations_temperatures", f"op_hours {bid} {row.get('month')} range violation")

    for row in room_temps:
        if row.get("measurement_kind") != AIR_TEMPERATURE_KIND:
            record("weather_seasons_operations_temperatures", f"{row.get('temp_obs_id')} invalid measurement_kind")
        bid = row.get("branch_id", "")
        t_tgt = _parse_decimal(row.get("target_indoor_temp_c", ""))
        t_wrk = _parse_decimal(row.get("actual_work_temp_c", ""))
        t_nwk = _parse_decimal(row.get("actual_nonwork_temp_c", ""))
        if t_tgt is None or t_wrk is None or t_nwk is None:
            record("weather_seasons_operations_temperatures", f"{row.get('temp_obs_id')} invalid temperature value")
        elif not (Decimal("14") <= t_tgt <= Decimal("23") and Decimal("-5") <= t_wrk <= Decimal("32") and Decimal("-5") <= t_nwk <= Decimal("32")):
            record("weather_seasons_operations_temperatures", f"{row.get('temp_obs_id')} temperature outside allowed range")
        elif bid in branch_by_id and t_tgt != _parse_decimal(branch_by_id[bid].get("target_indoor_temp_c", "")):
            record("weather_seasons_operations_temperatures", f"{row.get('temp_obs_id')} target temp mismatch")
        month = row.get("month", "")
        month_start = _parse_date(month + "-01")
        active_from = _parse_date(branch_by_id.get(bid, {}).get("active_from", ""))
        if month_start is None or active_from is None or not (active_from <= month_start < DEFAULT_V2_CONFIG.end_date):
            record("weather_seasons_operations_temperatures", f"{row.get('temp_obs_id')} invalid active month")

    for bid, row in branch_by_id.items():
        if bid not in contract_by_branch:
            record("heating_meter_contract_consistency", f"{bid} missing contract")
            continue
        ctr = contract_by_branch[bid]
        scheme = ctr.get("payment_scheme", "")
        if scheme not in VALID_PAYMENT_SCHEMES:
            record("heating_meter_contract_consistency", f"{bid} invalid scheme={scheme}")
        mtr = meter_by_branch.get(bid)
        htype = row.get("heating_type", "")
        active_from = _parse_date(row.get("active_from", ""))
        expected_before_2023 = SYNTHETIC_TRUE_TOKEN if active_from == DEFAULT_V2_CONFIG.start_date else SYNTHETIC_FALSE_TOKEN
        if htype == "electric_only":
            if mtr is not None or scheme != "not_applicable_electric_only":
                record("heating_meter_contract_consistency", f"{bid} electric_only meter/scheme violation")
        if mtr is not None:
            if mtr.get("accounting_boundary") not in VALID_ACCOUNTING_BOUNDARIES or mtr.get("meter_scope") not in VALID_METER_SCOPES:
                record("heating_meter_contract_consistency", f"{mtr.get('meter_id')} invalid boundary/scope")
            if mtr.get("installed_before_2023") != expected_before_2023:
                record("heating_meter_contract_consistency", f"{mtr.get('meter_id')} installed_before_2023 mismatch")
            if mtr.get("accounting_boundary") == "whole_building_shared" and row.get("placement_type") != "embedded":
                record("heating_meter_contract_consistency", f"{bid} shared meter on non-embedded")

    valid_readings_by_meter: dict[str, list[tuple[date, Decimal]]] = {}
    for mid, m_info in meter_by_id.items():
        bid = m_info["branch_id"]
        b_start = _parse_date(branch_by_id[bid]["active_from"]) if bid in branch_by_id else DEFAULT_V2_CONFIG.start_date
        m_readings = readings_by_meter.get(mid, [])
        parsed_valid: list[tuple[date, Decimal]] = []
        date_to_status: dict[date, str] = {}
        for r in m_readings:
            status = r.get("reading_status", "")
            r_date = _parse_date(r.get("reading_date", ""))
            if status not in VALID_READING_STATUSES or r_date is None:
                record("readings_monotonic_and_endpoints", f"{mid} invalid reading status/date")
                continue
            date_to_status[r_date] = status
            raw_val = r.get("reading_gcal", "")
            if status == "missing":
                if raw_val != "":
                    record("readings_monotonic_and_endpoints", f"{mid} missing reading non-empty")
            else:
                dec_val = _parse_decimal(raw_val)
                if dec_val is None or dec_val < Decimal("0"):
                    record("readings_monotonic_and_endpoints", f"{mid} invalid reading_gcal")
                else:
                    parsed_valid.append((r_date, dec_val))
        if date_to_status.get(b_start) != "valid":
            record("readings_monotonic_and_endpoints", f"{mid} missing valid initial reading on {b_start}")
        if date_to_status.get(DEFAULT_V2_CONFIG.end_date) != "valid":
            record("readings_monotonic_and_endpoints", f"{mid} missing valid final reading on {DEFAULT_V2_CONFIG.end_date}")
        parsed_valid.sort(key=lambda pair: pair[0])
        for idx in range(len(parsed_valid) - 1):
            if parsed_valid[idx + 1][1] < parsed_valid[idx][1]:
                record("readings_monotonic_and_endpoints", f"{mid} decreasing reading")
        valid_readings_by_meter[mid] = parsed_valid

    parsed_tariffs_by_contract: dict[str, list[tuple[date, date, str, str]]] = {}
    for cid, ctr in contract_by_id.items():
        c_start = _parse_date(ctr.get("contract_start_date", ""))
        c_end = _parse_date(ctr.get("contract_end_date", ""))
        t_rows = tariffs_by_contract.get(cid, [])
        if not t_rows or c_start is None or c_end is None:
            record("tariffs_non_overlapping_and_covering", f"{cid} missing tariffs/dates")
            continue
        parsed_periods: list[tuple[date, date, str, str]] = []
        for t in t_rows:
            vf = _parse_date(t.get("valid_from", ""))
            vt = _parse_date(t.get("valid_to", ""))
            if vf is None or vt is None or vf >= vt:
                record("tariffs_non_overlapping_and_covering", f"{cid} invalid tariff dates")
            else:
                parsed_periods.append((vf, vt, t.get("fixed_part_rub_per_month", ""), t.get("variable_tariff_rub_per_gcal", "")))
        parsed_periods.sort(key=lambda item: item[0])
        if not parsed_periods or parsed_periods[0][0] != c_start or parsed_periods[-1][1] != c_end:
            record("tariffs_non_overlapping_and_covering", f"{cid} tariffs do not cover [{c_start}, {c_end})")
        for idx in range(len(parsed_periods) - 1):
            if parsed_periods[idx][1] != parsed_periods[idx + 1][0]:
                record("tariffs_non_overlapping_and_covering", f"{cid} tariff gap/overlap")
        parsed_tariffs_by_contract[cid] = parsed_periods

    interval_weather_cache = {}
    for mid in meter_by_id:
        m_intervals = sorted(intervals_by_meter.get(mid, []), key=lambda r: r.get("start_date", ""))
        expected_pairs = valid_readings_by_meter.get(mid, [])
        if len(expected_pairs) >= 2 and len(m_intervals) != len(expected_pairs) - 1:
            record("heat_intervals_reconstruction_and_rules", f"{mid} interval count mismatch")
        for idx, row in enumerate(m_intervals):
            iid = row.get("interval_id", "")
            s_date = _parse_date(row.get("start_date", ""))
            e_date = _parse_date(row.get("end_date", ""))
            if s_date is None or e_date is None or s_date >= e_date:
                record("heat_intervals_reconstruction_and_rules", f"{iid} invalid interval dates")
                continue
            dur = (e_date - s_date).days
            if row.get("duration_days") != str(dur):
                record("heat_intervals_reconstruction_and_rules", f"{iid} duration_days mismatch")
            weather_key = (row.get("location_id"), s_date, e_date)
            if weather_key not in interval_weather_cache:
                temperature_sum = Decimal(0)
                hdd_sum = Decimal(0)
                complete_weather = True
                for offset in range(dur):
                    day_weather = weather_by_key.get((weather_key[0], s_date + timedelta(days=offset)), {})
                    temperature = _parse_decimal(day_weather.get("t_mean_c", ""))
                    daily_hdd = _parse_decimal(day_weather.get("hdd_18", ""))
                    if temperature is None or daily_hdd is None:
                        complete_weather = False
                        break
                    temperature_sum += temperature
                    hdd_sum += daily_hdd
                interval_weather_cache[weather_key] = (
                    (_quantize(temperature_sum / dur, 2), _quantize(hdd_sum, 1))
                    if complete_weather else None
                )
            expected_weather = interval_weather_cache[weather_key]
            if expected_weather is None or (
                _parse_decimal(row.get("avg_temp_c", "")),
                _parse_decimal(row.get("hdd_18", "")),
            ) != expected_weather:
                record("heat_intervals_reconstruction_and_rules", f"{iid} weather aggregate mismatch or missing daily weather")
            expected_months = count_calendar_months(s_date, e_date)
            if row.get("months_spanned") != str(expected_months):
                record("heat_intervals_reconstruction_and_rules", f"{iid} months_spanned mismatch")
            if idx < len(expected_pairs) - 1:
                exp_s, exp_sv = expected_pairs[idx]
                exp_e, exp_ev = expected_pairs[idx + 1]
                if s_date != exp_s or e_date != exp_e or _parse_decimal(row.get("start_reading_gcal", "")) != exp_sv or _parse_decimal(row.get("end_reading_gcal", "")) != exp_ev:
                    record("heat_intervals_reconstruction_and_rules", f"{iid} mismatch with readings.csv")
            bid = row.get("branch_id", "")
            if bid in branch_by_id and row.get("heated_area_m2", "") != branch_by_id[bid].get("heated_area_m2", ""):
                record("heat_intervals_reconstruction_and_rules", f"{iid} heated_area_m2 mismatch")
            s_r = _parse_decimal(row.get("start_reading_gcal", ""))
            e_r = _parse_decimal(row.get("end_reading_gcal", ""))
            cons = _parse_decimal(row.get("consumption_gcal", ""))
            if s_r is not None and e_r is not None and cons is not None and _quantize(e_r - s_r, 3) != _quantize(cons, 3):
                record("heat_intervals_reconstruction_and_rules", f"{iid} consumption_gcal != end - start")
            boundary = row.get("accounting_boundary", "")
            if boundary == "whole_building_shared":
                if row.get("is_individual_comparable") != SYNTHETIC_FALSE_TOKEN or row.get("branch_attributed_gcal") != "":
                    record("heat_intervals_reconstruction_and_rules", f"{iid} shared meter marked comparable")
            elif boundary == "branch_individual":
                if row.get("is_individual_comparable") != SYNTHETIC_TRUE_TOKEN or row.get("branch_attributed_gcal") != row.get("consumption_gcal"):
                    record("heat_intervals_reconstruction_and_rules", f"{iid} individual meter rules violated")
            if row.get("cost_status") not in VALID_COST_STATUSES:
                record("heat_intervals_reconstruction_and_rules", f"{iid} invalid cost_status")
            contract = contract_by_id.get(row.get("contract_id", ""), {})
            source_tariffs = tariffs_by_contract.get(row.get("contract_id", ""), [])
            periods = []
            for tariff in source_tariffs:
                valid_from = _parse_date(tariff.get("valid_from", ""))
                valid_to = _parse_date(tariff.get("valid_to", ""))
                if valid_from is not None and valid_to is not None and valid_from < valid_to:
                    periods.append(TariffPeriod(
                        tariff["tariff_id"], tariff["contract_id"], valid_from, valid_to,
                        tariff["fixed_part_rub_per_month"], tariff["variable_tariff_rub_per_gcal"],
                    ))
            if cons is not None and contract and periods:
                try:
                    expected_cost, expected_status, _ = calculate_interval_cost(
                        s_date, e_date, expected_months, cons,
                        meter_by_id[mid].get("accounting_boundary", ""),
                        contract.get("payment_scheme", ""), periods, DEFAULT_V2_CONFIG,
                    )
                    if (row.get("cost_rub"), row.get("cost_status")) != (expected_cost, expected_status):
                        record("heat_intervals_reconstruction_and_rules", f"{iid} tariff calculation mismatch")
                except (InvalidOperation, ValueError, ZeroDivisionError):
                    record("heat_intervals_reconstruction_and_rules", f"{iid} invalid tariff calculation inputs")

    eval_dir = input_dir / "evaluation"
    if eval_dir.is_dir():
        for req_eval in ("branches_full_truth.csv", "admissible_universe.csv", "missing_readings_truth.csv", "scenarios_truth.json"):
            if not (eval_dir / req_eval).is_file():
                record("evaluation_consistency", f"Missing evaluation/{req_eval}")
        if (eval_dir / "admissible_universe.csv").is_file():
            _, adm_rows = _read_csv_rows(eval_dir / "admissible_universe.csv")
            if not adm_rows:
                record("evaluation_consistency", "admissible_universe.csv is empty")
        if (eval_dir / "scenarios_truth.json").is_file():
            try:
                sc_data = json.loads((eval_dir / "scenarios_truth.json").read_text(encoding="utf-8"))
                for key in ("scenario_1_cold_snap", "scenario_2_thaw_overheating", "scenario_3_tariff_hike", "scenario_4_missed_reading", "paired_physics_checks"):
                    if key not in sc_data:
                        record("evaluation_consistency", f"scenarios_truth.json missing {key}")
            except json.JSONDecodeError:
                record("evaluation_consistency", "Invalid scenarios_truth.json")

    admissible_forecast_intervals = sum(
        1 for r in heat_intervals if r.get("is_individual_comparable") == SYNTHETIC_TRUE_TOKEN and r.get("meter_scope") == "heating_only"
    )
    admissible_branches = sum(
        1
        for bid, row in branch_by_id.items()
        if bid in meter_by_branch
        and meter_by_branch[bid].get("accounting_boundary") == "branch_individual"
        and meter_by_branch[bid].get("meter_scope") == "heating_only"
    )
    metrics = {
        "total_branches": len(branches),
        "warehouse_branches": warehouse_count,
        "new_branches_no_history": new_branch_count,
        "admissible_branches": admissible_branches,
        "admissible_forecast_intervals": admissible_forecast_intervals,
        "rooms_count": len(rooms),
        "boilers_count": len(boilers),
        "heating_seasons_count": len(heating_seasons),
        "cross_2024_intervals": sum(1 for r in heat_intervals if r.get("start_date", "") < "2024-01-01" < r.get("end_date", "")),
        "cross_2025_intervals": sum(1 for r in heat_intervals if r.get("start_date", "") < "2025-01-01" < r.get("end_date", "")),
    }

    return ValidationV2Report(
        input_dir=str(input_dir),
        rule_violations=violations,
        violation_samples=samples,
        table_row_counts=row_counts,
        metrics=metrics,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate energy_v2 synthetic dataset")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--allow-custom-scale", action="store_true")
    args = parser.parse_args()
    report = validate_dataset_v2(args.input, allow_custom_scale=args.allow_custom_scale)
    print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    print(f"Status: {'PASS' if report.passed else 'FAIL'}")
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
