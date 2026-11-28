from calendar import Calendar
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
import math
import random

from tools.energy_dataset.geography import LocationSeed
from tools.energy_dataset.physics import (
    ContractRecord,
    HeatIntervalRecord,
    MeterRecord,
    ReadingRecord,
    TariffPeriod,
    allocate_branches_per_location,
    build_month_boundaries,
    calculate_interval_cost,
    count_calendar_months,
    iter_dates,
    quantize_decimal,
    weighted_choice,
)
from tools.energy_dataset_v2.config import (
    AIR_TEMPERATURE_KIND,
    DatasetV2Config,
    NOT_APPLICABLE_TOKEN,
    NO_ROOF_TOKEN,
    NO_TAMBOUR_TOKEN,
    SYNTHETIC_FALSE_TOKEN,
    SYNTHETIC_TRUE_TOKEN,
    WAREHOUSE_OBJECT_TYPE,
    WAREHOUSE_ROOM_ID,
)


@dataclass(frozen=True)
class RoomRecordV2:
    room_id: str
    branch_id: str
    room_purpose: str
    area_m2: Decimal
    height_m: Decimal
    is_double_height: str
    heated_share: Decimal
    emitter_type: str
    emitter_count: int


@dataclass(frozen=True)
class BoilerRecordV2:
    boiler_id: str
    branch_id: str
    boiler_type: str
    rated_power_kw: Decimal
    efficiency_pct: Decimal


@dataclass(frozen=True)
class BranchPassportV2:
    branch_id: str
    filial_id: str
    filial_name: str
    location_id: str
    missingness_profile: str
    synthetic_address: str
    active_from: date
    object_type: str
    placement_type: str
    building_archetype: str
    total_area_m2: Decimal
    heated_area_m2: Decimal
    avg_ceiling_height_m: Decimal
    total_volume_m3: Decimal
    heated_volume_m3: Decimal
    building_floors: int
    branch_on_top_floor: str
    build_year: int
    has_major_overhaul: str
    last_overhaul_year: str
    cooled_area_m2: Decimal
    wall_material: str
    insulation_level: str
    insulation_material: str
    window_type: str
    adjacent_heated_spaces: str
    facade_area_m2: Decimal
    facade_glazing_ratio: Decimal
    door_airtightness: str
    window_airtightness: str
    roof_in_thermal_envelope: str
    roof_material: str
    roof_insulated: str
    floor_material: str
    floor_insulated: str
    thermal_bridges_level: str
    has_vestibule: str
    vestibule_state: str
    vestibule_heated: str
    gate_count: int
    gate_total_area_m2: Decimal
    exterior_door_count: int
    exterior_door_total_area_m2: Decimal
    gates_included_in_door_minutes: str
    has_heat_curtain: str
    curtain_operational: str
    curtain_installed_power_kw: Decimal
    heating_type: str
    weather_automation: str
    weekly_schedule: str
    fuel_type: str
    boiler_count: int
    boiler_total_power_kw: Decimal
    heater_units_count: int
    dominant_emitter_type: str
    zonal_control_capable: str
    hydraulic_balancing_present: str
    pipe_insulation_state: str
    target_indoor_temp_c: Decimal
    has_meter: bool
    accounting_boundary: str
    meter_scope: str
    payment_scheme: str
    individual_efficiency_factor: float
    building_area_multiplier: float
    initial_reading_gcal: Decimal
    boiler_weighted_efficiency: float
    underheat_cap_factor: float


@dataclass(frozen=True)
class WeatherDayV2:
    location_id: str
    date_value: date
    t_mean_c: Decimal
    t_min_c: Decimal
    t_max_c: Decimal
    hdd_18: Decimal
    heating_season_active: bool
    season_id: str


@dataclass(frozen=True)
class HeatingSeasonV2:
    season_id: str
    location_id: str
    season_start_date: str
    season_end_date: str
    season_duration_days: str


@dataclass(frozen=True)
class OperationMonthV2:
    branch_id: str
    month: str
    operating_hours: int
    door_open_minutes_per_day: Decimal


@dataclass(frozen=True)
class RoomTempRecordV2:
    temp_obs_id: str
    branch_id: str
    room_id: str
    month: str
    target_indoor_temp_c: Decimal
    actual_work_temp_c: Decimal
    actual_nonwork_temp_c: Decimal
    measurement_kind: str


_STREETS = (
    "ул. Почтовая (синт.)",
    "ул. Центральная (синт.)",
    "ул. Советская (синт.)",
    "пр-кт Мира (синт.)",
    "ул. Лесная (синт.)",
    "ул. Строителей (синт.)",
    "ул. Железнодорожная (синт.)",
    "ул. Садовая (синт.)",
    "ул. Школьная (синт.)",
    "ул. Набережная (синт.)",
    "ул. Заводская (синт.)",
    "ул. Молодёжная (синт.)",
)

_ARCHETYPE_SPECS = {
    "embedded_panel_mkd": {
        "placement": "embedded",
        "wall": "panel",
        "floors": (5, 12),
        "years": (1968, 2008),
        "height": (2.65, 2.95),
        "base_k": 0.000028,
    },
    "embedded_brick_mkd": {
        "placement": "embedded",
        "wall": "brick",
        "floors": (3, 9),
        "years": (1952, 2012),
        "height": (2.80, 3.60),
        "base_k": 0.000027,
    },
    "embedded_monolith_modern": {
        "placement": "embedded",
        "wall": "monolith",
        "floors": (9, 22),
        "years": (2005, 2022),
        "height": (2.90, 3.45),
        "base_k": 0.000022,
    },
    "detached_brick_soviet": {
        "placement": "detached",
        "wall": "brick",
        "floors": (1, 2),
        "years": (1955, 1992),
        "height": (2.85, 3.85),
        "base_k": 0.000030,
    },
    "detached_wood_rural": {
        "placement": "detached",
        "wall": "wood",
        "floors": (1, 1),
        "years": (1950, 2004),
        "height": (2.50, 2.85),
        "base_k": 0.000035,
    },
    "detached_aerated_concrete": {
        "placement": "detached",
        "wall": "aerated_concrete",
        "floors": (1, 2),
        "years": (1996, 2022),
        "height": (2.75, 3.25),
        "base_k": 0.000024,
    },
    "detached_modular_modern": {
        "placement": "detached",
        "wall": "modular_sandwich",
        "floors": (1, 1),
        "years": (2013, 2022),
        "height": (2.70, 3.00),
        "base_k": 0.000025,
    },
    "warehouse_hangar_metal": {
        "placement": "detached",
        "wall": "modular_sandwich",
        "floors": (1, 1),
        "years": (2002, 2022),
        "height": (4.60, 8.20),
        "base_k": 0.000024,
    },
    "warehouse_masonry_heated": {
        "placement": "detached",
        "wall": "brick",
        "floors": (1, 2),
        "years": (1968, 2016),
        "height": (4.00, 6.40),
        "base_k": 0.000028,
    },
}

_INSULATION_MULTIPLIER = {
    "none": 1.24,
    "basic": 1.07,
    "modern_standard": 0.87,
    "high_retrofitted": 0.74,
}

_WINDOW_MULTIPLIER = {
    "old_wood_double": 1.15,
    "pvc_double_pane": 1.00,
    "pvc_triple_energy_saving": 0.88,
    NOT_APPLICABLE_TOKEN: 0.82,
}

_ADJACENT_MULTIPLIER = {
    "heated_above_and_sides": 0.76,
    "heated_sides_only": 0.87,
    "heated_above_only": 0.89,
    "partial_heated_neighbors": 0.95,
    NOT_APPLICABLE_TOKEN: 1.18,
}

_SCHEDULE_MULTIPLIER = {
    "daily_8_20": 1.06,
    "mon_sat_8_20": 1.02,
    "mon_fri_9_18": 0.97,
    "rural_5d_short": 0.93,
    "rural_3d_week": 0.88,
}

_AIRTIGHTNESS_MULTIPLIER = {"poor": 1.28, "standard": 1.00, "tight": 0.78, NOT_APPLICABLE_TOKEN: 0.75}
_ROOF_INSUL_MULTIPLIER = {"no": 1.16, "partial": 1.06, "yes": 0.96, NOT_APPLICABLE_TOKEN: 0.92}
_FLOOR_INSUL_MULTIPLIER = {"no": 1.09, "partial": 1.03, "yes": 0.96}
_BRIDGE_MULTIPLIER = {"low": 0.96, "moderate": 1.02, "high": 1.11}
_VESTIBULE_MULTIPLIER = {
    "double_vestibule": 0.76,
    "standard_vestibule": 0.88,
    NO_TAMBOUR_TOKEN: 1.16,
}
_PIPE_INSUL_MULTIPLIER = {"good": 0.96, "partial": 1.03, "none": 1.12, NOT_APPLICABLE_TOKEN: 1.00}
_SCHEDULES = {
    "daily_8_20": (range(7), 12),
    "mon_sat_8_20": (range(6), 12),
    "mon_fri_9_18": (range(5), 9),
    "rural_5d_short": (range(5), 6),
    "rural_3d_week": ((0, 2, 4), 5),
}
_KWH_TO_GCAL = 0.000859845
_ROOF_MATERIAL_MULTIPLIER = {
    "metal_profile": 1.03, "rolled_bitumen": 1.01, "slate_shingle": 1.02,
    "sandwich_roof": 0.95, "concrete_slab": 1.00, NO_ROOF_TOKEN: 1.00,
}
_FLOOR_MATERIAL_MULTIPLIER = {
    "concrete_on_ground": 1.04, "reinforced_slab": 1.00,
    "wood_joist": 0.98, "composite_insulated": 0.94,
}
_INSULATION_MATERIAL_MULTIPLIER = {
    "mineral_wool": 1.00, "eps_foam": 0.99, "pir_pur": 0.95,
    "wood_fiber": 1.02, "none": 1.00,
}


