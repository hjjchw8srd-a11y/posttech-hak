from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import math
import random

from tools.energy_dataset.config import (
    DEFAULT_CONFIG,
    DatasetConfig,
    NOT_APPLICABLE_TOKEN,
    SYNTHETIC_FALSE_TOKEN,
    SYNTHETIC_TRUE_TOKEN,
)
from tools.energy_dataset.geography import LocationSeed


@dataclass(frozen=True)
class BranchFullPassport:
    branch_id: str
    filial_id: str
    filial_name: str
    location_id: str
    missingness_profile: str
    synthetic_address: str
    object_type: str
    placement_type: str
    building_archetype: str
    total_area_m2: Decimal
    heated_area_m2: Decimal
    avg_ceiling_height_m: Decimal
    building_floors: int
    build_year: int
    wall_material: str
    insulation_level: str
    window_type: str
    adjacent_heated_spaces: str
    heating_type: str
    weather_automation: str
    weekly_schedule: str
    has_meter: bool
    accounting_boundary: str
    meter_scope: str
    payment_scheme: str
    individual_efficiency_factor: float
    building_area_multiplier: float
    initial_reading_gcal: Decimal


@dataclass(frozen=True)
class WeatherDay:
    location_id: str
    date_value: date
    t_mean_c: Decimal
    hdd_18: Decimal
    heating_active: bool


@dataclass(frozen=True)
class MeterRecord:
    meter_id: str
    branch_id: str
    accounting_boundary: str
    meter_scope: str
    unit: str
    installed_before_2023: str


@dataclass(frozen=True)
class ContractRecord:
    contract_id: str
    branch_id: str
    payment_scheme: str
    billing_unit: str
    contract_start_date: date
    contract_end_date: date


@dataclass(frozen=True)
class TariffPeriod:
    tariff_id: str
    contract_id: str
    valid_from: date
    valid_to: date
    fixed_part_rub_per_month: str
    variable_tariff_rub_per_gcal: str


@dataclass(frozen=True)
class ReadingRecord:
    reading_id: str
    meter_id: str
    reading_date: date
    true_reading_gcal: Decimal
    published_reading_gcal: str
    reading_status: str


@dataclass(frozen=True)
class HeatIntervalRecord:
    interval_id: str
    meter_id: str
    branch_id: str
    location_id: str
    contract_id: str
    start_date: date
    end_date: date
    duration_days: int
    months_spanned: int
    accounting_boundary: str
    meter_scope: str
    is_individual_comparable: str
    heated_area_m2: str
    avg_temp_c: Decimal
    hdd_18: Decimal
    start_reading_gcal: Decimal
    end_reading_gcal: Decimal
    consumption_gcal: Decimal
    branch_attributed_gcal: str
    payment_scheme: str
    cost_rub: str
    cost_status: str
    cost_uncertainty_note: str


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
        "base_k": 0.000031,
    },
    "embedded_brick_mkd": {
        "placement": "embedded",
        "wall": "brick",
        "floors": (3, 9),
        "years": (1952, 2012),
        "height": (2.80, 3.60),
        "base_k": 0.000030,
    },
    "embedded_monolith_modern": {
        "placement": "embedded",
        "wall": "monolith",
        "floors": (9, 22),
        "years": (2005, 2022),
        "height": (2.90, 3.45),
        "base_k": 0.000024,
    },
    "detached_brick_soviet": {
        "placement": "detached",
        "wall": "brick",
        "floors": (1, 2),
        "years": (1955, 1992),
        "height": (2.85, 3.85),
        "base_k": 0.000033,
    },
    "detached_wood_rural": {
        "placement": "detached",
        "wall": "wood",
        "floors": (1, 1),
        "years": (1950, 2004),
        "height": (2.50, 2.85),
        "base_k": 0.000039,
    },
    "detached_aerated_concrete": {
        "placement": "detached",
        "wall": "aerated_concrete",
        "floors": (1, 2),
        "years": (1996, 2022),
        "height": (2.75, 3.25),
        "base_k": 0.000026,
    },
    "detached_modular_modern": {
        "placement": "detached",
        "wall": "modular_sandwich",
        "floors": (1, 1),
        "years": (2013, 2022),
        "height": (2.70, 3.00),
        "base_k": 0.000027,
    },
}

_INSULATION_MULTIPLIER = {
    "none": 1.28,
    "basic": 1.08,
    "modern_standard": 0.85,
    "high_retrofitted": 0.72,
}

