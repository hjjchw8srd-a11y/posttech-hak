from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
import random

from tools.energy_dataset.config import (
    DEFAULT_CONFIG,
    DESCRIPTIVE_PASSPORT_FIELDS,
    DatasetConfig,
    NOT_APPLICABLE_TOKEN,
    REQUIRED_PASSPORT_FIELDS,
)
from tools.energy_dataset.geography import LocationSeed
from tools.energy_dataset.physics import (
    BranchFullPassport,
    ContractRecord,
    MeterRecord,
    ReadingRecord,
    TariffPeriod,
    build_month_boundaries,
    iter_dates,
    quantize_decimal,
)


@dataclass(frozen=True)
class ScenarioPlan:
    cold_snap_location_id: str
    cold_snap_branch_id: str
    cold_snap_peer_ids: tuple[str, ...]
    thaw_location_id: str
    thaw_branch_id: str
    thaw_peer_ids: tuple[str, ...]
    tariff_hike_location_id: str
    tariff_hike_branch_id: str
    tariff_hike_peer_ids: tuple[str, ...]
    missed_reading_location_id: str
    missed_reading_branch_id: str
    missed_reading_peer_ids: tuple[str, ...]
    tariff_gap_branch_ids: tuple[str, ...]
    protected_branch_ids: frozenset[str]


_FILIAL_MISSINGNESS_WEIGHTS = {
    "profile_envelopes": {
        "insulation_level": 0.56,
        "window_type": 0.52,
        "wall_material": 0.34,
        "adjacent_heated_spaces": 0.30,
        "avg_ceiling_height_m": 0.24,
        "building_floors": 0.22,
        "build_year": 0.28,
        "weather_automation": 0.30,
        "weekly_schedule": 0.24,
        "total_area_m2": 0.14,
        "heated_area_m2": 0.22,
        "object_type": 0.08,
        "placement_type": 0.06,
        "heating_type": 0.05,
    },
    "profile_geometry": {
        "avg_ceiling_height_m": 0.58,
        "building_floors": 0.52,
        "build_year": 0.44,
        "total_area_m2": 0.22,
        "heated_area_m2": 0.28,
        "insulation_level": 0.28,
        "window_type": 0.24,
        "wall_material": 0.20,
        "adjacent_heated_spaces": 0.25,
        "weather_automation": 0.26,
        "weekly_schedule": 0.22,
        "object_type": 0.08,
        "placement_type": 0.06,
        "heating_type": 0.05,
    },
    "profile_materials": {
        "wall_material": 0.55,
        "adjacent_heated_spaces": 0.56,
        "build_year": 0.38,
        "insulation_level": 0.32,
        "window_type": 0.28,
        "avg_ceiling_height_m": 0.24,
        "building_floors": 0.20,
        "weather_automation": 0.24,
        "weekly_schedule": 0.24,
        "total_area_m2": 0.14,
        "heated_area_m2": 0.22,
        "object_type": 0.08,
        "placement_type": 0.06,
        "heating_type": 0.05,
    },
    "profile_automation": {
        "weather_automation": 0.60,
        "weekly_schedule": 0.50,
        "insulation_level": 0.36,
        "window_type": 0.30,
        "build_year": 0.28,
        "avg_ceiling_height_m": 0.24,
        "building_floors": 0.20,
        "wall_material": 0.22,
        "adjacent_heated_spaces": 0.24,
        "total_area_m2": 0.14,
        "heated_area_m2": 0.22,
        "object_type": 0.08,
        "placement_type": 0.06,
        "heating_type": 0.05,
    },
    "profile_areas": {
        "heated_area_m2": 0.42,
        "building_floors": 0.50,
        "avg_ceiling_height_m": 0.38,
        "total_area_m2": 0.26,
        "build_year": 0.32,
        "insulation_level": 0.28,
        "window_type": 0.26,
        "wall_material": 0.24,
        "adjacent_heated_spaces": 0.26,
        "weather_automation": 0.26,
        "weekly_schedule": 0.24,
        "object_type": 0.08,
        "placement_type": 0.06,
        "heating_type": 0.05,
    },
}