def scheduled_month_hours(year: int, month: int, schedule: str) -> int:
    weekdays, hours = _SCHEDULES[schedule]
    days = sum(
        1 for day_num, weekday in Calendar().itermonthdays2(year, month) if day_num and weekday in weekdays
    )
    return days * hours


def _choose_object_type_v2(
    settlement_tier: str, rng: random.Random, warehouse_share: float
) -> str:
    if rng.random() < warehouse_share:
        return WAREHOUSE_OBJECT_TYPE
    if settlement_tier in ("megacity", "large_city"):
        return weighted_choice(
            rng,
            [
                ("urban_main", 0.14),
                ("urban_standard", 0.48),
                ("urban_compact", 0.32),
                ("district_hub", 0.06),
            ],
        )
    if settlement_tier == "medium_city":
        return weighted_choice(
            rng,
            [
                ("urban_main", 0.06),
                ("urban_standard", 0.42),
                ("urban_compact", 0.28),
                ("district_hub", 0.16),
                ("rural_standard", 0.08),
            ],
        )
    if settlement_tier == "small_town":
        return weighted_choice(
            rng,
            [
                ("urban_standard", 0.18),
                ("urban_compact", 0.14),
                ("district_hub", 0.26),
                ("rural_standard", 0.30),
                ("rural_small", 0.12),
            ],
        )
    return weighted_choice(
        rng,
        [
            ("rural_standard", 0.50),
            ("rural_small", 0.38),
            ("district_hub", 0.12),
        ],
    )


def _choose_building_archetype_v2(
    object_type: str, settlement_tier: str, rng: random.Random
) -> str:
    if object_type == WAREHOUSE_OBJECT_TYPE:
        return weighted_choice(
            rng,
            [("warehouse_hangar_metal", 0.62), ("warehouse_masonry_heated", 0.38)],
        )
    if object_type in ("urban_main", "urban_standard", "urban_compact"):
        if settlement_tier in ("megacity", "large_city"):
            return weighted_choice(
                rng,
                [
                    ("embedded_panel_mkd", 0.36),
                    ("embedded_brick_mkd", 0.28),
                    ("embedded_monolith_modern", 0.14),
                    ("detached_brick_soviet", 0.12),
                    ("detached_aerated_concrete", 0.06),
                    ("detached_modular_modern", 0.04),
                ],
            )
        return weighted_choice(
            rng,
            [
                ("embedded_panel_mkd", 0.30),
                ("embedded_brick_mkd", 0.28),
                ("embedded_monolith_modern", 0.07),
                ("detached_brick_soviet", 0.20),
                ("detached_aerated_concrete", 0.09),
                ("detached_modular_modern", 0.06),
            ],
        )
    if object_type == "district_hub":
        return weighted_choice(
            rng,
            [
                ("detached_brick_soviet", 0.48),
                ("detached_aerated_concrete", 0.20),
                ("embedded_brick_mkd", 0.20),
                ("embedded_panel_mkd", 0.12),
            ],
        )
    return weighted_choice(
        rng,
        [
            ("detached_wood_rural", 0.38),
            ("detached_brick_soviet", 0.28),
            ("detached_modular_modern", 0.20),
            ("detached_aerated_concrete", 0.10),
            ("embedded_brick_mkd", 0.04),
        ],
    )


def _sample_rooms_and_geometry(
    branch_id: str,
    object_type: str,
    archetype: str,
    has_vestibule: bool,
    vestibule_heated: str,
    heating_type: str,
    rng: random.Random,
    config: DatasetV2Config,
) -> tuple[
    list[RoomRecordV2],
    Decimal,
    Decimal,
    Decimal,
    Decimal,
    Decimal,
    int,
    int,
    str,
    int,
]:
    spec = _ARCHETYPE_SPECS[archetype]
    h_low, h_high = spec["height"]
    f_low, f_high = spec["floors"]
    floors = rng.randint(f_low, f_high)
    y_low, y_high = spec["years"]
    build_year = rng.randint(y_low, min(2022, y_high))

    if object_type == WAREHOUSE_OBJECT_TYPE:
        total_area = quantize_decimal(rng.uniform(180.0, 620.0), config.area_decimals)
        heated_area = quantize_decimal(float(total_area) * rng.uniform(0.68, 0.96), config.area_decimals)
        avg_height = quantize_decimal(rng.uniform(h_low, h_high), config.height_decimals)
        total_volume = quantize_decimal(float(total_area) * float(avg_height), config.volume_decimals)
        heated_volume = quantize_decimal(float(heated_area) * float(avg_height), config.volume_decimals)
        emitter_type = (
            "convectors"
            if heating_type == "electric_only"
            else weighted_choice(
                rng,
                [("air_heaters", 0.45), ("registers", 0.35), ("radiators", 0.15), ("convectors", 0.05)],
            )
        )
        heater_units = max(2, int(round(float(heated_area) / 38.0)) + rng.randint(0, 3))
        return (
            [],
            total_area,
            heated_area,
            avg_height,
            total_volume,
            heated_volume,
            floors,
            build_year,
            emitter_type,
            heater_units,
        )

    area_ranges = {
        "urban_main": (190.0, 440.0),
        "district_hub": (150.0, 340.0),
        "urban_standard": (85.0, 205.0),
        "urban_compact": (42.0, 92.0),
        "rural_standard": (52.0, 110.0),
        "rural_small": (26.0, 62.0),
    }
    low_a, high_a = area_ranges[object_type]
    target_total = rng.uniform(low_a, high_a)
    base_height = rng.uniform(h_low, h_high)
    double_height_hall = object_type in ("urban_main", "district_hub") and rng.random() < 0.22

    purposes = ["hall", "office"]
    weights = [rng.uniform(0.45, 0.62), rng.uniform(0.20, 0.35)]
    if rng.random() < 0.65:
        purposes.append("utility")
        weights.append(rng.uniform(0.10, 0.18))
    if rng.random() < 0.45:
        purposes.append("warehouse_room")
        weights.append(rng.uniform(0.10, 0.24))
    if has_vestibule:
        purposes.append("vestibule_room")
        weights.append(rng.uniform(0.04, 0.09))

    weight_sum = sum(weights)
    rooms: list[RoomRecordV2] = []
    emitter_pool = (
        [("convectors", 1.0)]
        if heating_type == "electric_only"
        else [("radiators", 0.68), ("convectors", 0.18), ("underfloor", 0.08), ("registers", 0.06)]
    )

    for idx, (purpose, w) in enumerate(zip(purposes, weights), start=1):
        r_area = quantize_decimal(max(3.5, target_total * (w / weight_sum)), config.area_decimals)
        is_dh = purpose == "hall" and double_height_hall
        r_height = quantize_decimal(
            rng.uniform(4.60, 6.80) if is_dh else max(2.40, base_height + rng.uniform(-0.12, 0.12)),
            config.height_decimals,
        )
        if purpose in ("hall", "office"):
            heated_share = Decimal("1.00")
        elif purpose == "vestibule_room":
            heated_share = Decimal("1.00") if vestibule_heated == SYNTHETIC_TRUE_TOKEN else Decimal("0.00")
        elif purpose == "warehouse_room":
            heated_share = quantize_decimal(
                rng.choice([0.0, rng.uniform(0.35, 0.85), 1.0]),
                2,
            )
        else:
            heated_share = quantize_decimal(rng.choice([0.0, 0.60, 1.0]), 2)

        if heated_share == Decimal("0.00"):
            em_type = "none"
            em_count = 0
        else:
            em_type = weighted_choice(rng, emitter_pool)
            em_count = max(1, int(round(float(r_area) * float(heated_share) / 14.0)))

        rooms.append(
            RoomRecordV2(
                room_id=f"{branch_id}-RM-{idx:02d}",
                branch_id=branch_id,
                room_purpose=purpose,
                area_m2=r_area,
                height_m=r_height,
                is_double_height=SYNTHETIC_TRUE_TOKEN if is_dh else SYNTHETIC_FALSE_TOKEN,
                heated_share=heated_share,
                emitter_type=em_type,
                emitter_count=em_count,
            )
        )

    exact_total_area = sum(r.area_m2 for r in rooms)
    exact_heated_area = sum(r.area_m2 * r.heated_share for r in rooms)
    exact_total_vol = sum(r.area_m2 * r.height_m for r in rooms)
    exact_heated_vol = sum(r.area_m2 * r.heated_share * r.height_m for r in rooms)

    total_area = quantize_decimal(exact_total_area, config.area_decimals)
    heated_area = quantize_decimal(exact_heated_area, config.area_decimals)
    if heated_area > total_area:
        heated_area = total_area
    total_volume = quantize_decimal(exact_total_vol, config.volume_decimals)
    heated_volume = quantize_decimal(exact_heated_vol, config.volume_decimals)
    if heated_volume > total_volume:
        heated_volume = total_volume
    avg_height = quantize_decimal(exact_total_vol / exact_total_area, config.height_decimals)

    heated_emitters = [r.emitter_type for r in rooms if r.emitter_count > 0 and r.emitter_type != "none"]
    unique_emitters = sorted(set(heated_emitters))
    if not unique_emitters:
        dominant_emitter = "radiators"
    elif len(unique_emitters) == 1:
        dominant_emitter = unique_emitters[0]
    else:
        area_by_type: dict[str, Decimal] = {}
        for r in rooms:
            if r.emitter_count > 0 and r.emitter_type != "none":
                area_by_type[r.emitter_type] = area_by_type.get(r.emitter_type, Decimal("0")) + r.area_m2
        top_type, top_area = max(area_by_type.items(), key=lambda kv: (kv[1], kv[0]))
        total_em_area = sum(area_by_type.values())
        dominant_emitter = top_type if top_area >= total_em_area * Decimal("0.65") else "mixed"

    total_emitter_units = sum(r.emitter_count for r in rooms)
    return (
        rooms,
        total_area,
        heated_area,
        avg_height,
        total_volume,
        heated_volume,
        floors,
        build_year,
        dominant_emitter,
        total_emitter_units,
    )