_WINDOW_MULTIPLIER = {
    "old_wood_double": 1.17,
    "pvc_double_pane": 1.00,
    "pvc_triple_energy_saving": 0.88,
}

_ADJACENT_MULTIPLIER = {
    "heated_above_and_sides": 0.76,
    "heated_sides_only": 0.87,
    "heated_above_only": 0.89,
    "partial_heated_neighbors": 0.95,
    NOT_APPLICABLE_TOKEN: 1.22,
}

_SCHEDULE_MULTIPLIER = {
    "daily_8_20": 1.06,
    "mon_sat_8_20": 1.02,
    "mon_fri_9_18": 0.97,
    "rural_5d_short": 0.93,
    "rural_3d_week": 0.88,
}


def quantize_decimal(value: Decimal | float | int, decimals: int) -> Decimal:
    step = Decimal("1") if decimals == 0 else Decimal(f"1e-{decimals}")
    result = Decimal(str(value)).quantize(step, rounding=ROUND_HALF_UP)
    if result == 0:
        return Decimal("0").quantize(step)
    return result


def iter_dates(start_date: date, end_date: date) -> list[date]:
    total_days = (end_date - start_date).days
    return [start_date + timedelta(days=offset) for offset in range(total_days)]


def build_month_boundaries(start_date: date, end_date: date) -> list[date]:
    boundaries: list[date] = []
    current = date(start_date.year, start_date.month, 1)
    while current <= end_date:
        boundaries.append(current)
        if current.month == 12:
            current = date(current.year + 1, 1, 1)
        else:
            current = date(current.year, current.month + 1, 1)
    return boundaries


def count_calendar_months(start_date: date, end_date: date) -> int:
    return (end_date.year - start_date.year) * 12 + (end_date.month - start_date.month)


def weighted_choice(rng: random.Random, options: list[tuple[str, float]]) -> str:
    labels = [item[0] for item in options]
    weights = [item[1] for item in options]
    return rng.choices(labels, weights=weights, k=1)[0]


def allocate_branches_per_location(
    locations: tuple[LocationSeed, ...],
    total_branches: int,
    rng: random.Random,
    min_per_loc: int = 4,
) -> dict[str, int]:
    remaining = total_branches - min_per_loc * len(locations)
    if min_per_loc < 1 or remaining < 0:
        raise ValueError("Invalid minimum branch count per location for this dataset size")
    noisy_weights: dict[str, float] = {}
    for loc in locations:
        noisy_weights[loc.location_id] = max(1.0, loc.base_weight * rng.uniform(0.88, 1.12))
    weight_sum = sum(noisy_weights.values())
    counts: dict[str, int] = {}
    remainders: list[tuple[float, str]] = []
    allocated = 0
    for loc in locations:
        exact_extra = remaining * (noisy_weights[loc.location_id] / weight_sum)
        whole_extra = int(math.floor(exact_extra))
        counts[loc.location_id] = min_per_loc + whole_extra
        allocated += whole_extra
        remainders.append((exact_extra - whole_extra, loc.location_id))
    remainders.sort(key=lambda pair: (-pair[0], pair[1]))
    leftover = remaining - allocated
    for idx in range(leftover):
        loc_id = remainders[idx][1]
        counts[loc_id] += 1
    return counts


def _choose_object_type(settlement_tier: str, rng: random.Random) -> str:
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


def _choose_building_archetype(
    object_type: str, settlement_tier: str, rng: random.Random
) -> str:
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


def _sample_area_and_geometry(
    object_type: str,
    archetype: str,
    rng: random.Random,
    config: DatasetConfig,
) -> tuple[Decimal, Decimal, Decimal, int, int]:
    spec = _ARCHETYPE_SPECS[archetype]
    area_ranges = {
        "urban_main": (190.0, 440.0),
        "district_hub": (150.0, 340.0),
        "urban_standard": (85.0, 205.0),
        "urban_compact": (42.0, 92.0),
        "rural_standard": (52.0, 110.0),
        "rural_small": (26.0, 62.0),
    }
    low_a, high_a = area_ranges[object_type]
    raw_total = rng.uniform(low_a, high_a)
    total_area = quantize_decimal(raw_total, config.area_decimals)
    if spec["placement"] == "embedded":
        heated_ratio = rng.uniform(0.87, 0.98)
    else:
        heated_ratio = rng.uniform(0.76, 0.95)
    heated_area = quantize_decimal(float(total_area) * heated_ratio, config.area_decimals)
    min_heated = Decimal("10.0")
    if heated_area < min_heated:
        heated_area = min(total_area, min_heated)
    if heated_area > total_area:
        heated_area = total_area
    h_low, h_high = spec["height"]
    ceiling_height = quantize_decimal(rng.uniform(h_low, h_high), config.height_decimals)
    f_low, f_high = spec["floors"]
    building_floors = rng.randint(f_low, f_high)
    y_low, y_high = spec["years"]
    build_year = rng.randint(y_low, y_high)
    return total_area, heated_area, ceiling_height, building_floors, build_year


