import argparse
import csv
from dataclasses import replace
from datetime import date
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import random
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from tools.energy_dataset.geography import LOCATIONS_CATALOG, REGIONS
from tools.energy_dataset.physics import (
    MeterRecord,
)
from tools.energy_dataset_v2.config import (
    DEFAULT_V2_CONFIG,
    DatasetV2Config,
    SYNTHETIC_FALSE_TOKEN,
    SYNTHETIC_TRUE_TOKEN,
    V2_PUBLIC_TABLE_SCHEMAS,
)
from tools.energy_dataset_v2.docs_writer import (
    write_assumptions_v2,
    write_data_dictionary_v2,
    write_validation_report_v2,
)
from tools.energy_dataset_v2.physics import (
    BranchPassportV2,
    RoomRecordV2,
    WeatherDayV2,
    build_contracts_and_tariffs_v2,
    build_heat_intervals_v2,
    build_operation_months_v2,
    build_readings_with_missing_gaps_v2,
    compute_branch_telemetry_v2,
    compute_daily_heat_and_temps,
    generate_full_passports_v2,
    generate_weather_and_seasons_v2,
)
from tools.energy_dataset_v2.validate import ValidationV2Report, validate_dataset_v2


def _write_csv(path: Path, headers: tuple[str, ...] | list[str], rows: list[list[object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(headers)
        writer.writerows(rows)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def _select_scenarios_v2(
    passports: list[BranchPassportV2],
    config: DatasetV2Config,
) -> dict[str, object]:
    base_candidates = [
        b
        for b in passports
        if b.active_from == config.start_date
        and b.has_meter
        and b.accounting_boundary == "branch_individual"
        and b.meter_scope == "heating_only"
        and b.payment_scheme in ("gcal_metered", "two_part_gcal")
    ]
    if not base_candidates:
        base_candidates = [b for b in passports if b.has_meter]

    by_loc: dict[str, list[BranchPassportV2]] = {}
    for b in base_candidates:
        by_loc.setdefault(b.location_id, []).append(b)

    rich_locs = [
        loc_id
        for loc_id, items in sorted(by_loc.items())
        if len(items) >= config.min_branches_per_location
    ]
    if not rich_locs:
        rich_locs = sorted(by_loc.keys())

    used_branches: set[str] = set()
    used_locs: set[str] = set()

    def pick_branch(prefer_two_part: bool = False) -> BranchPassportV2:
        for loc_id in rich_locs:
            if loc_id in used_locs and len(rich_locs) > len(used_locs):
                continue
            pool = [b for b in by_loc[loc_id] if b.branch_id not in used_branches]
            if prefer_two_part:
                tp = [b for b in pool if b.payment_scheme == "two_part_gcal"]
                if tp:
                    pool = tp
            if pool:
                chosen = pool[0]
                used_branches.add(chosen.branch_id)
                used_locs.add(loc_id)
                return chosen
        for b in base_candidates:
            if b.branch_id not in used_branches:
                used_branches.add(b.branch_id)
                return b
        return passports[0]

    cold_snap = pick_branch()
    thaw_overheat = pick_branch()
    tariff_hike = pick_branch(prefer_two_part=True)
    missed_reading = pick_branch()
    underheat = pick_branch()

    tariff_gap_ids: list[str] = []
    for b in base_candidates:
        if b.branch_id not in used_branches:
            tariff_gap_ids.append(b.branch_id)
            if len(tariff_gap_ids) >= 20:
                break

    closure_events: dict[tuple[str, str], int] = {}
    closed_branches: list[str] = []
    for b in passports:
        if b.branch_id in used_branches or b.branch_id in tariff_gap_ids:
            continue
        if b.active_from == config.start_date:
            closure_events[(b.branch_id, "2024-11")] = 0
            closed_branches.append(b.branch_id)
            if len(closed_branches) >= 6:
                break

    return {
        "cold_snap_branch": cold_snap,
        "thaw_overheat_branch": thaw_overheat,
        "tariff_hike_branch": tariff_hike,
        "missed_reading_branch": missed_reading,
        "underheat_branch": underheat,
        "tariff_gap_branch_ids": tuple(tariff_gap_ids),
        "closure_events": closure_events,
        "closed_branches": closed_branches,
        "by_loc": by_loc,
    }


def _evaluate_paired_physics_checks(
    cold_branch: BranchPassportV2,
    overheat_branch: BranchPassportV2,
    weather_map: dict[tuple[str, date], WeatherDayV2],
) -> dict[str, object]:
    cold_day_ref = weather_map[(cold_branch.location_id, date(2025, 1, 15))]
    mild_day = WeatherDayV2(
        location_id=cold_day_ref.location_id,
        date_value=cold_day_ref.date_value,
        t_mean_c=Decimal("2.0"),
        t_min_c=Decimal("-0.5"),
        t_max_c=Decimal("4.5"),
        hdd_18=Decimal("16.0"),
        heating_season_active=True,
        season_id=cold_day_ref.season_id,
    )
    frost_day = WeatherDayV2(
        location_id=cold_day_ref.location_id,
        date_value=cold_day_ref.date_value,
        t_mean_c=Decimal("-18.0"),
        t_min_c=Decimal("-22.0"),
        t_max_c=Decimal("-14.0"),
        hdd_18=Decimal("36.0"),
        heating_season_active=True,
        season_id=cold_day_ref.season_id,
    )
    q_mild, _, _, _, _ = compute_daily_heat_and_temps(cold_branch, mild_day, 20.0)
    q_frost, _, _, _, _ = compute_daily_heat_and_temps(cold_branch, frost_day, 20.0)

    q_door_low, _, t_door_low, _, _ = compute_daily_heat_and_temps(
        cold_branch, frost_day, 10.0, supply_cap_ratio=1.5
    )
    q_door_high, _, _, _, _ = compute_daily_heat_and_temps(
        cold_branch, frost_day, 95.0, supply_cap_ratio=1.5
    )
    fixed_cap_gcal = q_door_low * 0.92
    _, _, t_door_capped_low, _, _ = compute_daily_heat_and_temps(
        cold_branch, frost_day, 10.0, max_daily_supply_gcal=fixed_cap_gcal
    )
    _, _, t_door_capped_high, _, _ = compute_daily_heat_and_temps(
        cold_branch, frost_day, 95.0, max_daily_supply_gcal=fixed_cap_gcal
    )

    working_curtain_branch = replace(
        cold_branch,
        has_heat_curtain=SYNTHETIC_TRUE_TOKEN,
        curtain_operational=SYNTHETIC_TRUE_TOKEN,
        curtain_installed_power_kw=Decimal("12.00"),
    )
    broken_curtain_branch = replace(
        working_curtain_branch,
        curtain_operational=SYNTHETIC_FALSE_TOKEN,
    )
    q_curtain_on, _, _, _, _ = compute_daily_heat_and_temps(working_curtain_branch, frost_day, 75.0)
    q_curtain_off, _, _, _, _ = compute_daily_heat_and_temps(broken_curtain_branch, frost_day, 75.0)

    q_normal, _, t_work_normal, t_nonwork_normal, _ = compute_daily_heat_and_temps(
        overheat_branch, frost_day, 25.0
    )
    q_overheat, _, t_work_over, t_nonwork_over, _ = compute_daily_heat_and_temps(
        overheat_branch, frost_day, 25.0, overheat_multiplier=0.75
    )
    q_underheat, _, t_work_under, t_nonwork_under, _ = compute_daily_heat_and_temps(
        overheat_branch, frost_day, 25.0, supply_cap_ratio=0.55
    )

    return {
        "cold_snap_increases_heat": {
            "passed": q_frost > q_mild,
            "q_mild_gcal": round(q_mild, 6),
            "q_frost_gcal": round(q_frost, 6),
        },
        "winter_door_open_increase": {
            "passed": q_door_high > q_door_low and t_door_capped_high < t_door_capped_low and t_door_low > 0,
            "q_door_low_gcal": round(q_door_low, 6),
            "q_door_high_gcal": round(q_door_high, 6),
            "t_capped_low_c": round(t_door_capped_low, 2),
            "t_capped_high_c": round(t_door_capped_high, 2),
        },
        "curtain_working_vs_broken": {
            "passed": (
                q_curtain_off > q_curtain_on
                and working_curtain_branch.curtain_installed_power_kw == broken_curtain_branch.curtain_installed_power_kw
            ),
            "installed_power_kw": str(working_curtain_branch.curtain_installed_power_kw),
            "q_curtain_on_gcal": round(q_curtain_on, 6),
            "q_curtain_off_gcal": round(q_curtain_off, 6),
        },
        "overheat_and_underheat": {
            "passed": (
                q_overheat > q_normal > q_underheat
                and t_work_over > t_work_normal > t_work_under
                and t_nonwork_over > t_nonwork_normal > t_nonwork_under
            ),
            "q_underheat_gcal": round(q_underheat, 6),
            "q_normal_gcal": round(q_normal, 6),
            "q_overheat_gcal": round(q_overheat, 6),
            "target_temp_preserved_c": str(overheat_branch.target_indoor_temp_c),
            "t_work_under_c": round(t_work_under, 2),
            "t_work_normal_c": round(t_work_normal, 2),
            "t_work_over_c": round(t_work_over, 2),
        },
    }


def _pack_zip_deterministic(output_dir: Path, archive_path: Path) -> None:
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    fixed_dt = (2026, 4, 5, 0, 0, 0)
    files_to_pack: list[Path] = []
    for sub in ("public", "evaluation", "raw_import"):
        sub_dir = output_dir / sub
        if sub_dir.is_dir():
            for item in sorted(sub_dir.rglob("*")):
                if item.is_file():
                    files_to_pack.append(item)
    for root_doc in (
        "DATA_DICTIONARY.md",
        "ASSUMPTIONS.md",
        "VALIDATION_REPORT.md",
        "validation_report.json",
    ):
        doc_path = output_dir / root_doc
        if doc_path.is_file():
            files_to_pack.append(doc_path)

    with ZipFile(archive_path, "w", compression=ZIP_DEFLATED) as zf:
        for file_path in sorted(files_to_pack):
            rel_name = file_path.relative_to(output_dir).as_posix()
            info = ZipInfo(filename=rel_name, date_time=fixed_dt)
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, file_path.read_bytes())


def generate_dataset_v2(
    seed: int = 20260405,
    output_dir: Path | None = None,
    config: DatasetV2Config = DEFAULT_V2_CONFIG,
    archive_path: Path | None = None,
    write_manifest: bool = True,
) -> ValidationV2Report:
    if output_dir is None:
        output_dir = Path("data/synthetic/energy_v2")
    output_dir.mkdir(parents=True, exist_ok=True)

    rng = random.Random(seed)
    locations = LOCATIONS_CATALOG[: config.total_locations]
    locations_map = {loc.location_id: loc for loc in locations}

    passports, rooms, boilers = generate_full_passports_v2(
        locations, REGIONS, config, rng
    )
    passports_by_id = {b.branch_id: b for b in passports}
    rooms_by_branch: dict[str, list[RoomRecordV2]] = {}
    for rm in rooms:
        rooms_by_branch.setdefault(rm.branch_id, []).append(rm)

    scenario_plan = _select_scenarios_v2(passports, config)
    cold_branch: BranchPassportV2 = scenario_plan["cold_snap_branch"]
    thaw_branch: BranchPassportV2 = scenario_plan["thaw_overheat_branch"]
    tariff_hike_branch: BranchPassportV2 = scenario_plan["tariff_hike_branch"]
    missed_reading_branch: BranchPassportV2 = scenario_plan["missed_reading_branch"]
    underheat_branch: BranchPassportV2 = scenario_plan["underheat_branch"]
    tariff_gap_branch_ids: tuple[str, ...] = scenario_plan["tariff_gap_branch_ids"]
    closure_events: dict[tuple[str, str], int] = scenario_plan["closure_events"]
    by_loc: dict[str, list[BranchPassportV2]] = scenario_plan["by_loc"]

    daily_adjustments: dict[tuple[str, date], float] = {}
    for offset in range(16):
        d_val = date(2025, 2, 7 + offset)
        daily_adjustments[(cold_branch.location_id, d_val)] = -11.5
    for offset in range(20):
        d_val = date(2025, 3, 7 + offset)
        daily_adjustments[(thaw_branch.location_id, d_val)] = 10.5

    weather_map, heating_seasons = generate_weather_and_seasons_v2(
        locations, config, rng, daily_adjustments=daily_adjustments
    )
    op_months = build_operation_months_v2(
        passports, config, rng, closure_events=closure_events
    )
    op_by_branch_month = {(op.branch_id, op.month): op for op in op_months}

    overheating_events = {(thaw_branch.branch_id, date(2025, 3, 1)): 0.85}
    underheating_events = {(underheat_branch.branch_id, date(2025, 1, 1)): 0.65}

    monthly_consumption: dict[str, dict[date, Decimal]] = {}
    counterfactual_monthly: dict[str, dict[date, Decimal]] = {}
    room_temps_all = []

    for branch in passports:
        actual_m, cf_m, branch_room_temps = compute_branch_telemetry_v2(
            branch,
            rooms_by_branch,
            weather_map,
            op_by_branch_month,
            config,
            rng,
            overheating_events=overheating_events,
            underheating_events=underheating_events,
        )
        monthly_consumption[branch.branch_id] = actual_m
        counterfactual_monthly[branch.branch_id] = cf_m
        room_temps_all.extend(branch_room_temps)

    meters: list[MeterRecord] = []
    meter_counter = 1
    for branch in passports:
        if not branch.has_meter:
            continue
        meters.append(
            MeterRecord(
                meter_id=f"MTR-{meter_counter:04d}",
                branch_id=branch.branch_id,
                accounting_boundary=branch.accounting_boundary,
                meter_scope=branch.meter_scope,
                unit="Gcal",
                installed_before_2023=(
                    SYNTHETIC_TRUE_TOKEN
                    if branch.active_from == config.start_date
                    else SYNTHETIC_FALSE_TOKEN
                ),
            )
        )
        meter_counter += 1
    meters_by_branch = {m.branch_id: m for m in meters}

    custom_hikes = {tariff_hike_branch.branch_id: (date(2025, 7, 1), 1.45)}
    contracts, tariffs = build_contracts_and_tariffs_v2(
        passports, locations_map, config, rng, custom_hike_contracts=custom_hikes
    )
    contracts_by_branch = {c.branch_id: c for c in contracts}
    tariffs_by_contract: dict[str, list] = {}
    for t in tariffs:
        tariffs_by_contract.setdefault(t.contract_id, []).append(t)
    tariffs_by_branch = {
        b_id: tariffs_by_contract[ctr.contract_id]
        for b_id, ctr in contracts_by_branch.items()
    }

    protected_ids = frozenset(
        {
            cold_branch.branch_id,
            thaw_branch.branch_id,
            tariff_hike_branch.branch_id,
            missed_reading_branch.branch_id,
            underheat_branch.branch_id,
        }
    )
    readings_by_meter, missing_truth_rows = build_readings_with_missing_gaps_v2(
        meters,
        monthly_consumption,
        passports_by_id,
        tariffs_by_branch,
        protected_ids,
        missed_reading_branch.branch_id,
        tariff_gap_branch_ids,
        config,
        rng,
    )
    heat_intervals = build_heat_intervals_v2(
        meters,
        readings_by_meter,
        passports_by_id,
        contracts_by_branch,
        tariffs_by_contract,
        weather_map,
        config,
    )

    public_dir = output_dir / "public"
    eval_dir = output_dir / "evaluation"
    raw_dir = output_dir / "raw_import"

    _write_csv(
        public_dir / "locations.csv",
        V2_PUBLIC_TABLE_SCHEMAS["locations.csv"],
        [
            [
                loc.location_id,
                loc.region_code,
                REGIONS[loc.region_code].region_name,
                REGIONS[loc.region_code].federal_district,
                loc.settlement_name,
                loc.settlement_type,
                loc.climate_profile,
                f"{loc.latitude:.4f}",
                f"{loc.longitude:.4f}",
                f"{loc.annual_mean_temp_c:.1f}",
                f"{loc.annual_temp_amp_c:.1f}",
                config.coord_precision_label,
                SYNTHETIC_TRUE_TOKEN,
            ]
            for loc in locations
        ],
    )

    _write_csv(
        public_dir / "branches.csv",
        V2_PUBLIC_TABLE_SCHEMAS["branches.csv"],
        [
            [
                b.branch_id,
                b.filial_id,
                b.filial_name,
                b.location_id,
                b.synthetic_address,
                b.active_from.isoformat(),
                b.object_type,
                b.placement_type,
                b.building_archetype,
                f"{b.total_area_m2:.1f}",
                f"{b.heated_area_m2:.1f}",
                f"{b.avg_ceiling_height_m:.2f}",
                f"{b.total_volume_m3:.2f}",
                f"{b.heated_volume_m3:.2f}",
                str(b.building_floors),
                b.branch_on_top_floor,
                str(b.build_year),
                b.has_major_overhaul,
                b.last_overhaul_year,
                f"{b.cooled_area_m2:.1f}",
                b.wall_material,
                b.insulation_level,
                b.insulation_material,
                b.window_type,
                b.adjacent_heated_spaces,
                f"{b.facade_area_m2:.1f}",
                f"{b.facade_glazing_ratio:.3f}",
                b.door_airtightness,
                b.window_airtightness,
                b.roof_in_thermal_envelope,
                b.roof_material,
                b.roof_insulated,
                b.floor_material,
                b.floor_insulated,
                b.thermal_bridges_level,
                b.has_vestibule,
                b.vestibule_state,
                b.vestibule_heated,
                str(b.gate_count),
                f"{b.gate_total_area_m2:.2f}",
                str(b.exterior_door_count),
                f"{b.exterior_door_total_area_m2:.2f}",
                b.gates_included_in_door_minutes,
                b.has_heat_curtain,
                b.curtain_operational,
                f"{b.curtain_installed_power_kw:.2f}",
                b.heating_type,
                b.weather_automation,
                b.weekly_schedule,
                b.fuel_type,
                str(b.boiler_count),
                f"{b.boiler_total_power_kw:.2f}",
                str(b.heater_units_count),
                b.dominant_emitter_type,
                b.zonal_control_capable,
                b.hydraulic_balancing_present,
                b.pipe_insulation_state,
                f"{b.target_indoor_temp_c:.1f}",
                SYNTHETIC_TRUE_TOKEN,
            ]
            for b in passports
        ],
    )

    _write_csv(
        public_dir / "rooms.csv",
        V2_PUBLIC_TABLE_SCHEMAS["rooms.csv"],
        [
            [
                rm.room_id,
                rm.branch_id,
                rm.room_purpose,
                f"{rm.area_m2:.1f}",
                f"{rm.height_m:.2f}",
                rm.is_double_height,
                f"{rm.heated_share:.3f}",
                rm.emitter_type,
                str(rm.emitter_count),
                SYNTHETIC_TRUE_TOKEN,
            ]
            for rm in rooms
        ],
    )

    _write_csv(
        public_dir / "boilers.csv",
        V2_PUBLIC_TABLE_SCHEMAS["boilers.csv"],
        [
            [
                bl.boiler_id,
                bl.branch_id,
                bl.boiler_type,
                f"{bl.rated_power_kw:.2f}",
                f"{bl.efficiency_pct:.1f}",
                SYNTHETIC_TRUE_TOKEN,
            ]
            for bl in boilers
        ],
    )

    weather_rows: list[list[object]] = []
    for loc in locations:
        cur_date = config.start_date
        while cur_date < config.end_date:
            wd = weather_map[(loc.location_id, cur_date)]
            weather_rows.append(
                [
                    wd.location_id,
                    wd.date_value.isoformat(),
                    f"{wd.t_mean_c:.1f}",
                    f"{wd.t_min_c:.1f}",
                    f"{wd.t_max_c:.1f}",
                    f"{wd.hdd_18:.1f}",
                    SYNTHETIC_TRUE_TOKEN if wd.heating_season_active else SYNTHETIC_FALSE_TOKEN,
                    wd.season_id,
                    SYNTHETIC_TRUE_TOKEN,
                ]
            )
            cur_date = date.fromordinal(cur_date.toordinal() + 1)
    _write_csv(public_dir / "weather_daily.csv", V2_PUBLIC_TABLE_SCHEMAS["weather_daily.csv"], weather_rows)

    _write_csv(
        public_dir / "heating_seasons.csv",
        V2_PUBLIC_TABLE_SCHEMAS["heating_seasons.csv"],
        [
            [
                hs.season_id,
                hs.location_id,
                hs.season_start_date,
                hs.season_end_date,
                hs.season_duration_days,
                SYNTHETIC_TRUE_TOKEN,
            ]
            for hs in heating_seasons
        ],
    )

    _write_csv(
        public_dir / "meters.csv",
        V2_PUBLIC_TABLE_SCHEMAS["meters.csv"],
        [
            [
                m.meter_id,
                m.branch_id,
                m.accounting_boundary,
                m.meter_scope,
                m.unit,
                m.installed_before_2023,
                SYNTHETIC_TRUE_TOKEN,
            ]
            for m in meters
        ],
    )

    _write_csv(
        public_dir / "readings.csv",
        V2_PUBLIC_TABLE_SCHEMAS["readings.csv"],
        [
            [
                r.reading_id,
                r.meter_id,
                r.reading_date.isoformat(),
                r.published_reading_gcal,
                r.reading_status,
                SYNTHETIC_TRUE_TOKEN,
            ]
            for m in meters
            for r in readings_by_meter[m.meter_id]
        ],
    )

    _write_csv(
        public_dir / "contracts.csv",
        V2_PUBLIC_TABLE_SCHEMAS["contracts.csv"],
        [
            [
                c.contract_id,
                c.branch_id,
                c.payment_scheme,
                c.billing_unit,
                c.contract_start_date.isoformat(),
                c.contract_end_date.isoformat(),
                SYNTHETIC_TRUE_TOKEN,
            ]
            for c in contracts
        ],
    )

    _write_csv(
        public_dir / "tariffs.csv",
        V2_PUBLIC_TABLE_SCHEMAS["tariffs.csv"],
        [
            [
                t.tariff_id,
                t.contract_id,
                t.valid_from.isoformat(),
                t.valid_to.isoformat(),
                t.fixed_part_rub_per_month,
                t.variable_tariff_rub_per_gcal,
                SYNTHETIC_TRUE_TOKEN,
            ]
            for t in tariffs
        ],
    )

    _write_csv(
        public_dir / "heat_intervals.csv",
        V2_PUBLIC_TABLE_SCHEMAS["heat_intervals.csv"],
        [
            [
                hi.interval_id,
                hi.meter_id,
                hi.branch_id,
                hi.location_id,
                hi.contract_id,
                hi.start_date.isoformat(),
                hi.end_date.isoformat(),
                str(hi.duration_days),
                str(hi.months_spanned),
                hi.accounting_boundary,
                hi.meter_scope,
                hi.is_individual_comparable,
                hi.heated_area_m2,
                f"{hi.avg_temp_c:.2f}",
                f"{hi.hdd_18:.1f}",
                f"{hi.start_reading_gcal:.3f}",
                f"{hi.end_reading_gcal:.3f}",
                f"{hi.consumption_gcal:.3f}",
                hi.branch_attributed_gcal,
                hi.payment_scheme,
                hi.cost_rub,
                hi.cost_status,
                hi.cost_uncertainty_note,
                SYNTHETIC_TRUE_TOKEN,
            ]
            for hi in heat_intervals
        ],
    )

    _write_csv(
        public_dir / "heat_operation_hours.csv",
        V2_PUBLIC_TABLE_SCHEMAS["heat_operation_hours.csv"],
        [
            [
                op.branch_id,
                op.month,
                str(op.operating_hours),
                f"{op.door_open_minutes_per_day:.1f}",
                SYNTHETIC_TRUE_TOKEN,
            ]
            for op in op_months
        ],
    )

    _write_csv(
        public_dir / "heat_room_temperatures.csv",
        V2_PUBLIC_TABLE_SCHEMAS["heat_room_temperatures.csv"],
        [
            [
                rt.temp_obs_id,
                rt.branch_id,
                rt.room_id,
                rt.month,
                f"{rt.target_indoor_temp_c:.1f}",
                f"{rt.actual_work_temp_c:.1f}",
                f"{rt.actual_nonwork_temp_c:.1f}",
                rt.measurement_kind,
                SYNTHETIC_TRUE_TOKEN,
            ]
            for rt in room_temps_all
        ],
    )

    _write_csv(
        eval_dir / "branches_full_truth.csv",
        [
            "branch_id",
            "location_id",
            "active_from",
            "object_type",
            "heating_type",
            "accounting_boundary",
            "meter_scope",
            "payment_scheme",
            "total_area_m2",
            "heated_area_m2",
            "avg_ceiling_height_m",
            "heated_volume_m3",
            "individual_efficiency_factor",
            "building_area_multiplier",
            "boiler_weighted_efficiency",
            "underheat_cap_factor",
            "initial_reading_gcal",
        ],
        [
            [
                b.branch_id,
                b.location_id,
                b.active_from.isoformat(),
                b.object_type,
                b.heating_type,
                b.accounting_boundary,
                b.meter_scope,
                b.payment_scheme,
                f"{b.total_area_m2:.1f}",
                f"{b.heated_area_m2:.1f}",
                f"{b.avg_ceiling_height_m:.2f}",
                f"{b.heated_volume_m3:.2f}",
                f"{b.individual_efficiency_factor:.6f}",
                f"{b.building_area_multiplier:.4f}",
                f"{b.boiler_weighted_efficiency:.4f}",
                f"{b.underheat_cap_factor:.4f}",
                f"{b.initial_reading_gcal:.3f}",
            ]
            for b in passports
        ],
    )

    admissible_rows: list[list[object]] = []
    for b in passports:
        if b.heating_type == "electric_only":
            reason = "electric_heating"
            adm_fc = SYNTHETIC_FALSE_TOKEN
            adm_pm = SYNTHETIC_FALSE_TOKEN
        elif not b.has_meter:
            reason = "no_heat_meter"
            adm_fc = SYNTHETIC_FALSE_TOKEN
            adm_pm = SYNTHETIC_FALSE_TOKEN
        elif b.accounting_boundary == "whole_building_shared":
            reason = "shared_meter"
            adm_fc = SYNTHETIC_FALSE_TOKEN
            adm_pm = SYNTHETIC_FALSE_TOKEN
        elif b.meter_scope == "heat_and_dhw":
            reason = "heat_and_dhw"
            adm_fc = SYNTHETIC_FALSE_TOKEN
            adm_pm = SYNTHETIC_FALSE_TOKEN
        else:
            reason = ""
            adm_fc = SYNTHETIC_TRUE_TOKEN
            adm_pm = SYNTHETIC_TRUE_TOKEN
        admissible_rows.append(
            [
                b.branch_id,
                b.location_id,
                b.object_type,
                b.active_from.isoformat(),
                b.accounting_boundary,
                b.meter_scope,
                b.heating_type,
                b.payment_scheme,
                adm_fc,
                adm_pm,
                reason,
            ]
        )

    _write_csv(
        eval_dir / "admissible_universe.csv",
        [
            "branch_id",
            "location_id",
            "object_type",
            "active_from",
            "accounting_boundary",
            "meter_scope",
            "heating_type",
            "payment_scheme",
            "is_admissible_forecast",
            "is_admissible_peer_month",
            "exclusion_reason",
        ],
        admissible_rows,
    )

    _write_csv(
        eval_dir / "missing_readings_truth.csv",
        [
            "reading_id",
            "meter_id",
            "branch_id",
            "reading_date",
            "true_reading_gcal",
            "prev_month_true_gcal",
            "next_month_true_gcal",
            "scenario_role",
        ],
        [
            [
                row["reading_id"],
                row["meter_id"],
                row["branch_id"],
                row["reading_date"],
                row["true_reading_gcal"],
                row["prev_month_true_gcal"],
                row["next_month_true_gcal"],
                row["scenario_role"],
            ]
            for row in missing_truth_rows
        ],
    )

    _write_csv(
        eval_dir / "monthly_heat_truth.csv",
        ["branch_id", "month", "delivered_gcal", "counterfactual_gcal", "overheat_label", "underheat_label", "is_synthetic"],
        [
            [bid, month.strftime("%Y-%m"), f"{actual:.3f}", f"{counterfactual_monthly[bid][month]:.3f}",
             str(actual > counterfactual_monthly[bid][month] * Decimal("1.20")).lower(),
             str(actual < counterfactual_monthly[bid][month] * Decimal("0.90")).lower(), "true"]
            for bid, months in monthly_consumption.items()
            for month, actual in sorted(months.items())
        ],
    )

    paired_checks = _evaluate_paired_physics_checks(
        cold_branch, thaw_branch, weather_map
    )

    intervals_by_branch_start = {(hi.branch_id, hi.start_date): hi for hi in heat_intervals}
    sc1_feb24 = intervals_by_branch_start.get((cold_branch.branch_id, date(2024, 2, 1)))
    sc1_feb25 = intervals_by_branch_start.get((cold_branch.branch_id, date(2025, 2, 1)))
    sc2_mar25 = intervals_by_branch_start.get((thaw_branch.branch_id, date(2025, 3, 1)))
    sc4_jan25 = intervals_by_branch_start.get((missed_reading_branch.branch_id, date(2025, 1, 1)))

    scenarios_truth = {
        "scenario_1_cold_snap": {
            "branch_id": cold_branch.branch_id,
            "location_id": cold_branch.location_id,
            "meter_id": meters_by_branch[cold_branch.branch_id].meter_id if cold_branch.branch_id in meters_by_branch else "",
            "peer_branch_ids": [b.branch_id for b in by_loc.get(cold_branch.location_id, []) if b.branch_id != cold_branch.branch_id][:4],
            "feb_2024_gcal": f"{sc1_feb24.consumption_gcal:.3f}" if sc1_feb24 else "",
            "feb_2025_gcal": f"{sc1_feb25.consumption_gcal:.3f}" if sc1_feb25 else "",
        },
        "scenario_2_thaw_overheating": {
            "branch_id": thaw_branch.branch_id,
            "location_id": thaw_branch.location_id,
            "mar_2025_actual_gcal": f"{sc2_mar25.consumption_gcal:.3f}" if sc2_mar25 else "",
            "mar_2025_counterfactual_gcal": f"{counterfactual_monthly[thaw_branch.branch_id].get(date(2025, 3, 1), Decimal('0')):.3f}",
        },
        "scenario_3_tariff_hike": {
            "branch_id": tariff_hike_branch.branch_id,
            "location_id": tariff_hike_branch.location_id,
            "hike_date": "2025-07-01",
            "multiplier": 1.45,
        },
        "scenario_4_missed_reading": {
            "branch_id": missed_reading_branch.branch_id,
            "location_id": missed_reading_branch.location_id,
            "combined_interval_id": sc4_jan25.interval_id if sc4_jan25 else "",
            "combined_duration_days": sc4_jan25.duration_days if sc4_jan25 else 0,
        },
        "scenario_5_underheating": {
            "branch_id": underheat_branch.branch_id,
            "location_id": underheat_branch.location_id,
            "target_indoor_temp_c": str(underheat_branch.target_indoor_temp_c),
        },
        "closed_branch_ids": scenario_plan["closed_branches"],
        "tariff_gap_branch_ids": list(tariff_gap_branch_ids),
        "paired_physics_checks": paired_checks,
    }
    (eval_dir / "scenarios_truth.json").write_text(
        json.dumps(scenarios_truth, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    _write_csv(
        raw_dir / "raw_branches_manifest.csv",
        ["branch_id", "location_id", "active_from", "object_type", "heating_type", "dataset_version"],
        [
            [b.branch_id, b.location_id, b.active_from.isoformat(), b.object_type, b.heating_type, "energy_v2"]
            for b in passports[:25]
        ],
    )

    write_data_dictionary_v2(output_dir, config)
    write_assumptions_v2(output_dir, config, scenarios_truth)

    allow_custom_scale = (
        config.total_branches != DEFAULT_V2_CONFIG.total_branches
        or config.total_locations != DEFAULT_V2_CONFIG.total_locations
    )
    report = validate_dataset_v2(output_dir, allow_custom_scale=allow_custom_scale)
    write_validation_report_v2(output_dir, report, seed, paired_checks)

    resolved_archive = archive_path or (output_dir / "heat-operations-v2.zip")
    _pack_zip_deterministic(output_dir, resolved_archive)
    archive_sha256 = _sha256_file(resolved_archive)

    public_hashes = {
        file_path.name: {
            "rows": max(0, len(file_path.read_text(encoding="utf-8").splitlines()) - 1),
            "sha256": _sha256_file(file_path),
            "bytes": file_path.stat().st_size,
        }
        for file_path in sorted(public_dir.glob("*.csv"))
    }
    manifest_payload = {
        "dataset_version": "energy_v2",
        "seed": seed,
        "archive_filename": resolved_archive.name,
        "archive_sha256": archive_sha256,
        "archive_bytes": resolved_archive.stat().st_size,
        "validation_passed": report.passed,
        "total_violations": report.total_violations,
        "metrics": report.metrics,
        "paired_physics_checks_passed": all(
            bool(item.get("passed")) for item in paired_checks.values()
        ),
        "paired_physics_checks": paired_checks,
        "public_tables": public_hashes,
    }
    if write_manifest:
        write_validation_report_v2(output_dir, report, seed, paired_checks, manifest_payload)
        _pack_zip_deterministic(output_dir, resolved_archive)
        manifest_payload["archive_sha256"] = _sha256_file(resolved_archive)
        manifest_payload["archive_bytes"] = resolved_archive.stat().st_size
        (output_dir / "manifest.json").write_text(
            json.dumps(manifest_payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate synthetic PostCode energy_v2 dataset.")
    parser.add_argument("--seed", type=int, default=20260405)
    parser.add_argument("--output", type=Path, default=Path("data/synthetic/energy_v2"))
    parser.add_argument("--archive", type=Path, default=None)
    parser.add_argument("--total-branches", type=int, default=DEFAULT_V2_CONFIG.total_branches)
    parser.add_argument("--total-locations", type=int, default=DEFAULT_V2_CONFIG.total_locations)
    args = parser.parse_args(argv)

    cfg = replace(
        DEFAULT_V2_CONFIG,
        total_branches=args.total_branches,
        total_locations=args.total_locations,
    )
    report = generate_dataset_v2(
        seed=args.seed,
        output_dir=args.output,
        config=cfg,
        archive_path=args.archive,
    )
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    print(f"Status: {'PASS' if report.passed else 'FAIL'}")
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