def _sample_heating_and_metering_v2(
    object_type: str,
    archetype: str,
    build_year: int,
    insulation_level: str,
    rng: random.Random,
) -> tuple[str, str, str, bool, str, str, str]:
    spec = _ARCHETYPE_SPECS[archetype]
    placement = str(spec["placement"])
    if object_type == WAREHOUSE_OBJECT_TYPE:
        heating_type = weighted_choice(
            rng,
            [("own_boiler_gas", 0.44), ("central_water", 0.36), ("own_boiler_solid_fuel", 0.12), ("electric_only", 0.08)],
        )
    elif archetype == "detached_modular_modern":
        heating_type = weighted_choice(
            rng,
            [("electric_only", 0.55), ("own_boiler_gas", 0.30), ("central_water", 0.15)],
        )
    elif archetype == "detached_wood_rural":
        heating_type = weighted_choice(
            rng,
            [
                ("own_boiler_solid_fuel", 0.36),
                ("electric_only", 0.30),
                ("own_boiler_gas", 0.20),
                ("central_water", 0.14),
            ],
        )
    elif placement == "detached":
        heating_type = weighted_choice(
            rng,
            [
                ("central_water", 0.58),
                ("own_boiler_gas", 0.26),
                ("electric_only", 0.10),
                ("own_boiler_solid_fuel", 0.06),
            ],
        )
    else:
        heating_type = weighted_choice(
            rng,
            [("central_water", 0.87), ("electric_only", 0.07), ("own_boiler_gas", 0.06)],
        )

    schedule_map = {
        WAREHOUSE_OBJECT_TYPE: [("mon_sat_8_20", 0.60), ("mon_fri_9_18", 0.25), ("daily_8_20", 0.15)],
        "urban_main": [("mon_sat_8_20", 0.65), ("daily_8_20", 0.35)],
        "district_hub": [("mon_sat_8_20", 0.70), ("mon_fri_9_18", 0.30)],
        "urban_standard": [("mon_sat_8_20", 0.68), ("mon_fri_9_18", 0.22), ("daily_8_20", 0.10)],
        "urban_compact": [("mon_sat_8_20", 0.55), ("mon_fri_9_18", 0.45)],
        "rural_standard": [("rural_5d_short", 0.65), ("mon_fri_9_18", 0.20), ("rural_3d_week", 0.15)],
        "rural_small": [("rural_3d_week", 0.65), ("rural_5d_short", 0.35)],
    }
    weekly_schedule = weighted_choice(rng, schedule_map[object_type])

    if heating_type == "electric_only":
        return (
            heating_type,
            NOT_APPLICABLE_TOKEN,
            weekly_schedule,
            False,
            NOT_APPLICABLE_TOKEN,
            NOT_APPLICABLE_TOKEN,
            "not_applicable_electric_only",
        )

    auto_prob = 0.20
    if insulation_level in ("modern_standard", "high_retrofitted"):
        auto_prob += 0.25
    if build_year >= 2008:
        auto_prob += 0.15
    if object_type in ("urban_main", "district_hub", WAREHOUSE_OBJECT_TYPE):
        auto_prob += 0.10
    weather_automation = "yes" if rng.random() < auto_prob else "no"

    if placement == "detached":
        if rng.random() < 0.94:
            has_meter = True
            accounting_boundary = "branch_individual"
            meter_scope = (
                "heating_only"
                if object_type == WAREHOUSE_OBJECT_TYPE or rng.random() < 0.85
                else "heating_and_dhw"
            )
            payment_scheme = weighted_choice(
                rng,
                [("gcal_metered", 0.72), ("two_part_gcal", 0.22), ("fixed_rent_all_inclusive", 0.06)],
            )
        else:
            has_meter = False
            accounting_boundary = NOT_APPLICABLE_TOKEN
            meter_scope = NOT_APPLICABLE_TOKEN
            payment_scheme = "fixed_rent_all_inclusive"
    else:
        roll = rng.random()
        if roll < 0.58:
            has_meter = True
            accounting_boundary = "branch_individual"
            meter_scope = "heating_only" if rng.random() < 0.84 else "heating_and_dhw"
            payment_scheme = weighted_choice(
                rng,
                [("gcal_metered", 0.68), ("two_part_gcal", 0.22), ("fixed_rent_all_inclusive", 0.10)],
            )
        elif roll < 0.90:
            has_meter = True
            accounting_boundary = "whole_building_shared"
            meter_scope = "heating_only" if rng.random() < 0.75 else "heating_and_dhw"
            payment_scheme = (
                "shared_building_unallocated" if rng.random() < 0.65 else "fixed_rent_all_inclusive"
            )
        else:
            has_meter = False
            accounting_boundary = NOT_APPLICABLE_TOKEN
            meter_scope = NOT_APPLICABLE_TOKEN
            payment_scheme = "fixed_rent_all_inclusive"

    return (
        heating_type,
        weather_automation,
        weekly_schedule,
        has_meter,
        accounting_boundary,
        meter_scope,
        payment_scheme,
    )