def _sample_envelope(
    archetype: str,
    build_year: int,
    annual_mean_temp_c: float,
    rng: random.Random,
) -> tuple[str, str, str]:
    spec = _ARCHETYPE_SPECS[archetype]
    placement = str(spec["placement"])
    cold_bonus = 0.12 if annual_mean_temp_c < 2.0 else 0.0
    if build_year >= 2010:
        insulation = weighted_choice(
            rng,
            [
                ("modern_standard", 0.62 - cold_bonus / 2),
                ("high_retrofitted", 0.26 + cold_bonus / 2),
                ("basic", 0.12),
            ],
        )
    elif build_year >= 1990:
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

    if insulation in ("modern_standard", "high_retrofitted") or build_year >= 2008:
        window_type = weighted_choice(
            rng,
            [
                ("pvc_triple_energy_saving", 0.48 + cold_bonus),
                ("pvc_double_pane", 0.47 - cold_bonus),
                ("old_wood_double", 0.05),
            ],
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
    return insulation, window_type, adjacent


def _sample_heating_and_metering(
    object_type: str,
    archetype: str,
    build_year: int,
    insulation_level: str,
    rng: random.Random,
) -> tuple[str, str, str, bool, str, str, str]:
    spec = _ARCHETYPE_SPECS[archetype]
    placement = str(spec["placement"])
    if archetype == "detached_modular_modern":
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
            [
                ("central_water", 0.87),
                ("electric_only", 0.07),
                ("own_boiler_gas", 0.06),
            ],
        )

    schedule_map = {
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
    if object_type in ("urban_main", "district_hub"):
        auto_prob += 0.10
    weather_automation = "yes" if rng.random() < auto_prob else "no"

    if placement == "detached":
        if rng.random() < 0.94:
            has_meter = True
            accounting_boundary = "branch_individual"
            meter_scope = "heating_only" if rng.random() < 0.85 else "heating_and_dhw"
            payment_scheme = weighted_choice(
                rng,
                [
                    ("gcal_metered", 0.72),
                    ("two_part_gcal", 0.22),
                    ("fixed_rent_all_inclusive", 0.06),
                ],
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
                [
                    ("gcal_metered", 0.68),
                    ("two_part_gcal", 0.22),
                    ("fixed_rent_all_inclusive", 0.10),
                ],
            )
        elif roll < 0.90:
            has_meter = True
            accounting_boundary = "whole_building_shared"
            meter_scope = "heating_only" if rng.random() < 0.75 else "heating_and_dhw"
            payment_scheme = (
                "shared_building_unallocated"
                if rng.random() < 0.65
                else "fixed_rent_all_inclusive"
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


def generate_full_passports(
    locations: tuple[LocationSeed, ...],
    regions_map: dict[str, object],
    config: DatasetConfig,
    rng: random.Random,
) -> list[BranchFullPassport]:
    loc_counts = allocate_branches_per_location(
        locations, config.total_branches, rng, config.min_branches_per_location
    )
    passports: list[BranchFullPassport] = []
    branch_counter = 1
    for loc in locations:
        region_meta = regions_map[loc.region_code]
        count = loc_counts[loc.location_id]
        for idx in range(count):
            branch_id = f"OPS-{branch_counter:04d}"
            branch_counter += 1
            street = _STREETS[(branch_counter + idx) % len(_STREETS)]
            house_num = rng.randint(1, 148)
            address = f"{loc.settlement_type} {loc.settlement_name}, {street}, усл. д. {house_num}"
            object_type = _choose_object_type(loc.settlement_tier, rng)
            archetype = _choose_building_archetype(object_type, loc.settlement_tier, rng)
            spec = _ARCHETYPE_SPECS[archetype]
            total_area, heated_area, ceiling_height, floors, build_year = _sample_area_and_geometry(
                object_type, archetype, rng, config
            )
            insulation, window_type, adjacent = _sample_envelope(
                archetype, build_year, loc.annual_mean_temp_c, rng
            )
            (
                heating_type,
                weather_auto,
                schedule,
                has_meter,
                boundary,
                scope,
                payment_scheme,
            ) = _sample_heating_and_metering(
                object_type, archetype, build_year, insulation, rng
            )
            eff_factor = max(0.84, min(1.18, math.exp(rng.gauss(0.0, 0.065))))
            bldg_mult = (
                rng.uniform(7.5, 16.0) * max(1.0, floors / 2.2)
                if boundary == "whole_building_shared"
                else 1.0
            )
            init_reading = quantize_decimal(
                rng.uniform(180.0, 3200.0), config.reading_decimals
            )
            passports.append(
                BranchFullPassport(
                    branch_id=branch_id,
                    filial_id=region_meta.filial_id,
                    filial_name=region_meta.filial_name,
                    location_id=loc.location_id,
                    missingness_profile=loc.missingness_profile,
                    synthetic_address=address,
                    object_type=object_type,
                    placement_type=str(spec["placement"]),
                    building_archetype=archetype,
                    total_area_m2=total_area,
                    heated_area_m2=heated_area,
                    avg_ceiling_height_m=ceiling_height,
                    building_floors=floors,
                    build_year=build_year,
                    wall_material=str(spec["wall"]),
                    insulation_level=insulation,
                    window_type=window_type,
                    adjacent_heated_spaces=adjacent,
                    heating_type=heating_type,
                    weather_automation=weather_auto,
                    weekly_schedule=schedule,
                    has_meter=has_meter,
                    accounting_boundary=boundary,
                    meter_scope=scope,
                    payment_scheme=payment_scheme,
                    individual_efficiency_factor=eff_factor,
                    building_area_multiplier=bldg_mult,
                    initial_reading_gcal=init_reading,
                )
            )
    return passports


def generate_weather_series(
    locations: tuple[LocationSeed, ...],
    config: DatasetConfig,
    rng: random.Random,
    daily_adjustments: dict[tuple[str, date], float] | None = None,
    match_nov_2025_to_2024_locs: set[str] | None = None,
) -> dict[tuple[str, date], WeatherDay]:
    dates = iter_dates(config.start_date, config.end_date)
    adjustments = daily_adjustments or {}
    match_nov_locs = match_nov_2025_to_2024_locs or set()
    weather_map: dict[tuple[str, date], WeatherDay] = {}

    for loc in locations:
        year_offsets = {
            2023: rng.uniform(-0.6, 0.6),
            2024: rng.uniform(-0.6, 0.6),
            2025: rng.uniform(-0.6, 0.6),
        }
        synoptic_anomaly = rng.gauss(0.0, 2.0)
        raw_temps: list[float] = []
        for day_value in dates:
            day_of_year = day_value.timetuple().tm_yday
            seasonal = (
                loc.annual_mean_temp_c
                - loc.annual_temp_amp_c * math.cos(2.0 * math.pi * (day_of_year - 20) / 365.25)
                + year_offsets[day_value.year]
            )
            synoptic_anomaly = 0.80 * synoptic_anomaly + rng.gauss(0.0, 2.1)
            temp_c = seasonal + synoptic_anomaly + adjustments.get((loc.location_id, day_value), 0.0)
            raw_temps.append(temp_c)

        if loc.location_id in match_nov_locs:
            date_to_idx = {d: idx for idx, d in enumerate(dates)}
            for day_num in range(1, 31):
                d_2024 = date(2024, 11, day_num)
                d_2025 = date(2025, 11, day_num)
                raw_temps[date_to_idx[d_2025]] = raw_temps[date_to_idx[d_2024]] + rng.uniform(-0.3, 0.3)

        rounded_temps = [quantize_decimal(val, config.temp_decimals) for val in raw_temps]
        heating_on = rounded_temps[0] <= config.heating_season_threshold_c
        for idx, day_value in enumerate(dates):
            window_start = max(0, idx - 4)
            rolling_mean = sum(float(t) for t in rounded_temps[window_start : idx + 1]) / (
                idx - window_start + 1
            )
            month = day_value.month
            if month in (7,) and loc.annual_mean_temp_c > -5.0:
                heating_on = False
            elif month in (6, 8) and loc.annual_mean_temp_c > 0.0 and rolling_mean > 7.5:
                heating_on = False
            elif heating_on and month in (3, 4, 5, 6, 7) and rolling_mean > float(config.heating_season_threshold_c):
                heating_on = False
            elif not heating_on and month in (8, 9, 10, 11, 12) and rolling_mean <= float(config.heating_season_threshold_c) - 0.5:
                heating_on = True
            elif month in (1, 2, 12):
                heating_on = True
            t_dec = rounded_temps[idx]
            hdd_dec = max(Decimal("0.0"), config.hdd_base_temp_c - t_dec)
            hdd_dec = quantize_decimal(hdd_dec, config.temp_decimals)
            weather_map[(loc.location_id, day_value)] = WeatherDay(
                location_id=loc.location_id,
                date_value=day_value,
                t_mean_c=t_dec,
                hdd_18=hdd_dec,
                heating_active=heating_on,
            )

    return weather_map


def compute_branch_monthly_consumption(
    branch: BranchFullPassport,
    weather_map: dict[tuple[str, date], WeatherDay],
    config: DatasetConfig,
    rng: random.Random,
    overheating_events: dict[tuple[str, date], float] | None = None,
) -> tuple[dict[date, Decimal], dict[date, Decimal]]:
    boundaries = build_month_boundaries(config.start_date, config.end_date)
    spec = _ARCHETYPE_SPECS[branch.building_archetype]
    base_k = float(spec["base_k"])
    height_factor = (float(branch.avg_ceiling_height_m) / 2.85) ** 0.55
    insul_mult = _INSULATION_MULTIPLIER[branch.insulation_level]
    win_mult = _WINDOW_MULTIPLIER[branch.window_type]
    adj_mult = _ADJACENT_MULTIPLIER[branch.adjacent_heated_spaces]
    sched_mult = _SCHEDULE_MULTIPLIER[branch.weekly_schedule]

    effective_area = float(branch.heated_area_m2) * branch.building_area_multiplier
    k_eff = base_k * height_factor * insul_mult * win_mult * adj_mult * sched_mult * branch.individual_efficiency_factor

    dhw_daily_base = 0.0
    if branch.meter_scope == "heating_and_dhw":
        dhw_daily_base = max(0.003, 0.000055 * effective_area * sched_mult)

    events = overheating_events or {}
    actual_monthly: dict[date, Decimal] = {}
    counterfactual_monthly: dict[date, Decimal] = {}

    for m_idx in range(len(boundaries) - 1):
        m_start = boundaries[m_idx]
        m_end = boundaries[m_idx + 1]
        month_noise = rng.uniform(0.96, 1.04)
        base_sum = 0.0
        extra_sum = 0.0
        for day_value in iter_dates(m_start, m_end):
            w_day = weather_map[(branch.location_id, day_value)]
            daily_heat = 0.0
            if w_day.heating_active:
                t_val = float(w_day.t_mean_c)
                hdd_val = float(w_day.hdd_18)
                if branch.weather_automation == "yes":
                    auto_factor = 0.94 if t_val < -5.0 else 0.97
                    effective_hdd = hdd_val * auto_factor
                else:
                    if t_val > 0.0:
                        effective_hdd = max(hdd_val, 18.0 - 0.5 * t_val) * 1.06
                    else:
                        effective_hdd = hdd_val * 1.02
                daily_heat = effective_area * k_eff * effective_hdd
            daily_dhw = 0.0
            if dhw_daily_base > 0.0:
                cold_water_boost = 1.15 if w_day.t_mean_c < Decimal("0.0") else 0.95
                daily_dhw = dhw_daily_base * cold_water_boost
            daily_total = (daily_heat + daily_dhw) * month_noise
            base_sum += daily_total
            extra_multiplier = events.get((branch.branch_id, m_start), 0.0)
            if extra_multiplier > 0.0:
                extra_sum += daily_total * extra_multiplier

        cf_dec = quantize_decimal(max(0.0, base_sum), config.reading_decimals)
        act_dec = quantize_decimal(max(0.0, base_sum + extra_sum), config.reading_decimals)
        counterfactual_monthly[m_start] = cf_dec
        actual_monthly[m_start] = act_dec

    return actual_monthly, counterfactual_monthly


def build_contracts_and_tariffs(
    passports: list[BranchFullPassport],
    locations_map: dict[str, LocationSeed],
    config: DatasetConfig,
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
        contracts.append(
            ContractRecord(
                contract_id=contract_id,
                branch_id=branch.branch_id,
                payment_scheme=branch.payment_scheme,
                billing_unit=billing_unit_map[branch.payment_scheme],
                contract_start_date=config.start_date,
                contract_end_date=config.end_date,
            )
        )
        loc = locations_map[branch.location_id]
        if branch.payment_scheme in ("not_applicable_electric_only", "shared_building_unallocated"):
            tariffs.append(
                TariffPeriod(
                    tariff_id=f"TRF-{tariff_counter:05d}",
                    contract_id=contract_id,
                    valid_from=config.start_date,
                    valid_to=config.end_date,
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
            periods = [
                (config.start_date, date(2024, 7, 1), p1_rent, Decimal("0.00")),
                (date(2024, 7, 1), date(2025, 7, 1), p2_rent, Decimal("0.00")),
                (date(2025, 7, 1), config.end_date, p3_rent, Decimal("0.00")),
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
                periods = [
                    (config.start_date, date(2024, 7, 1), fixed_base, v1),
                    (date(2024, 7, 1), hike_date, fixed_base, v2),
                    (hike_date, config.end_date, fixed_base, v3),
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
                periods = [
                    (config.start_date, split_1, fixed_base, v1),
                    (split_1, split_2, f2, v2),
                    (split_2, config.end_date, f3, v3),
                ]

        for v_from, v_to, f_part, v_part in periods:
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


def calculate_interval_cost(
    start_date: date,
    end_date: date,
    months_spanned: int,
    consumption_gcal: Decimal,
    accounting_boundary: str,
    payment_scheme: str,
    contract_tariffs: list[TariffPeriod],
    config: DatasetConfig,
) -> tuple[str, str, str]:
    if accounting_boundary == "whole_building_shared" and payment_scheme == "shared_building_unallocated":
        return "", "shared_meter_unallocated", "shared_building_meter_without_area_allocation"

    overlapping = [
        trf for trf in contract_tariffs if trf.valid_from < end_date and trf.valid_to > start_date
    ]
    overlapping.sort(key=lambda t: t.valid_from)

    if payment_scheme == "fixed_rent_all_inclusive":
        total_fixed = Decimal("0.00")
        boundaries = build_month_boundaries(start_date, end_date)
        for idx in range(len(boundaries) - 1):
            m_start = boundaries[idx]
            matched = [t for t in overlapping if t.valid_from <= m_start < t.valid_to]
            total_fixed += Decimal(matched[0].fixed_part_rub_per_month)
        total_fixed = quantize_decimal(total_fixed, config.cost_decimals)
        return f"{total_fixed:.2f}", "exact", ""

    if len(overlapping) == 1:
        trf = overlapping[0]
        fixed_rub = Decimal(trf.fixed_part_rub_per_month) * Decimal(months_spanned)
        var_rub = consumption_gcal * Decimal(trf.variable_tariff_rub_per_gcal)
        total_rub = quantize_decimal(fixed_rub + var_rub, config.cost_decimals)
        return f"{total_rub:.2f}", "exact", ""

    if consumption_gcal == Decimal("0.000"):
        total_fixed = Decimal("0.00")
        boundaries = build_month_boundaries(start_date, end_date)
        for idx in range(len(boundaries) - 1):
            m_start = boundaries[idx]
            matched = [t for t in overlapping if t.valid_from <= m_start < t.valid_to]
            total_fixed += Decimal(matched[0].fixed_part_rub_per_month)
        total_fixed = quantize_decimal(total_fixed, config.cost_decimals)
        return f"{total_fixed:.2f}", "exact", ""

    transition_date = overlapping[1].valid_from.isoformat()
    return (
        "",
        "uncertain_tariff_change_in_gap",
        f"tariff_changed_on_{transition_date}_within_interval",
    )


def build_heat_intervals(
    meters: list[MeterRecord],
    readings_by_meter: dict[str, list[ReadingRecord]],
    observable_branches: dict[str, dict[str, str]],
    contracts_by_branch: dict[str, ContractRecord],
    tariffs_by_contract: dict[str, list[TariffPeriod]],
    weather_map: dict[tuple[str, date], WeatherDay],
    config: DatasetConfig,
) -> list[HeatIntervalRecord]:
    intervals: list[HeatIntervalRecord] = []
    interval_counter = 1

    for meter in meters:
        obs_branch = observable_branches[meter.branch_id]
        location_id = obs_branch["location_id"]
        contract = contracts_by_branch[meter.branch_id]
        contract_tariffs = tariffs_by_contract[contract.contract_id]
        valid_readings = [
            r for r in readings_by_meter[meter.meter_id] if r.reading_status == "valid"
        ]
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
            branch_gcal = (
                f"{delta_gcal:.3f}"
                if meter.accounting_boundary == "branch_individual"
                else ""
            )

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
                    heated_area_m2=obs_branch["heated_area_m2"],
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
