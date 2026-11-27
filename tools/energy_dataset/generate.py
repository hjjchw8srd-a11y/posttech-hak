import argparse
import csv
from dataclasses import replace
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import random
import sys

from tools.energy_dataset.config import (
    DEFAULT_CONFIG,
    DEMO_PASSPORT_COMPLETENESS,
    DatasetConfig,
    PUBLIC_TABLE_SCHEMAS,
    SYNTHETIC_TRUE_TOKEN,
)
from tools.energy_dataset.docs_writer import (
    build_manual_verification_example,
    write_assumptions,
    write_data_dictionary,
    write_validation_report,
)
from tools.energy_dataset.geography import LOCATIONS_CATALOG, REGIONS
from tools.energy_dataset.physics import (
    BranchFullPassport,
    ContractRecord,
    MeterRecord,
    TariffPeriod,
    build_contracts_and_tariffs,
    build_heat_intervals,
    compute_branch_monthly_consumption,
    generate_full_passports,
    generate_weather_series,
    iter_dates,
    quantize_decimal,
)
from tools.energy_dataset.raw_import_demo import write_raw_import_demo
from tools.energy_dataset.operations import add_operations
from tools.energy_dataset.scenarios import (
    build_readings_with_missing_gaps,
    build_scenario_weather_adjustments,
    create_observable_branches_and_knn_truth,
    prepare_scenarios,
)
from tools.energy_dataset.validate import ValidationReport, format_validation_summary, validate_dataset