def generate_full_passports_v2(
    locations: tuple[LocationSeed, ...],
    regions_map: dict[str, object],
    config: DatasetV2Config,
    rng: random.Random,
) -> tuple[list[BranchPassportV2], list[RoomRecordV2], list[BoilerRecordV2]]:
    loc_counts = allocate_branches_per_location(
        locations, config.total_branches, rng, config.min_branches_per_location
    )
    passports: list[BranchPassportV2] = []
    all_rooms: list[RoomRecordV2] = []
    all_boilers: list[BoilerRecordV2] = []
    branch_counter = 1
    boiler_counter = 1
    new_branch_dates = (
        date(2024, 1, 1),
        date(2024, 7, 1),
        date(2025, 1, 1),
        date(2025, 4, 1),
    )

    for loc in locations:
        region_meta = regions_map[loc.region_code]
        count = loc_counts[loc.location_id]
        for idx in range(count):
            branch_id = f"OPS-{branch_counter:04d}"
            branch_counter += 1
            street = _STREETS[(branch_counter + idx) % len(_STREETS)]
            house_num = rng.randint(1, 148)
            address = f"{loc.settlement_type} {loc.settlement_name}, {street}, усл. д. {house_num}"
            object_type = _choose_object_type_v2(loc.settlement_tier, rng, config.warehouse_share)
            archetype = _choose_building_archetype_v2(object_type, loc.settlement_tier, rng)
            spec = _ARCHETYPE_SPECS[archetype]
            placement = str(spec["placement"])
            wall = str(spec["wall"])

            has_vestibule = (
                SYNTHETIC_TRUE_TOKEN
                if rng.random() < (0.78 if loc.annual_mean_temp_c < 3.0 else 0.58)
                else SYNTHETIC_FALSE_TOKEN
            )
            if has_vestibule == SYNTHETIC_TRUE_TOKEN:
                vestibule_state = weighted_choice(
                    rng, [("standard_vestibule", 0.72), ("double_vestibule", 0.28)]
                )
                vestibule_heated = (
                    SYNTHETIC_TRUE_TOKEN if rng.random() < 0.45 else SYNTHETIC_FALSE_TOKEN
                )
            else:
                vestibule_state = NO_TAMBOUR_TOKEN
                vestibule_heated = NOT_APPLICABLE_TOKEN

            cold_bonus = 0.12 if loc.annual_mean_temp_c < 2.0 else 0.0
            y_low, y_high = spec["years"]
            draft_year = rng.randint(y_low, min(2022, y_high))
            if draft_year >= 2010:
                insulation = weighted_choice(
                    rng,
                    [
                        ("modern_standard", 0.62 - cold_bonus / 2),
                        ("high_retrofitted", 0.26 + cold_bonus / 2),
                        ("basic", 0.12),
                    ],
                )
            elif draft_year >= 1990:
                insulation = weighted_choice(
                    rng,
                    [
                        ("basic", 0.45),
                        ("modern_standard", 0.32),
                        ("high_retrofitted", 0.13 + cold_bonus),
                        ("none", max(0.03, 0.10 - cold_bonus)),
                    ],
                )
            else:
                insulation = weighted_choice(
                    rng,
                    [
                        ("none", max(0.10, 0.34 - cold_bonus)),
                        ("basic", 0.42),
                        ("high_retrofitted", 0.18 + cold_bonus),
                        ("modern_standard", 0.06),
                    ],
                )

            (
                heating_type,
                weather_auto,
                schedule,
                has_meter,
                boundary,
                scope,
                payment_scheme,
            ) = _sample_heating_and_metering_v2(
                object_type, archetype, draft_year, insulation, rng
            )

            (
                rooms,
                total_area,
                heated_area,
                avg_height,
                total_volume,
                heated_volume,
                floors,
                build_year,
                dominant_emitter,
                heater_units,
            ) = _sample_rooms_and_geometry(
                branch_id,
                object_type,
                archetype,
                has_vestibule == SYNTHETIC_TRUE_TOKEN,
                vestibule_heated,
                heating_type,
                rng,
                config,
            )
            all_rooms.extend(rooms)

            if (
                rng.random() < config.new_branch_share
                and has_meter
                and boundary == "branch_individual"
                and scope == "heating_only"
            ):
                active_from = rng.choice(new_branch_dates)
            else:
                active_from = config.start_date

            if placement == "detached":
                branch_on_top_floor = NOT_APPLICABLE_TOKEN
                roof_in_envelope = SYNTHETIC_TRUE_TOKEN
            else:
                on_top = rng.random() < (0.28 if floors <= 5 else 0.16)
                branch_on_top_floor = SYNTHETIC_TRUE_TOKEN if on_top else SYNTHETIC_FALSE_TOKEN
                roof_in_envelope = SYNTHETIC_TRUE_TOKEN if on_top else SYNTHETIC_FALSE_TOKEN

            has_overhaul = (
                SYNTHETIC_TRUE_TOKEN
                if (build_year <= 2005 and rng.random() < 0.38)
                else SYNTHETIC_FALSE_TOKEN
            )
            if has_overhaul == SYNTHETIC_TRUE_TOKEN:
                ov_low = min(2022, build_year + 8)
                last_overhaul_year = str(rng.randint(ov_low, 2022))
            else:
                last_overhaul_year = NOT_APPLICABLE_TOKEN

            cooled_area = (
                quantize_decimal(float(total_area) * rng.uniform(0.35, 0.90), config.area_decimals)
                if (object_type != WAREHOUSE_OBJECT_TYPE and rng.random() < 0.55)
                else Decimal("0.0")
            )

            insulation_material = (
                "none"
                if insulation == "none"
                else weighted_choice(
                    rng,
                    [("mineral_wool", 0.52), ("eps_foam", 0.24), ("pir_pur", 0.16), ("wood_fiber", 0.08)],
                )
            )

            perimeter = 4.0 * math.sqrt(float(total_area))
            facade_mult = 1.0 if placement == "detached" else rng.uniform(0.32, 0.58)
            facade_area = quantize_decimal(
                max(8.0, perimeter * float(avg_height) * facade_mult), config.area_decimals
            )
            if object_type == WAREHOUSE_OBJECT_TYPE:
                glazing_ratio = quantize_decimal(
                    rng.choice([0.0, rng.uniform(0.04, 0.16)]), config.glazing_decimals
                )
            else:
                glazing_ratio = quantize_decimal(rng.uniform(0.12, 0.42), config.glazing_decimals)

            if glazing_ratio == Decimal("0.000"):
                window_type = NOT_APPLICABLE_TOKEN
                window_airtightness = NOT_APPLICABLE_TOKEN
            else:
                if insulation in ("modern_standard", "high_retrofitted") or build_year >= 2008:
                    window_type = weighted_choice(
                        rng,
                        [
                            ("pvc_triple_energy_saving", 0.48 + cold_bonus),
                            ("pvc_double_pane", 0.47 - cold_bonus),
                            ("old_wood_double", 0.05),
                        ],
                    )
                    window_airtightness = weighted_choice(
                        rng, [("tight", 0.55), ("standard", 0.40), ("poor", 0.05)]
                    )
                else:
                    window_type = weighted_choice(
                        rng,
                        [
                            ("pvc_double_pane", 0.56),
                            ("old_wood_double", 0.34),
                            ("pvc_triple_energy_saving", 0.10 + cold_bonus),
                        ],
                    )
                    window_airtightness = weighted_choice(
                        rng, [("standard", 0.48), ("poor", 0.34), ("tight", 0.18)]
                    )

            door_airtightness = weighted_choice(
                rng, [("standard", 0.54), ("tight", 0.24), ("poor", 0.22)]
            )

            if placement == "detached":
                adjacent = NOT_APPLICABLE_TOKEN
            else:
                adjacent = weighted_choice(
                    rng,
                    [
                        ("heated_above_and_sides", 0.52),
                        ("heated_sides_only", 0.20),
                        ("heated_above_only", 0.16),
                        ("partial_heated_neighbors", 0.12),
                    ],
                )

            if roof_in_envelope == SYNTHETIC_FALSE_TOKEN:
                roof_material = NO_ROOF_TOKEN
                roof_insulated = NOT_APPLICABLE_TOKEN
            else:
                roof_material = (
                    weighted_choice(rng, [("sandwich_roof", 0.55), ("metal_profile", 0.35), ("rolled_bitumen", 0.10)])
                    if object_type == WAREHOUSE_OBJECT_TYPE
                    else weighted_choice(
                        rng,
                        [
                            ("metal_profile", 0.34),
                            ("rolled_bitumen", 0.28),
                            ("slate_shingle", 0.18),
                            ("concrete_slab", 0.12),
                            ("sandwich_roof", 0.08),
                        ],
                    )
                )
                roof_insulated = (
                    weighted_choice(rng, [("yes", 0.55), ("partial", 0.30), ("no", 0.15)])
                    if insulation != "none"
                    else weighted_choice(rng, [("no", 0.65), ("partial", 0.25), ("yes", 0.10)])
                )

            floor_material = (
                weighted_choice(rng, [("concrete_on_ground", 0.65), ("reinforced_slab", 0.35)])
                if object_type == WAREHOUSE_OBJECT_TYPE
                else weighted_choice(
                    rng,
                    [
                        ("reinforced_slab", 0.44),
                        ("concrete_on_ground", 0.28),
                        ("wood_joist", 0.16),
                        ("composite_insulated", 0.12),
                    ],
                )
            )
            floor_insulated = (
                weighted_choice(rng, [("yes", 0.45), ("partial", 0.35), ("no", 0.20)])
                if insulation != "none"
                else weighted_choice(rng, [("no", 0.55), ("partial", 0.30), ("yes", 0.15)])
            )
            thermal_bridges = weighted_choice(
                rng,
                [("low", 0.28), ("moderate", 0.48), ("high", 0.24)]
                if insulation != "high_retrofitted"
                else [("low", 0.62), ("moderate", 0.32), ("high", 0.06)],
            )

            if object_type == WAREHOUSE_OBJECT_TYPE:
                gate_count = rng.choices([0, 1, 2, 3, 4], weights=[0.24, 0.30, 0.26, 0.14, 0.06], k=1)[0]
            elif object_type in ("district_hub", "urban_main") and placement == "detached" and rng.random() < 0.22:
                gate_count = rng.choice([1, 2])
            else:
                gate_count = 0

            gate_total_area = (
                quantize_decimal(gate_count * rng.uniform(7.5, 13.5), 2)
                if gate_count > 0
                else Decimal("0.00")
            )
            exterior_door_count = (
                rng.randint(2, 4) if object_type in ("urban_main", "district_hub", WAREHOUSE_OBJECT_TYPE) else rng.randint(1, 2)
            )
            exterior_door_area = quantize_decimal(exterior_door_count * rng.uniform(2.0, 3.2), 2)
            gates_included = (
                SYNTHETIC_TRUE_TOKEN if (gate_count > 0 and rng.random() < 0.70) else SYNTHETIC_FALSE_TOKEN
            )

            curtain_prob = 0.72 if gate_count > 0 else (0.35 if object_type in ("urban_main", "urban_standard") else 0.10)
            has_curtain = SYNTHETIC_TRUE_TOKEN if rng.random() < curtain_prob else SYNTHETIC_FALSE_TOKEN
            if has_curtain == SYNTHETIC_TRUE_TOKEN:
                curtain_operational = SYNTHETIC_TRUE_TOKEN if rng.random() < 0.84 else SYNTHETIC_FALSE_TOKEN
                curtain_power = quantize_decimal(
                    rng.uniform(9.0, 28.0) if gate_count > 0 else rng.uniform(3.0, 12.0),
                    config.power_decimals,
                )
            else:
                curtain_operational = NOT_APPLICABLE_TOKEN
                curtain_power = Decimal("0.00")

            if heating_type in ("own_boiler_gas", "own_boiler_solid_fuel"):
                boiler_count = rng.choices([1, 2, 3], weights=[0.42, 0.44, 0.14], k=1)[0]
                if heating_type == "own_boiler_gas":
                    fuel_type = weighted_choice(rng, [("natural_gas", 0.85), ("lpg", 0.15)])
                    b_type_opts = [("gas_condensing", 0.42), ("gas_atmospheric", 0.58)]
                    eff_range = (86.0, 96.0)
                else:
                    fuel_type = weighted_choice(rng, [("coal", 0.58), ("wood_pellets", 0.42)])
                    b_type_opts = [("solid_manual", 0.60), ("solid_pellet", 0.40)]
                    eff_range = (72.0, 88.0)

                underheat_cap = rng.uniform(0.68, 0.82) if rng.random() < 0.06 else rng.uniform(1.18, 1.55)
                design_kw = max(8.0, float(heated_volume) * 0.048 * underheat_cap)
                shares = [rng.uniform(0.8, 1.2) for _ in range(boiler_count)]
                share_sum = sum(shares)
                branch_boilers: list[BoilerRecordV2] = []
                for s in shares:
                    b_id = f"BLR-{boiler_counter:05d}"
                    boiler_counter += 1
                    b_type = weighted_choice(rng, b_type_opts)
                    r_kw = quantize_decimal(max(5.0, design_kw * (s / share_sum)), config.power_decimals)
                    eff = quantize_decimal(rng.uniform(*eff_range), 1)
                    branch_boilers.append(
                        BoilerRecordV2(
                            boiler_id=b_id,
                            branch_id=branch_id,
                            boiler_type=b_type,
                            rated_power_kw=r_kw,
                            efficiency_pct=eff,
                        )
                    )
                all_boilers.extend(branch_boilers)
                boiler_total_power = quantize_decimal(
                    sum(b.rated_power_kw for b in branch_boilers), config.power_decimals
                )
                weighted_eff = float(
                    sum(b.rated_power_kw * b.efficiency_pct for b in branch_boilers) / boiler_total_power
                )
            else:
                fuel_type = NOT_APPLICABLE_TOKEN
                boiler_count = 0
                boiler_total_power = Decimal("0.00")
                weighted_eff = 100.0
                underheat_cap = 1.35

            zonal_control = (
                SYNTHETIC_TRUE_TOKEN
                if (build_year >= 2005 or has_overhaul == SYNTHETIC_TRUE_TOKEN or rng.random() < 0.30)
                else SYNTHETIC_FALSE_TOKEN
            )
            if heating_type == "electric_only":
                hydraulic_balancing = NOT_APPLICABLE_TOKEN
                pipe_insulation = NOT_APPLICABLE_TOKEN
            else:
                hydraulic_balancing = (
                    SYNTHETIC_TRUE_TOKEN
                    if (build_year >= 2005 or has_overhaul == SYNTHETIC_TRUE_TOKEN or rng.random() < 0.38)
                    else SYNTHETIC_FALSE_TOKEN
                )
                pipe_insulation = weighted_choice(rng, [("good", 0.42), ("partial", 0.38), ("none", 0.20)])

            if object_type == WAREHOUSE_OBJECT_TYPE:
                target_temp = quantize_decimal(rng.uniform(15.0, 17.5), config.temp_decimals)
            elif object_type in ("rural_small", "rural_standard"):
                target_temp = quantize_decimal(rng.uniform(18.5, 21.0), config.temp_decimals)
            else:
                target_temp = quantize_decimal(rng.uniform(19.5, 22.0), config.temp_decimals)

            eff_factor = max(0.84, min(1.18, math.exp(rng.gauss(0.0, 0.060))))
            bldg_mult = (
                rng.uniform(7.5, 16.0) * max(1.0, floors / 2.2)
                if boundary == "whole_building_shared"
                else 1.0
            )
            init_reading = quantize_decimal(rng.uniform(180.0, 3200.0), config.reading_decimals)

            passports.append(
                BranchPassportV2(
                    branch_id=branch_id,
                    filial_id=region_meta.filial_id,
                    filial_name=region_meta.filial_name,
                    location_id=loc.location_id,
                    missingness_profile=loc.missingness_profile,
                    synthetic_address=address,
                    active_from=active_from,
                    object_type=object_type,
                    placement_type=placement,
                    building_archetype=archetype,
                    total_area_m2=total_area,
                    heated_area_m2=heated_area,
                    avg_ceiling_height_m=avg_height,
                    total_volume_m3=total_volume,
                    heated_volume_m3=heated_volume,
                    building_floors=floors,
                    branch_on_top_floor=branch_on_top_floor,
                    build_year=build_year,
                    has_major_overhaul=has_overhaul,
                    last_overhaul_year=last_overhaul_year,
                    cooled_area_m2=cooled_area,
                    wall_material=wall,
                    insulation_level=insulation,
                    insulation_material=insulation_material,
                    window_type=window_type,
                    adjacent_heated_spaces=adjacent,
                    facade_area_m2=facade_area,
                    facade_glazing_ratio=glazing_ratio,
                    door_airtightness=door_airtightness,
                    window_airtightness=window_airtightness,
                    roof_in_thermal_envelope=roof_in_envelope,
                    roof_material=roof_material,
                    roof_insulated=roof_insulated,
                    floor_material=floor_material,
                    floor_insulated=floor_insulated,
                    thermal_bridges_level=thermal_bridges,
                    has_vestibule=has_vestibule,
                    vestibule_state=vestibule_state,
                    vestibule_heated=vestibule_heated,
                    gate_count=gate_count,
                    gate_total_area_m2=gate_total_area,
                    exterior_door_count=exterior_door_count,
                    exterior_door_total_area_m2=exterior_door_area,
                    gates_included_in_door_minutes=gates_included,
                    has_heat_curtain=has_curtain,
                    curtain_operational=curtain_operational,
                    curtain_installed_power_kw=curtain_power,
                    heating_type=heating_type,
                    weather_automation=weather_auto,
                    weekly_schedule=schedule,
                    fuel_type=fuel_type,
                    boiler_count=boiler_count,
                    boiler_total_power_kw=boiler_total_power,
                    heater_units_count=heater_units,
                    dominant_emitter_type=dominant_emitter,
                    zonal_control_capable=zonal_control,
                    hydraulic_balancing_present=hydraulic_balancing,
                    pipe_insulation_state=pipe_insulation,
                    target_indoor_temp_c=target_temp,
                    has_meter=has_meter,
                    accounting_boundary=boundary,
                    meter_scope=scope,
                    payment_scheme=payment_scheme,
                    individual_efficiency_factor=eff_factor,
                    building_area_multiplier=bldg_mult,
                    initial_reading_gcal=init_reading,
                    boiler_weighted_efficiency=weighted_eff,
                    underheat_cap_factor=underheat_cap,
                )
            )
    return passports, all_rooms, all_boilers