def _find_eligible_city_and_peers(
    passports: list[BranchFullPassport],
    preferred_locations: tuple[str, ...],
    excluded_locations: set[str],
    min_peers: int,
    require_weather_auto_yes: bool = False,
) -> tuple[str, BranchFullPassport, list[BranchFullPassport]]:
    by_location: dict[str, list[BranchFullPassport]] = {}
    for p in passports:
        if (
            p.accounting_boundary == "branch_individual"
            and p.meter_scope == "heating_only"
            and p.payment_scheme == "gcal_metered"
        ):
            by_location.setdefault(p.location_id, []).append(p)

    all_loc_ids = list(preferred_locations) + sorted(
        lid for lid in by_location if lid not in preferred_locations
    )
    for loc_id in all_loc_ids:
        if loc_id in excluded_locations:
            continue
        candidates = by_location.get(loc_id, [])
        if len(candidates) < min_peers + 1:
            continue
        for placement in ("detached", "embedded"):
            group = [c for c in candidates if c.placement_type == placement]
            if len(group) >= min_peers + 1:
                preferred_sized = sorted(
                    group,
                    key=lambda b: (b.heated_area_m2 < Decimal("95.0"), b.branch_id),
                )
                if require_weather_auto_yes:
                    auto_yes = [c for c in preferred_sized if c.weather_automation == "yes"]
                    target = auto_yes[0] if auto_yes else preferred_sized[0]
                else:
                    target = preferred_sized[0]
                peers = [
                    c
                    for c in preferred_sized
                    if c.branch_id != target.branch_id
                ][:8]
                return loc_id, target, peers
        preferred_sized = sorted(
            candidates,
            key=lambda b: (b.heated_area_m2 < Decimal("95.0"), b.branch_id),
        )
        target = preferred_sized[0]
        peers = [c for c in preferred_sized if c.branch_id != target.branch_id][:8]
        return loc_id, target, peers

    raise RuntimeError("Unable to locate eligible scenario city and comparable peers")