def _write_csv(
    path: Path,
    headers: tuple[str, ...] | list[str],
    rows: list[dict[str, str]] | list[list[str]],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(headers)
        for row in rows:
            if isinstance(row, dict):
                writer.writerow([row[col] for col in headers])
            else:
                writer.writerow(row)


def generate_dataset(
    seed: int,
    output_dir: Path,
    config: DatasetConfig = DEFAULT_CONFIG,
    *,
    heat_operations: bool = False,
) -> ValidationReport:
    rng = random.Random(seed)
    locations_map = {loc.location_id: loc for loc in LOCATIONS_CATALOG}

    raw_passports = generate_full_passports(LOCATIONS_CATALOG, REGIONS, config, rng)
    passports, plan = prepare_scenarios(raw_passports, LOCATIONS_CATALOG, config, rng)
    passports_by_id: dict[str, BranchFullPassport] = {p.branch_id: p for p in passports}

    weather_adjustments, match_nov_locs = build_scenario_weather_adjustments(plan)
    weather_map = generate_weather_series(
        LOCATIONS_CATALOG,
        config,
        rng,
        daily_adjustments=weather_adjustments,
        match_nov_2025_to_2024_locs=match_nov_locs,
    )

    overheating_events = {
        (plan.thaw_branch_id, date(2025, 3, 1)): 0.85,
    }

    actual_monthly: dict[str, dict[date, Decimal]] = {}
    counterfactual_monthly: dict[str, dict[date, Decimal]] = {}
    meters: list[MeterRecord] = []
    meter_counter = 1
    for p in passports:
        if p.has_meter:
            meters.append(
                MeterRecord(
                    meter_id=f"MTR-{meter_counter:04d}",
                    branch_id=p.branch_id,
                    accounting_boundary=p.accounting_boundary,
                    meter_scope=p.meter_scope,
                    unit="Gcal",
                    installed_before_2023=SYNTHETIC_TRUE_TOKEN,
                )
            )
            meter_counter += 1
            act, cf = compute_branch_monthly_consumption(
                p, weather_map, config, rng, overheating_events=overheating_events
            )
            actual_monthly[p.branch_id] = act
            counterfactual_monthly[p.branch_id] = cf

    if plan.thaw_branch_id in actual_monthly:
        mar_2025 = date(2025, 3, 1)
        cf_val = counterfactual_monthly[plan.thaw_branch_id][mar_2025]
        act_val = actual_monthly[plan.thaw_branch_id][mar_2025]
        if act_val - cf_val < Decimal("2.000"):
            actual_monthly[plan.thaw_branch_id][mar_2025] = quantize_decimal(
                cf_val + Decimal("2.500"), config.reading_decimals
            )

    custom_hikes = {
        plan.tariff_hike_branch_id: (date(2025, 7, 1), 1.45),
    }
    tariff_date_overrides: dict[str, date] = {}
    for idx, bid in enumerate(plan.tariff_gap_branch_ids):
        tariff_date_overrides[bid] = (
            date(2025, 4, 1) if idx % 2 == 0 else date(2025, 1, 1)
        )
    for p in passports:
        if (
            p.branch_id not in plan.protected_branch_ids
            and p.payment_scheme in ("gcal_metered", "two_part_gcal")
            and rng.random() < 0.08
        ):
            tariff_date_overrides[p.branch_id] = rng.choice(
                (date(2025, 1, 1), date(2025, 4, 1), date(2025, 10, 1))
            )

    contracts, tariffs = build_contracts_and_tariffs(
        passports,
        locations_map,
        config,
        rng,
        custom_hike_contracts=custom_hikes,
        tariff_change_dates_override=tariff_date_overrides,
    )
    contracts_by_branch: dict[str, ContractRecord] = {c.branch_id: c for c in contracts}
    tariffs_by_contract: dict[str, list[TariffPeriod]] = {}
    for t in tariffs:
        tariffs_by_contract.setdefault(t.contract_id, []).append(t)
    tariffs_by_branch: dict[str, list[TariffPeriod]] = {
        c.branch_id: tariffs_by_contract[c.contract_id] for c in contracts
    }

    if heat_operations:
        add_operations(seed, passports, plan, actual_monthly, weather_map, contracts, output_dir, _write_csv)

    readings_by_meter, missing_truth_rows = build_readings_with_missing_gaps(
        meters,
        actual_monthly,
        passports_by_id,
        tariffs_by_branch,
        plan,
        config,
        rng,
    )

    observable_branch_rows, knn_truth_rows, _ = create_observable_branches_and_knn_truth(
        passports, plan, config, rng
    )
    observable_by_id = {row["branch_id"]: row for row in observable_branch_rows}

    heat_intervals = build_heat_intervals(
        meters,
        readings_by_meter,
        observable_by_id,
        contracts_by_branch,
        tariffs_by_contract,
        weather_map,
        config,
    )

    public_dir = output_dir / "public"
    eval_dir = output_dir / "evaluation"
    raw_dir = output_dir / "raw_import"

    locations_rows = [
        [
            loc.location_id,
            loc.region_code,
            loc.region_name,
            loc.federal_district,
            loc.settlement_name,
            loc.settlement_type,
            loc.climate_profile,
            f"{loc.latitude:.4f}",
            f"{loc.longitude:.4f}",
            config.coord_precision_label,
            SYNTHETIC_TRUE_TOKEN,
        ]
        for loc in LOCATIONS_CATALOG
    ]
    _write_csv(public_dir / "locations.csv", PUBLIC_TABLE_SCHEMAS["locations.csv"], locations_rows)

    _write_csv(
        public_dir / "branches.csv",
        PUBLIC_TABLE_SCHEMAS["branches.csv"],
        observable_branch_rows,
    )

    dates = iter_dates(config.start_date, config.end_date)
    weather_rows = [
        [
            loc.location_id,
            d_val.isoformat(),
            f"{weather_map[(loc.location_id, d_val)].t_mean_c:.1f}",
            f"{weather_map[(loc.location_id, d_val)].hdd_18:.1f}",
            SYNTHETIC_TRUE_TOKEN,
        ]
        for loc in LOCATIONS_CATALOG
        for d_val in dates
    ]
    _write_csv(
        public_dir / "weather_daily.csv",
        PUBLIC_TABLE_SCHEMAS["weather_daily.csv"],
        weather_rows,
    )

    meters_rows = [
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
    ]
    _write_csv(public_dir / "meters.csv", PUBLIC_TABLE_SCHEMAS["meters.csv"], meters_rows)

    readings_rows = [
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
    ]
    _write_csv(public_dir / "readings.csv", PUBLIC_TABLE_SCHEMAS["readings.csv"], readings_rows)

    contracts_rows = [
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
    ]
    _write_csv(public_dir / "contracts.csv", PUBLIC_TABLE_SCHEMAS["contracts.csv"], contracts_rows)

    tariffs_rows = [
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
    ]
    _write_csv(public_dir / "tariffs.csv", PUBLIC_TABLE_SCHEMAS["tariffs.csv"], tariffs_rows)

    intervals_rows = [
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
    ]
    _write_csv(
        public_dir / "heat_intervals.csv",
        PUBLIC_TABLE_SCHEMAS["heat_intervals.csv"],
        intervals_rows,
    )

    full_truth_headers = [
        "branch_id",
        "filial_id",
        "filial_name",
        "location_id",
        "synthetic_address",
        "object_type",
        "placement_type",
        "building_archetype",
        "total_area_m2",
        "heated_area_m2",
        "avg_ceiling_height_m",
        "building_floors",
        "build_year",
        "wall_material",
        "insulation_level",
        "window_type",
        "adjacent_heated_spaces",
        "heating_type",
        "weather_automation",
        "weekly_schedule",
        "has_meter",
        "accounting_boundary",
        "meter_scope",
        "payment_scheme",
        "individual_efficiency_factor",
        "building_area_multiplier",
        "initial_reading_gcal",
    ]
    full_truth_rows = [
        [
            p.branch_id,
            p.filial_id,
            p.filial_name,
            p.location_id,
            p.synthetic_address,
            p.object_type,
            p.placement_type,
            p.building_archetype,
            f"{p.total_area_m2:.1f}",
            f"{p.heated_area_m2:.1f}",
            f"{p.avg_ceiling_height_m:.2f}",
            str(p.building_floors),
            str(p.build_year),
            p.wall_material,
            p.insulation_level,
            p.window_type,
            p.adjacent_heated_spaces,
            p.heating_type,
            p.weather_automation,
            p.weekly_schedule,
            "true" if p.has_meter else "false",
            p.accounting_boundary,
            p.meter_scope,
            p.payment_scheme,
            f"{p.individual_efficiency_factor:.6f}",
            f"{p.building_area_multiplier:.4f}",
            f"{p.initial_reading_gcal:.3f}",
        ]
        for p in passports
    ]
    _write_csv(eval_dir / "branches_full_truth.csv", full_truth_headers, full_truth_rows)

    _write_csv(
        eval_dir / "knn_heated_area_truth.csv",
        [
            "branch_id",
            "location_id",
            "object_type",
            "placement_type",
            "building_archetype",
            "total_area_m2",
            "true_heated_area_m2",
            "true_heated_ratio",
        ],
        knn_truth_rows,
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
        missing_truth_rows,
    )

    intervals_by_branch_start = {
        (hi.branch_id, hi.start_date): hi for hi in heat_intervals
    }

    sc1_feb24 = intervals_by_branch_start[(plan.cold_snap_branch_id, date(2024, 2, 1))]
    sc1_feb25 = intervals_by_branch_start[(plan.cold_snap_branch_id, date(2025, 2, 1))]

    sc2_feb25 = intervals_by_branch_start[(plan.thaw_branch_id, date(2025, 2, 1))]
    sc2_mar25 = intervals_by_branch_start[(plan.thaw_branch_id, date(2025, 3, 1))]
    sc2_mar24 = intervals_by_branch_start[(plan.thaw_branch_id, date(2024, 3, 1))]
    sc2_cf_gcal = counterfactual_monthly[plan.thaw_branch_id][date(2025, 3, 1)]
    sc2_obs_gcal = sc2_mar25.consumption_gcal
    sc2_excess_gcal = quantize_decimal(sc2_obs_gcal - sc2_cf_gcal, config.reading_decimals)
    sc2_tariff = [
        t
        for t in tariffs_by_branch[plan.thaw_branch_id]
        if t.valid_from <= date(2025, 3, 1) < t.valid_to
    ][0]
    sc2_var_rate = Decimal(sc2_tariff.variable_tariff_rub_per_gcal)
    sc2_excess_cost = quantize_decimal(sc2_excess_gcal * sc2_var_rate, config.cost_decimals)
    sc2_cf_cost = quantize_decimal(sc2_cf_gcal * sc2_var_rate, config.cost_decimals)

    sc3_nov24 = intervals_by_branch_start[(plan.tariff_hike_branch_id, date(2024, 11, 1))]
    sc3_nov25 = intervals_by_branch_start[(plan.tariff_hike_branch_id, date(2025, 11, 1))]

    sc4_gap = intervals_by_branch_start[(plan.missed_reading_branch_id, date(2025, 1, 1))]
    sc4_missing_row = [
        row
        for row in missing_truth_rows
        if row["branch_id"] == plan.missed_reading_branch_id
    ][0]

    scenarios_truth = {
        "scenario_1_cold_snap": {
            "location_id": plan.cold_snap_location_id,
            "settlement_name": locations_map[plan.cold_snap_location_id].settlement_name,
            "branch_id": plan.cold_snap_branch_id,
            "meter_id": sc1_feb25.meter_id,
            "comparable_peer_branch_ids": list(plan.cold_snap_peer_ids),
            "baseline_period": ["2024-02-01", "2024-03-01"],
            "event_period": ["2025-02-01", "2025-03-01"],
            "baseline_interval_id": sc1_feb24.interval_id,
            "event_interval_id": sc1_feb25.interval_id,
            "feb_2024_hdd_18": f"{sc1_feb24.hdd_18:.1f}",
            "feb_2025_hdd_18": f"{sc1_feb25.hdd_18:.1f}",
            "feb_2024_gcal": f"{sc1_feb24.consumption_gcal:.3f}",
            "feb_2025_gcal": f"{sc1_feb25.consumption_gcal:.3f}",
        },
        "scenario_2_thaw_overheating": {
            "location_id": plan.thaw_location_id,
            "settlement_name": locations_map[plan.thaw_location_id].settlement_name,
            "branch_id": plan.thaw_branch_id,
            "meter_id": sc2_mar25.meter_id,
            "contract_id": sc2_mar25.contract_id,
            "comparable_peer_branch_ids": list(plan.thaw_peer_ids),
            "pre_event_period": ["2025-02-01", "2025-03-01"],
            "event_period": ["2025-03-01", "2025-04-01"],
            "pre_event_interval_id": sc2_feb25.interval_id,
            "pre_event_feb_2025_gcal": f"{sc2_feb25.consumption_gcal:.3f}",
            "prior_year_march_2024_interval_id": sc2_mar24.interval_id,
            "prior_year_march_2024_gcal": f"{sc2_mar24.consumption_gcal:.3f}",
            "march_2025_interval_id": sc2_mar25.interval_id,
            "march_2025_start_reading_gcal": f"{sc2_mar25.start_reading_gcal:.3f}",
            "march_2025_end_reading_gcal": f"{sc2_mar25.end_reading_gcal:.3f}",
            "march_2025_avg_temp_c": f"{sc2_mar25.avg_temp_c:.2f}",
            "march_2025_hdd_18": f"{sc2_mar25.hdd_18:.1f}",
            "counterfactual_march_2025_gcal": f"{sc2_cf_gcal:.3f}",
            "observed_march_2025_gcal": f"{sc2_obs_gcal:.3f}",
            "excess_gcal": f"{sc2_excess_gcal:.3f}",
            "tariff_rub_per_gcal": f"{sc2_var_rate:.2f}",
            "counterfactual_march_2025_cost_rub": f"{sc2_cf_cost:.2f}",
            "observed_march_2025_cost_rub": sc2_mar25.cost_rub,
            "excess_cost_rub": f"{sc2_excess_cost:.2f}",
        },
        "scenario_3_tariff_hike": {
            "location_id": plan.tariff_hike_location_id,
            "settlement_name": locations_map[plan.tariff_hike_location_id].settlement_name,
            "branch_id": plan.tariff_hike_branch_id,
            "meter_id": sc3_nov25.meter_id,
            "contract_id": sc3_nov25.contract_id,
            "comparable_peer_branch_ids": list(plan.tariff_hike_peer_ids),
            "baseline_period": ["2024-11-01", "2024-12-01"],
            "event_period": ["2025-11-01", "2025-12-01"],
            "nov_2024_interval_id": sc3_nov24.interval_id,
            "nov_2025_interval_id": sc3_nov25.interval_id,
            "nov_2024_gcal": f"{sc3_nov24.consumption_gcal:.3f}",
            "nov_2025_gcal": f"{sc3_nov25.consumption_gcal:.3f}",
            "nov_2024_cost_rub": sc3_nov24.cost_rub,
            "nov_2025_cost_rub": sc3_nov25.cost_rub,
        },
        "scenario_4_missed_reading": {
            "location_id": plan.missed_reading_location_id,
            "settlement_name": locations_map[plan.missed_reading_location_id].settlement_name,
            "branch_id": plan.missed_reading_branch_id,
            "meter_id": sc4_gap.meter_id,
            "comparable_peer_branch_ids": list(plan.missed_reading_peer_ids),
            "missed_reading_date": sc4_missing_row["reading_date"],
            "missed_reading_id": sc4_missing_row["reading_id"],
            "true_missing_reading_gcal": sc4_missing_row["true_reading_gcal"],
            "jan_2025_true_gcal": sc4_missing_row["prev_month_true_gcal"],
            "feb_2025_true_gcal": sc4_missing_row["next_month_true_gcal"],
            "combined_interval_id": sc4_gap.interval_id,
            "combined_period": [sc4_gap.start_date.isoformat(), sc4_gap.end_date.isoformat()],
            "combined_duration_days": sc4_gap.duration_days,
            "combined_consumption_gcal": f"{sc4_gap.consumption_gcal:.3f}",
        },
        "scenario_5_tariff_boundary_gap_branch_ids": list(plan.tariff_gap_branch_ids),
    }

    (eval_dir / "scenarios_truth.json").write_text(
        json.dumps(scenarios_truth, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    write_raw_import_demo(raw_dir)
    write_data_dictionary(output_dir, config)
    write_assumptions(output_dir, config, scenarios_truth)

    allow_custom_scale = (
        config.total_branches != DEFAULT_CONFIG.total_branches
        or config.total_locations != DEFAULT_CONFIG.total_locations
    )
    report = validate_dataset(
        output_dir, allow_custom_scale=allow_custom_scale,
        require_core_passports=config.require_core_passports,
    )
    manual_example = build_manual_verification_example(output_dir, scenarios_truth)
    write_validation_report(output_dir, report, seed, manual_example)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate synthetic PostCode Challenge 2.0 energy dataset."
    )
    parser.add_argument("--seed", type=int, default=42, help="Deterministic PRNG seed")
    parser.add_argument("--output", required=True, help="Output directory path")
    parser.add_argument("--heat-operations", action="store_true", help="Add heat operations and quality scenarios")
    parser.add_argument(
        "--min-branches-per-location", type=int, default=DEFAULT_CONFIG.min_branches_per_location,
        help="Minimum number of synthetic branches assigned to each settlement",
    )
    passport_mode = parser.add_mutually_exclusive_group()
    passport_mode.add_argument(
        "--preserve-heat-passports", action="store_true",
        help="Keep the fields needed for comparison at individually metered heating branches",
    )
    passport_mode.add_argument(
        "--require-core-passports", action="store_true",
        help="Keep required fields for every branch and mask only optional details",
    )
    args = parser.parse_args(argv)

    output_dir = Path(args.output)
    config = replace(
        DEFAULT_CONFIG,
        min_branches_per_location=args.min_branches_per_location,
        preserve_heat_passports=args.preserve_heat_passports,
        require_core_passports=args.require_core_passports,
        target_passport_completeness=(
            DEMO_PASSPORT_COMPLETENESS if args.require_core_passports
            else DEFAULT_CONFIG.target_passport_completeness
        ),
    )
    if not 1 <= config.min_branches_per_location <= config.total_branches // config.total_locations:
        parser.error("--min-branches-per-location exceeds the branch budget or is below one")
    report = generate_dataset(seed=args.seed, output_dir=output_dir, config=config, heat_operations=args.heat_operations)
    print(format_validation_summary(report))
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