def _smooth_active_flags(flags: list[bool], min_gap: int = 21) -> list[bool]:
    res = list(flags)
    n = len(res)
    idx = 0
    while idx < n:
        if not res[idx]:
            end = idx
            while end < n and not res[end]:
                end += 1
            if 0 < idx and end < n and (end - idx) < min_gap:
                for k in range(idx, end):
                    res[k] = True
            idx = end
        else:
            idx += 1
    idx = 0
    while idx < n:
        if res[idx]:
            end = idx
            while end < n and res[end]:
                end += 1
            if 0 < idx and end < n and (end - idx) < 10:
                for k in range(idx, end):
                    res[k] = False
            idx = end
        else:
            idx += 1
    return res


def generate_weather_and_seasons_v2(
    locations: tuple[LocationSeed, ...],
    config: DatasetV2Config,
    rng: random.Random,
    daily_adjustments: dict[tuple[str, date], float] | None = None,
) -> tuple[dict[tuple[str, date], WeatherDayV2], list[HeatingSeasonV2]]:
    dates = iter_dates(config.start_date, config.end_date)
    adjustments = daily_adjustments or {}
    weather_map: dict[tuple[str, date], WeatherDayV2] = {}
    seasons: list[HeatingSeasonV2] = []

    for loc in locations:
        year_offsets = {
            2023: rng.uniform(-0.6, 0.6),
            2024: rng.uniform(-0.6, 0.6),
            2025: rng.uniform(-0.6, 0.6),
        }
        synoptic_anomaly = rng.gauss(0.0, 2.0)
        raw_means: list[float] = []
        raw_mins: list[float] = []
        raw_maxs: list[float] = []

        for day_value in dates:
            day_of_year = day_value.timetuple().tm_yday
            seasonal = (
                loc.annual_mean_temp_c
                - loc.annual_temp_amp_c * math.cos(2.0 * math.pi * (day_of_year - 20) / 365.25)
                + year_offsets[day_value.year]
            )
            synoptic_anomaly = 0.80 * synoptic_anomaly + rng.gauss(0.0, 2.1)
            t_m = seasonal + synoptic_anomaly + adjustments.get((loc.location_id, day_value), 0.0)
            half_spread = rng.uniform(2.0, 5.5) * (0.85 if 4 <= day_value.month <= 9 else 0.70)
            low_off = half_spread * rng.uniform(0.75, 1.25)
            high_off = half_spread * rng.uniform(0.75, 1.25)
            raw_means.append(t_m)
            raw_mins.append(t_m - low_off)
            raw_maxs.append(t_m + high_off)

        t_means = [quantize_decimal(v, config.temp_decimals) for v in raw_means]
        t_mins = [min(t_means[i], quantize_decimal(raw_mins[i], config.temp_decimals)) for i in range(len(dates))]
        t_maxs = [max(t_means[i], quantize_decimal(raw_maxs[i], config.temp_decimals)) for i in range(len(dates))]

        raw_flags: list[bool] = []
        heating_on = t_means[0] <= config.heating_season_threshold_c
        for idx, day_value in enumerate(dates):
            window_start = max(0, idx - 4)
            rolling_mean = sum(float(t) for t in t_means[window_start : idx + 1]) / (idx - window_start + 1)
            month = day_value.month
            if month == 7 and loc.annual_mean_temp_c > -5.0:
                heating_on = False
            elif month in (6, 8) and loc.annual_mean_temp_c > 0.0 and rolling_mean > 7.5:
                heating_on = False
            elif heating_on and month in (3, 4, 5, 6, 7) and rolling_mean > float(config.heating_season_threshold_c):
                heating_on = False
            elif (
                not heating_on
                and month in (8, 9, 10, 11, 12)
                and rolling_mean <= float(config.heating_season_threshold_c) - 0.5
            ):
                heating_on = True
            elif month in (1, 2, 12):
                heating_on = True
            raw_flags.append(heating_on)

        active_flags = _smooth_active_flags(raw_flags)
        season_ids: list[str] = [NOT_APPLICABLE_TOKEN] * len(dates)
        season_counter = 1
        idx = 0
        while idx < len(dates):
            if active_flags[idx]:
                end_idx = idx
                while end_idx < len(dates) and active_flags[end_idx]:
                    end_idx += 1
                s_id = f"{loc.location_id}-S{season_counter:02d}"
                season_counter += 1
                for k in range(idx, end_idx):
                    season_ids[k] = s_id
                s_start = (
                    date(2022, 9, 25) + timedelta(days=rng.randint(0, 22))
                    if idx == 0
                    else dates[idx]
                )
                if end_idx == len(dates):
                    s_end_str = ""
                    s_dur_str = ""
                else:
                    s_end = dates[end_idx]
                    s_end_str = s_end.isoformat()
                    s_dur_str = str((s_end - s_start).days)
                seasons.append(
                    HeatingSeasonV2(
                        season_id=s_id,
                        location_id=loc.location_id,
                        season_start_date=s_start.isoformat(),
                        season_end_date=s_end_str,
                        season_duration_days=s_dur_str,
                    )
                )
                idx = end_idx
            else:
                idx += 1

        for idx, day_value in enumerate(dates):
            t_dec = t_means[idx]
            hdd_dec = quantize_decimal(max(Decimal("0.0"), config.hdd_base_temp_c - t_dec), config.temp_decimals)
            weather_map[(loc.location_id, day_value)] = WeatherDayV2(
                location_id=loc.location_id,
                date_value=day_value,
                t_mean_c=t_dec,
                t_min_c=t_mins[idx],
                t_max_c=t_maxs[idx],
                hdd_18=hdd_dec,
                heating_season_active=active_flags[idx],
                season_id=season_ids[idx],
            )

    return weather_map, seasons