def prepare_scenarios(
    passports: list[BranchFullPassport],
    locations: tuple[LocationSeed, ...],
    config: DatasetConfig,
    rng: random.Random,
) -> tuple[list[BranchFullPassport], ScenarioPlan]:
    updated = list(passports)
    index_by_id = {p.branch_id: i for i, p in enumerate(updated)}

    loc_name_to_id = {loc.settlement_name: loc.location_id for loc in locations}
    used_locs: set[str] = set()

    c1_pref = (
        loc_name_to_id["Вологда"],
        loc_name_to_id["Ярославль"],
        loc_name_to_id["Воронеж"],
    )
    loc1, target1, peers1 = _find_eligible_city_and_peers(
        updated, c1_pref, used_locs, config.min_peers_per_scenario
    )
    used_locs.add(loc1)

    c2_pref = (
        loc_name_to_id["Пермь"],
        loc_name_to_id["Екатеринбург"],
        loc_name_to_id["Челябинск"],
    )
    loc2, target2, peers2 = _find_eligible_city_and_peers(
        updated, c2_pref, used_locs, config.min_peers_per_scenario, require_weather_auto_yes=True
    )
    used_locs.add(loc2)

    idx2 = index_by_id[target2.branch_id]
    updated[idx2] = replace(updated[idx2], weather_automation="no")
    target2 = updated[idx2]
    for peer in peers2:
        p_idx = index_by_id[peer.branch_id]
        updated[p_idx] = replace(updated[p_idx], weather_automation="yes")

    c3_pref = (
        loc_name_to_id["Нижний Новгород"],
        loc_name_to_id["Казань"],
        loc_name_to_id["Самара"],
    )
    loc3, target3, peers3 = _find_eligible_city_and_peers(
        updated, c3_pref, used_locs, config.min_peers_per_scenario
    )
    used_locs.add(loc3)

    c4_pref = (
        loc_name_to_id["Новосибирск"],
        loc_name_to_id["Омск"],
        loc_name_to_id["Тюмень"],
    )
    loc4, target4, peers4 = _find_eligible_city_and_peers(
        updated, c4_pref, used_locs, config.min_peers_per_scenario
    )
    used_locs.add(loc4)

    protected = {
        target1.branch_id,
        target2.branch_id,
        target3.branch_id,
        target4.branch_id,
        *[p.branch_id for p in peers1],
        *[p.branch_id for p in peers2],
        *[p.branch_id for p in peers3],
        *[p.branch_id for p in peers4],
    }

    eligible_tariff_gap = [
        p.branch_id
        for p in updated
        if p.branch_id not in protected
        and p.has_meter
        and p.accounting_boundary == "branch_individual"
        and p.meter_scope == "heating_only"
        and p.payment_scheme in ("gcal_metered", "two_part_gcal")
    ]
    tariff_gap_ids = tuple(rng.sample(eligible_tariff_gap, min(14, len(eligible_tariff_gap))))
    protected.update(tariff_gap_ids)

    plan = ScenarioPlan(
        cold_snap_location_id=loc1,
        cold_snap_branch_id=target1.branch_id,
        cold_snap_peer_ids=tuple(p.branch_id for p in peers1),
        thaw_location_id=loc2,
        thaw_branch_id=target2.branch_id,
        thaw_peer_ids=tuple(p.branch_id for p in peers2),
        tariff_hike_location_id=loc3,
        tariff_hike_branch_id=target3.branch_id,
        tariff_hike_peer_ids=tuple(p.branch_id for p in peers3),
        missed_reading_location_id=loc4,
        missed_reading_branch_id=target4.branch_id,
        missed_reading_peer_ids=tuple(p.branch_id for p in peers4),
        tariff_gap_branch_ids=tariff_gap_ids,
        protected_branch_ids=frozenset(protected),
    )
    return updated, plan


def build_scenario_weather_adjustments(
    plan: ScenarioPlan,
) -> tuple[dict[tuple[str, date], float], set[str]]:
    adjustments: dict[tuple[str, date], float] = {}
    for day_offset in range(6, 22):
        d_cold = date(2025, 2, 1) + timedelta(days=day_offset)
        adjustments[(plan.cold_snap_location_id, d_cold)] = -11.5
    for day_offset in range(6, 26):
        d_thaw = date(2025, 3, 1) + timedelta(days=day_offset)
        adjustments[(plan.thaw_location_id, d_thaw)] = 10.5
    return adjustments, {plan.tariff_hike_location_id}