def build_operation_months_v2(
    passports: list[BranchPassportV2],
    config: DatasetV2Config,
    rng: random.Random,
    closure_events: dict[tuple[str, str], int] | None = None,
) -> list[OperationMonthV2]:
    closures = closure_events or {}
    boundaries = build_month_boundaries(config.start_date, config.end_date)
    records: list[OperationMonthV2] = []

    for branch in passports:
        base_door_min = float(branch.exterior_door_count) * rng.uniform(22.0, 88.0)
        if branch.gates_included_in_door_minutes == SYNTHETIC_TRUE_TOKEN:
            base_door_min += float(branch.gate_count) * rng.uniform(28.0, 130.0)
        max_doors = branch.exterior_door_count + (
            branch.gate_count if branch.gates_included_in_door_minutes == SYNTHETIC_TRUE_TOKEN else 0
        )
        max_minutes = 1440.0 * max_doors

        for m_start in boundaries[:-1]:
            if m_start < branch.active_from:
                continue
            ym = f"{m_start.year:04d}-{m_start.month:02d}"
            sched_h = scheduled_month_hours(m_start.year, m_start.month, branch.weekly_schedule)
            op_hours = closures.get((branch.branch_id, ym), sched_h)
            if op_hours == 0:
                door_min = Decimal("0.0")
            else:
                seasonal_activity = 1.08 if 3 <= m_start.month <= 10 else 0.94
                raw_min = min(max_minutes, base_door_min * seasonal_activity * rng.uniform(0.88, 1.12))
                door_min = quantize_decimal(max(0.0, raw_min), 1)
            records.append(
                OperationMonthV2(
                    branch_id=branch.branch_id,
                    month=ym,
                    operating_hours=op_hours,
                    door_open_minutes_per_day=door_min,
                )
            )
    return records


def compute_daily_heat_and_temps(
    branch: BranchPassportV2,
    weather_day: WeatherDayV2,
    door_open_minutes_per_day: float,
    *,
    month_noise: float = 1.0,
    overheat_multiplier: float = 0.0,
    supply_cap_ratio: float = 1.0,
    max_daily_supply_gcal: float | None = None,
) -> tuple[float, float, float, float, float]:
    spec = _ARCHETYPE_SPECS[branch.building_archetype]
    base_k = float(spec["base_k"])
    vol_factor = (float(branch.heated_volume_m3) / (float(branch.heated_area_m2) * 2.85)) ** 0.45
    insul_mult = _INSULATION_MULTIPLIER[branch.insulation_level]
    win_mult = _WINDOW_MULTIPLIER[branch.window_type]
    adj_mult = _ADJACENT_MULTIPLIER[branch.adjacent_heated_spaces]
    sched_mult = _SCHEDULE_MULTIPLIER[branch.weekly_schedule]
    roof_mult = _ROOF_INSUL_MULTIPLIER[branch.roof_insulated] if branch.roof_in_thermal_envelope == SYNTHETIC_TRUE_TOKEN else 0.92
    floor_mult = _FLOOR_INSUL_MULTIPLIER[branch.floor_insulated]
    bridge_mult = _BRIDGE_MULTIPLIER[branch.thermal_bridges_level]
    glazing_mult = 0.94 + 0.36 * float(branch.facade_glazing_ratio)
    pipe_mult = _PIPE_INSUL_MULTIPLIER[branch.pipe_insulation_state]
    overhaul_mult = 0.92 if branch.has_major_overhaul == SYNTHETIC_TRUE_TOKEN else 1.00
    control_mult = 0.96 if branch.zonal_control_capable == SYNTHETIC_TRUE_TOKEN else 1.00
    balance_mult = 0.97 if branch.hydraulic_balancing_present == SYNTHETIC_TRUE_TOKEN else 1.00

    k_envelope = (
        base_k
        * vol_factor
        * insul_mult
        * win_mult
        * adj_mult
        * sched_mult
        * roof_mult
        * floor_mult
        * bridge_mult
        * glazing_mult
        * pipe_mult
        * overhaul_mult
        * control_mult
        * balance_mult
        * _ROOF_MATERIAL_MULTIPLIER[branch.roof_material]
        * _FLOOR_MATERIAL_MULTIPLIER[branch.floor_material]
        * _INSULATION_MATERIAL_MULTIPLIER[branch.insulation_material]
        * branch.individual_efficiency_factor
    )
    effective_area = float(branch.heated_area_m2) * branch.building_area_multiplier

    door_air_m = _AIRTIGHTNESS_MULTIPLIER[branch.door_airtightness]
    win_air_m = _AIRTIGHTNESS_MULTIPLIER[branch.window_airtightness]
    vestibule_m = _VESTIBULE_MULTIPLIER[branch.vestibule_state]
    if branch.vestibule_heated == SYNTHETIC_TRUE_TOKEN:
        vestibule_m *= 0.95
    opening_scale = (float(branch.exterior_door_total_area_m2) + float(branch.gate_total_area_m2)) / max(
        10.0, float(branch.heated_area_m2)
    )
    door_loss_ratio = 0.0028 * door_open_minutes_per_day * (0.45 + 1.8 * opening_scale) * vestibule_m
    if branch.curtain_operational == SYNTHETIC_TRUE_TOKEN and float(branch.curtain_installed_power_kw) > 0:
        curtain_shield = min(0.55, 0.18 + 0.015 * float(branch.curtain_installed_power_kw))
        door_loss_ratio *= 1.0 - curtain_shield

    k_infiltration = 0.18 * k_envelope * (0.65 * door_air_m + 0.35 * win_air_m) + k_envelope * door_loss_ratio

    target_c = float(branch.target_indoor_temp_c)
    t_out = float(weather_day.t_mean_c)
    daily_demand = 0.0
    if weather_day.heating_season_active:
        delta_t = max(0.0, target_c - t_out)
        if branch.weather_automation == "yes":
            auto_factor = 0.94 if t_out < -5.0 else 0.97
            eff_dt = delta_t * auto_factor
        else:
            eff_dt = max(delta_t, target_c - 0.5 * t_out) * 1.06 if t_out > 0.0 else delta_t * 1.02
        daily_demand = effective_area * (k_envelope + k_infiltration) * eff_dt

    dhw_daily = 0.0
    if branch.meter_scope == "heating_and_dhw":
        dhw_daily = max(0.003, 0.000055 * effective_area * sched_mult) * (1.15 if t_out < 0.0 else 0.95)

    daily_demand_with_noise = daily_demand * month_noise
    daily_cap = math.inf
    if branch.boiler_count > 0 and float(branch.boiler_total_power_kw) > 0:
        daily_cap = (
            float(branch.boiler_total_power_kw)
            * 24.0
            * _KWH_TO_GCAL
            * (branch.boiler_weighted_efficiency / 100.0)
        )
    if supply_cap_ratio < 1.0 and daily_demand_with_noise > 0:
        daily_cap = min(daily_cap, daily_demand_with_noise * supply_cap_ratio)
    if max_daily_supply_gcal is not None:
        daily_cap = min(daily_cap, max_daily_supply_gcal)

    requested_heat = daily_demand_with_noise * (1.0 + max(0.0, overheat_multiplier))
    delivered_heat = min(requested_heat, daily_cap)
    total_delivered = delivered_heat + dhw_daily * month_noise

    if not weather_day.heating_season_active:
        work_temp = max(target_c, t_out * 0.65 + 7.5)
        nonwork_temp = work_temp - 0.5
    elif daily_demand_with_noise > 1e-9 and delivered_heat < daily_demand_with_noise * 0.995:
        ratio = delivered_heat / daily_demand_with_noise
        work_temp = max(5.0, t_out + ratio * (target_c - t_out))
        nonwork_temp = max(4.0, work_temp - 1.8)
    elif delivered_heat > daily_demand_with_noise and daily_demand_with_noise > 1e-9:
        delivered_excess_ratio = delivered_heat / daily_demand_with_noise - 1.0
        work_temp = min(28.5, target_c + 2.2 * min(1.5, delivered_excess_ratio))
        nonwork_temp = work_temp - 1.0
    else:
        work_temp = target_c
        nonwork_temp = target_c - 1.9

    return total_delivered, daily_demand_with_noise + dhw_daily * month_noise, work_temp, nonwork_temp, daily_demand


def compute_branch_telemetry_v2(
    branch: BranchPassportV2,
    rooms_by_branch: dict[str, list[RoomRecordV2]],
    weather_map: dict[tuple[str, date], WeatherDayV2],
    op_by_branch_month: dict[tuple[str, str], OperationMonthV2],
    config: DatasetV2Config,
    rng: random.Random,
    *,
    overheating_events: dict[tuple[str, date], float] | None = None,
    underheating_events: dict[tuple[str, date], float] | None = None,
) -> tuple[dict[date, Decimal], dict[date, Decimal], list[RoomTempRecordV2]]:
    boundaries = build_month_boundaries(branch.active_from, config.end_date)
    over_events = overheating_events or {}
    under_events = underheating_events or {}

    actual_monthly: dict[date, Decimal] = {}
    counterfactual_monthly: dict[date, Decimal] = {}
    room_temps: list[RoomTempRecordV2] = []
    temp_idx = 1

    heated_rooms = [r for r in rooms_by_branch.get(branch.branch_id, []) if r.heated_share > Decimal("0.00")]

    for m_idx in range(len(boundaries) - 1):
        m_start = boundaries[m_idx]
        m_end = boundaries[m_idx + 1]
        ym = f"{m_start.year:04d}-{m_start.month:02d}"
        op = op_by_branch_month[(branch.branch_id, ym)]
        door_min = float(op.door_open_minutes_per_day)
        month_noise = rng.uniform(0.96, 1.04)
        over_mult = over_events.get((branch.branch_id, m_start), 0.0)
        cap_ratio = under_events.get((branch.branch_id, m_start), 1.0)

        act_sum = 0.0
        cf_sum = 0.0
        work_t_sum = 0.0
        nonwork_t_sum = 0.0
        day_list = iter_dates(m_start, m_end)

        for day_value in day_list:
            w_day = weather_map[(branch.location_id, day_value)]
            delivered, cf_day, wt, nwt, _ = compute_daily_heat_and_temps(
                branch,
                w_day,
                door_min,
                month_noise=month_noise,
                overheat_multiplier=over_mult,
                supply_cap_ratio=cap_ratio,
            )
            act_sum += delivered
            cf_sum += cf_day
            work_t_sum += wt
            nonwork_t_sum += nwt

        actual_monthly[m_start] = quantize_decimal(max(0.0, act_sum), config.reading_decimals)
        counterfactual_monthly[m_start] = quantize_decimal(max(0.0, cf_sum), config.reading_decimals)

        mean_wt = work_t_sum / len(day_list)
        mean_nwt = nonwork_t_sum / len(day_list)

        if branch.object_type == WAREHOUSE_OBJECT_TYPE or not heated_rooms:
            room_temps.append(
                RoomTempRecordV2(
                    temp_obs_id=f"TMP-{branch.branch_id}-{temp_idx:04d}",
                    branch_id=branch.branch_id,
                    room_id=WAREHOUSE_ROOM_ID,
                    month=ym,
                    target_indoor_temp_c=branch.target_indoor_temp_c,
                    actual_work_temp_c=quantize_decimal(mean_wt + rng.uniform(-0.2, 0.2), config.temp_decimals),
                    actual_nonwork_temp_c=quantize_decimal(mean_nwt + rng.uniform(-0.2, 0.2), config.temp_decimals),
                    measurement_kind=AIR_TEMPERATURE_KIND,
                )
            )
            temp_idx += 1
        else:
            for room in heated_rooms:
                offset = -0.6 if room.room_purpose == "vestibule_room" else (-0.4 if room.is_double_height == SYNTHETIC_TRUE_TOKEN else rng.uniform(-0.25, 0.25))
                room_temps.append(
                    RoomTempRecordV2(
                        temp_obs_id=f"TMP-{branch.branch_id}-{temp_idx:04d}",
                        branch_id=branch.branch_id,
                        room_id=room.room_id,
                        month=ym,
                        target_indoor_temp_c=branch.target_indoor_temp_c,
                        actual_work_temp_c=quantize_decimal(max(4.0, mean_wt + offset), config.temp_decimals),
                        actual_nonwork_temp_c=quantize_decimal(max(3.0, mean_nwt + offset), config.temp_decimals),
                        measurement_kind=AIR_TEMPERATURE_KIND,
                    )
                )
                temp_idx += 1

    return actual_monthly, counterfactual_monthly, room_temps