def build_readings_with_missing_gaps(
    meters: list[MeterRecord],
    monthly_consumption: dict[str, dict[date, Decimal]],
    passports_by_id: dict[str, BranchFullPassport],
    tariffs_by_branch: dict[str, list[TariffPeriod]],
    plan: ScenarioPlan,
    config: DatasetConfig,
    rng: random.Random,
) -> tuple[dict[str, list[ReadingRecord]], list[dict[str, str]]]:
    boundaries = build_month_boundaries(config.start_date, config.end_date)
    readings_by_meter: dict[str, list[ReadingRecord]] = {}
    missing_truth_rows: list[dict[str, str]] = []
    reading_counter = 1

    tariff_gap_set = set(plan.tariff_gap_branch_ids)

    for meter in meters:
        branch = passports_by_id[meter.branch_id]
        m_cons = monthly_consumption[meter.branch_id]
        running = branch.initial_reading_gcal
        true_values: list[tuple[date, Decimal]] = [(boundaries[0], running)]
        for idx in range(len(boundaries) - 1):
            m_start = boundaries[idx]
            m_end = boundaries[idx + 1]
            running = quantize_decimal(running + m_cons[m_start], config.reading_decimals)
            true_values.append((m_end, running))

        missing_dates: set[date] = set()
        if meter.branch_id == plan.missed_reading_branch_id:
            missing_dates.add(date(2025, 2, 1))
        elif meter.branch_id in tariff_gap_set:
            branch_tariffs = tariffs_by_branch[meter.branch_id]
            change_dates = [
                t.valid_from
                for t in branch_tariffs
                if config.start_date < t.valid_from < config.end_date
            ]
            if change_dates:
                missing_dates.add(change_dates[-1])
        elif meter.branch_id not in plan.protected_branch_ids:
            for m_idx in range(1, len(boundaries) - 1):
                if rng.random() < config.missing_reading_rate:
                    missing_dates.add(boundaries[m_idx])

        meter_readings: list[ReadingRecord] = []
        for idx, (r_date, r_val) in enumerate(true_values):
            is_missing = r_date in missing_dates
            status = "missing" if is_missing else "valid"
            pub_str = "" if is_missing else f"{r_val:.3f}"
            rec_id = f"RDG-{reading_counter:06d}"
            reading_counter += 1
            meter_readings.append(
                ReadingRecord(
                    reading_id=rec_id,
                    meter_id=meter.meter_id,
                    reading_date=r_date,
                    true_reading_gcal=r_val,
                    published_reading_gcal=pub_str,
                    reading_status=status,
                )
            )
            if is_missing:
                prev_month_start = boundaries[idx - 1]
                curr_month_start = boundaries[idx]
                missing_truth_rows.append(
                    {
                        "reading_id": rec_id,
                        "meter_id": meter.meter_id,
                        "branch_id": meter.branch_id,
                        "reading_date": r_date.isoformat(),
                        "true_reading_gcal": f"{r_val:.3f}",
                        "prev_month_true_gcal": f"{m_cons[prev_month_start]:.3f}",
                        "next_month_true_gcal": f"{m_cons[curr_month_start]:.3f}",
                        "scenario_role": (
                            "defense_missed_reading"
                            if meter.branch_id == plan.missed_reading_branch_id
                            else (
                                "tariff_boundary_gap"
                                if meter.branch_id in tariff_gap_set
                                else "background_missing_reading"
                            )
                        ),
                    }
                )
        readings_by_meter[meter.meter_id] = meter_readings

    return readings_by_meter, missing_truth_rows