def build_contracts_and_tariffs_v2(
    passports: list[BranchPassportV2],
    locations_map: dict[str, LocationSeed],
    config: DatasetV2Config,
    rng: random.Random,
    custom_hike_contracts: dict[str, tuple[date, float]] | None = None,
    tariff_change_dates_override: dict[str, date] | None = None,
) -> tuple[list[ContractRecord], list[TariffPeriod]]:
    contracts: list[ContractRecord] = []
    tariffs: list[TariffPeriod] = []
    hikes = custom_hike_contracts or {}
    date_overrides = tariff_change_dates_override or {}
    tariff_counter = 1

    billing_unit_map = {
        "gcal_metered": "Gcal",
        "two_part_gcal": "Gcal_and_month",
        "fixed_rent_all_inclusive": "month_flat",
        "shared_building_unallocated": "unallocated",
        "not_applicable_electric_only": NOT_APPLICABLE_TOKEN,
    }

    for idx, branch in enumerate(passports, start=1):
        contract_id = f"CTR-{idx:04d}"
        c_start = branch.active_from
        c_end = config.end_date
        contracts.append(
            ContractRecord(
                contract_id=contract_id,
                branch_id=branch.branch_id,
                payment_scheme=branch.payment_scheme,
                billing_unit=billing_unit_map[branch.payment_scheme],
                contract_start_date=c_start,
                contract_end_date=c_end,
            )
        )
        loc = locations_map[branch.location_id]
        if branch.payment_scheme in ("not_applicable_electric_only", "shared_building_unallocated"):
            tariffs.append(
                TariffPeriod(
                    tariff_id=f"TRF-{tariff_counter:05d}",
                    contract_id=contract_id,
                    valid_from=c_start,
                    valid_to=c_end,
                    fixed_part_rub_per_month=NOT_APPLICABLE_TOKEN,
                    variable_tariff_rub_per_gcal=NOT_APPLICABLE_TOKEN,
                )
            )
            tariff_counter += 1
            continue

        if branch.payment_scheme == "fixed_rent_all_inclusive":
            base_rent = float(branch.heated_area_m2) * rng.uniform(115.0, 185.0)
            p1_rent = quantize_decimal(base_rent, config.cost_decimals)
            p2_rent = quantize_decimal(base_rent * rng.uniform(1.05, 1.09), config.cost_decimals)
            p3_rent = quantize_decimal(float(p2_rent) * rng.uniform(1.05, 1.09), config.cost_decimals)
            raw_periods = [
                (config.start_date, date(2024, 7, 1), p1_rent, Decimal("0.00")),
                (date(2024, 7, 1), date(2025, 7, 1), p2_rent, Decimal("0.00")),
                (date(2025, 7, 1), c_end, p3_rent, Decimal("0.00")),
            ]
        else:
            base_var = loc.base_tariff_rub_per_gcal * rng.uniform(0.95, 1.05)
            fixed_base = (
                quantize_decimal(float(branch.heated_area_m2) * rng.uniform(16.0, 28.0), config.cost_decimals)
                if branch.payment_scheme == "two_part_gcal"
                else Decimal("0.00")
            )
            if branch.branch_id in hikes:
                hike_date, hike_mult = hikes[branch.branch_id]
                v1 = quantize_decimal(base_var, config.cost_decimals)
                v2 = quantize_decimal(base_var * 1.055, config.cost_decimals)
                v3 = quantize_decimal(float(v2) * hike_mult, config.cost_decimals)
                raw_periods = [
                    (config.start_date, date(2024, 7, 1), fixed_base, v1),
                    (date(2024, 7, 1), hike_date, fixed_base, v2),
                    (hike_date, c_end, fixed_base, v3),
                ]
            else:
                split_1 = date(2024, 7, 1)
                split_2 = date_overrides.get(branch.branch_id, date(2025, 7, 1))
                v1 = quantize_decimal(base_var, config.cost_decimals)
                v2 = quantize_decimal(base_var * rng.uniform(1.05, 1.08), config.cost_decimals)
                v3 = quantize_decimal(float(v2) * rng.uniform(1.05, 1.08), config.cost_decimals)
                f2 = (
                    quantize_decimal(float(fixed_base) * 1.06, config.cost_decimals)
                    if branch.payment_scheme == "two_part_gcal"
                    else Decimal("0.00")
                )
                f3 = (
                    quantize_decimal(float(f2) * 1.06, config.cost_decimals)
                    if branch.payment_scheme == "two_part_gcal"
                    else Decimal("0.00")
                )
                raw_periods = [
                    (config.start_date, split_1, fixed_base, v1),
                    (split_1, split_2, f2, v2),
                    (split_2, c_end, f3, v3),
                ]

        for raw_from, raw_to, f_part, v_part in raw_periods:
            v_from = max(c_start, raw_from)
            v_to = min(c_end, raw_to)
            if v_from >= v_to:
                continue
            tariffs.append(
                TariffPeriod(
                    tariff_id=f"TRF-{tariff_counter:05d}",
                    contract_id=contract_id,
                    valid_from=v_from,
                    valid_to=v_to,
                    fixed_part_rub_per_month=f"{f_part:.2f}",
                    variable_tariff_rub_per_gcal=f"{v_part:.2f}",
                )
            )
            tariff_counter += 1

    return contracts, tariffs


def build_readings_with_missing_gaps_v2(
    meters: list[MeterRecord],
    monthly_consumption: dict[str, dict[date, Decimal]],
    passports_by_id: dict[str, BranchPassportV2],
    tariffs_by_branch: dict[str, list[TariffPeriod]],
    protected_branch_ids: frozenset[str],
    missed_reading_branch_id: str,
    tariff_gap_branch_ids: tuple[str, ...],
    config: DatasetV2Config,
    rng: random.Random,
) -> tuple[dict[str, list[ReadingRecord]], list[dict[str, str]]]:
    readings_by_meter: dict[str, list[ReadingRecord]] = {}
    missing_truth_rows: list[dict[str, str]] = []
    reading_counter = 1
    tariff_gap_set = set(tariff_gap_branch_ids)

    for meter in meters:
        branch = passports_by_id[meter.branch_id]
        boundaries = build_month_boundaries(branch.active_from, config.end_date)
        m_cons = monthly_consumption[meter.branch_id]
        running = branch.initial_reading_gcal
        true_values: list[tuple[date, Decimal]] = [(boundaries[0], running)]
        for idx in range(len(boundaries) - 1):
            m_start = boundaries[idx]
            m_end = boundaries[idx + 1]
            running = quantize_decimal(running + m_cons[m_start], config.reading_decimals)
            true_values.append((m_end, running))

        missing_dates: set[date] = set()
        if meter.branch_id == missed_reading_branch_id and date(2025, 2, 1) in boundaries[1:-1]:
            missing_dates.add(date(2025, 2, 1))
        elif meter.branch_id in tariff_gap_set:
            change_dates = [
                t.valid_from
                for t in tariffs_by_branch[meter.branch_id]
                if branch.active_from < t.valid_from < config.end_date
            ]
            if change_dates:
                missing_dates.add(change_dates[-1])
        elif meter.branch_id not in protected_branch_ids:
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
                missing_truth_rows.append(
                    {
                        "reading_id": rec_id,
                        "meter_id": meter.meter_id,
                        "branch_id": meter.branch_id,
                        "reading_date": r_date.isoformat(),
                        "true_reading_gcal": f"{r_val:.3f}",
                        "prev_month_true_gcal": f"{m_cons[boundaries[idx - 1]]:.3f}",
                        "next_month_true_gcal": f"{m_cons[boundaries[idx]]:.3f}",
                        "scenario_role": (
                            "defense_missed_reading"
                            if meter.branch_id == missed_reading_branch_id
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


def build_heat_intervals_v2(
    meters: list[MeterRecord],
    readings_by_meter: dict[str, list[ReadingRecord]],
    passports_by_id: dict[str, BranchPassportV2],
    contracts_by_branch: dict[str, ContractRecord],
    tariffs_by_contract: dict[str, list[TariffPeriod]],
    weather_map: dict[tuple[str, date], WeatherDayV2],
    config: DatasetV2Config,
) -> list[HeatIntervalRecord]:
    intervals: list[HeatIntervalRecord] = []
    interval_counter = 1

    for meter in meters:
        branch = passports_by_id[meter.branch_id]
        location_id = branch.location_id
        contract = contracts_by_branch[meter.branch_id]
        contract_tariffs = tariffs_by_contract[contract.contract_id]
        valid_readings = [r for r in readings_by_meter[meter.meter_id] if r.reading_status == "valid"]
        valid_readings.sort(key=lambda r: r.reading_date)

        for idx in range(len(valid_readings) - 1):
            r_start = valid_readings[idx]
            r_end = valid_readings[idx + 1]
            start_d = r_start.reading_date
            end_d = r_end.reading_date
            duration_days = (end_d - start_d).days
            months_spanned = count_calendar_months(start_d, end_d)
            start_val = Decimal(r_start.published_reading_gcal)
            end_val = Decimal(r_end.published_reading_gcal)
            delta_gcal = quantize_decimal(end_val - start_val, config.reading_decimals)

            days = iter_dates(start_d, end_d)
            temp_sum = sum(weather_map[(location_id, d)].t_mean_c for d in days)
            hdd_sum = sum(weather_map[(location_id, d)].hdd_18 for d in days)
            avg_temp = quantize_decimal(temp_sum / Decimal(len(days)), 2)
            hdd_total = quantize_decimal(hdd_sum, config.temp_decimals)

            is_comparable = (
                SYNTHETIC_TRUE_TOKEN
                if meter.accounting_boundary == "branch_individual"
                else SYNTHETIC_FALSE_TOKEN
            )
            branch_gcal = f"{delta_gcal:.3f}" if meter.accounting_boundary == "branch_individual" else ""

            cost_rub, cost_status, cost_note = calculate_interval_cost(
                start_d,
                end_d,
                months_spanned,
                delta_gcal,
                meter.accounting_boundary,
                contract.payment_scheme,
                contract_tariffs,
                config,
            )

            intervals.append(
                HeatIntervalRecord(
                    interval_id=f"INT-{interval_counter:06d}",
                    meter_id=meter.meter_id,
                    branch_id=meter.branch_id,
                    location_id=location_id,
                    contract_id=contract.contract_id,
                    start_date=start_d,
                    end_date=end_d,
                    duration_days=duration_days,
                    months_spanned=months_spanned,
                    accounting_boundary=meter.accounting_boundary,
                    meter_scope=meter.meter_scope,
                    is_individual_comparable=is_comparable,
                    heated_area_m2=f"{branch.heated_area_m2:.1f}",
                    avg_temp_c=avg_temp,
                    hdd_18=hdd_total,
                    start_reading_gcal=start_val,
                    end_reading_gcal=end_val,
                    consumption_gcal=delta_gcal,
                    branch_attributed_gcal=branch_gcal,
                    payment_scheme=contract.payment_scheme,
                    cost_rub=cost_rub,
                    cost_status=cost_status,
                    cost_uncertainty_note=cost_note,
                )
            )
            interval_counter += 1

    return intervals