def create_observable_branches_and_knn_truth(
    passports: list[BranchFullPassport],
    plan: ScenarioPlan,
    config: DatasetConfig,
    rng: random.Random,
) -> tuple[list[dict[str, str]], list[dict[str, str]], dict[str, object]]:
    eligible_knn = [
        p.branch_id
        for p in passports
        if p.branch_id not in plan.protected_branch_ids
        and p.accounting_boundary == "branch_individual"
    ]
    holdout_count = 0 if config.require_core_passports else config.knn_holdout_count
    knn_holdout_ids = set(rng.sample(eligible_knn, min(holdout_count, len(eligible_knn))))

    observable_rows: list[dict[str, str]] = []
    applicable_slots: list[tuple[int, str, float]] = []
    total_applicable = 0

    for row_idx, p in enumerate(passports):
        full_dict = {
            "branch_id": p.branch_id,
            "filial_id": p.filial_id,
            "filial_name": p.filial_name,
            "location_id": p.location_id,
            "synthetic_address": p.synthetic_address,
            "object_type": p.object_type,
            "placement_type": p.placement_type,
            "building_archetype": p.building_archetype,
            "total_area_m2": f"{p.total_area_m2:.1f}",
            "heated_area_m2": f"{p.heated_area_m2:.1f}",
            "avg_ceiling_height_m": f"{p.avg_ceiling_height_m:.2f}",
            "building_floors": str(p.building_floors),
            "build_year": str(p.build_year),
            "wall_material": p.wall_material,
            "insulation_level": p.insulation_level,
            "window_type": p.window_type,
            "adjacent_heated_spaces": p.adjacent_heated_spaces,
            "heating_type": p.heating_type,
            "weather_automation": p.weather_automation,
            "weekly_schedule": p.weekly_schedule,
            "is_synthetic": "true",
        }
        observable_rows.append(full_dict)

        profile_weights = _FILIAL_MISSINGNESS_WEIGHTS[p.missingness_profile]
        is_protected = p.branch_id in plan.protected_branch_ids
        is_knn_target = p.branch_id in knn_holdout_ids
        preserve_heat_fields = (
            config.preserve_heat_passports
            and p.accounting_boundary == "branch_individual"
            and p.meter_scope == "heating_only"
        )

        for field_name in DESCRIPTIVE_PASSPORT_FIELDS:
            if full_dict[field_name] == NOT_APPLICABLE_TOKEN:
                continue
            total_applicable += 1
            if is_knn_target and field_name == "heated_area_m2":
                full_dict[field_name] = ""
                continue
            if is_knn_target and field_name in (
                "total_area_m2",
                "object_type",
                "placement_type",
                "wall_material",
            ):
                continue
            if is_protected:
                continue
            if config.require_core_passports and field_name in REQUIRED_PASSPORT_FIELDS:
                continue
            if preserve_heat_fields and field_name in ("heated_area_m2", "total_area_m2", "placement_type"):
                continue
            applicable_slots.append((row_idx, field_name, profile_weights[field_name]))

    target_filled = round(total_applicable * config.target_passport_completeness)
    need_to_mask = max(0, total_applicable - target_filled - len(knn_holdout_ids))
    need_to_mask = min(need_to_mask, len(applicable_slots))

    scored_slots: list[tuple[float, int, str]] = []
    for row_idx, field_name, weight in applicable_slots:
        key = rng.random() ** (1.0 / max(0.01, weight))
        scored_slots.append((key, row_idx, field_name))
    scored_slots.sort(key=lambda item: item[0], reverse=True)

    for _, row_idx, field_name in scored_slots[:need_to_mask]:
        observable_rows[row_idx][field_name] = ""

    for row in observable_rows:
        if row["wall_material"] == "" or row["placement_type"] == "":
            row["building_archetype"] = ""

    knn_truth_rows: list[dict[str, str]] = []
    for p in passports:
        if p.branch_id in knn_holdout_ids:
            knn_truth_rows.append(
                {
                    "branch_id": p.branch_id,
                    "location_id": p.location_id,
                    "object_type": p.object_type,
                    "placement_type": p.placement_type,
                    "building_archetype": p.building_archetype,
                    "total_area_m2": f"{p.total_area_m2:.1f}",
                    "true_heated_area_m2": f"{p.heated_area_m2:.1f}",
                    "true_heated_ratio": f"{float(p.heated_area_m2) / float(p.total_area_m2):.4f}",
                }
            )

    filled_count = 0
    na_count = 0
    for row in observable_rows:
        for field_name in DESCRIPTIVE_PASSPORT_FIELDS:
            val = row[field_name]
            if val == NOT_APPLICABLE_TOKEN:
                na_count += 1
            elif val != "":
                filled_count += 1

    completeness_stats = {
        "total_descriptive_cells": len(observable_rows) * len(DESCRIPTIVE_PASSPORT_FIELDS),
        "not_applicable_cells": na_count,
        "applicable_cells": total_applicable,
        "filled_applicable_cells": filled_count,
        "completeness_ratio": round(filled_count / total_applicable, 6) if total_applicable else 0.0,
        "knn_holdout_count": len(knn_truth_rows),
    }
    return observable_rows, knn_truth_rows, completeness_stats
