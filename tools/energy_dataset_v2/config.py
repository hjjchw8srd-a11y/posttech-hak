from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from tools.energy_dataset.config import (
    FORBIDDEN_PUBLIC_COLUMNS,
    NOT_APPLICABLE_TOKEN,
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


@dataclass(frozen=True)
class DatasetV2Config:
    start_date: date = date(2023, 1, 1)
    end_date: date = date(2026, 1, 1)
    total_branches: int = 2000
    total_locations: int = 100
    expected_months: int = 36
    expected_days: int = 1096
    hdd_base_temp_c: Decimal = Decimal("18.0")
    heating_season_threshold_c: Decimal = Decimal("8.5")
    min_branches_per_location: int = 4
    warehouse_share: float = 0.08
    new_branch_share: float = 0.05
    missing_reading_rate: float = 0.018
    temp_decimals: int = 1
    area_decimals: int = 1
    height_decimals: int = 2
    volume_decimals: int = 2
    glazing_decimals: int = 3
    power_decimals: int = 2
    reading_decimals: int = 3
    cost_decimals: int = 2
    coord_precision_label: str = "city_centroid"


DEFAULT_V2_CONFIG = DatasetV2Config()

ARCHIVE_PUBLIC_ROOT = "data/synthetic/energy_v2/public/"
ARCHIVE_EVAL_ROOT = "data/synthetic/energy_v2/evaluation/"
ARCHIVE_RAW_ROOT = "data/synthetic/energy_v2/raw_import/"

NO_ROOF_TOKEN = "no_roof"
NO_TAMBOUR_TOKEN = "no_tambour"
NON_APPLICABLE_TOKENS = frozenset(
    {NOT_APPLICABLE_TOKEN, NO_ROOF_TOKEN, NO_TAMBOUR_TOKEN}
)

WAREHOUSE_OBJECT_TYPE = "warehouse"
WAREHOUSE_ROOM_ID = "WAREHOUSE_MAIN"
AIR_TEMPERATURE_KIND = "air_temperature"

V2_VALID_OBJECT_TYPES = VALID_OBJECT_TYPES | {WAREHOUSE_OBJECT_TYPE}
V2_VALID_BOOL = frozenset({SYNTHETIC_TRUE_TOKEN, SYNTHETIC_FALSE_TOKEN})
V2_VALID_BOOL_OR_NA = V2_VALID_BOOL | {NOT_APPLICABLE_TOKEN}
V2_VALID_YES_PARTIAL_NO = frozenset({"yes", "partial", "no"})
V2_VALID_YES_PARTIAL_NO_NA = V2_VALID_YES_PARTIAL_NO | {NOT_APPLICABLE_TOKEN}
V2_VALID_AIRTIGHTNESS = frozenset({"poor", "standard", "tight"})
V2_VALID_WINDOW_AIRTIGHTNESS = V2_VALID_AIRTIGHTNESS | {NOT_APPLICABLE_TOKEN}
V2_VALID_WINDOW_TYPES = VALID_WINDOW_TYPES | {NOT_APPLICABLE_TOKEN}
V2_VALID_INSULATION_MATERIALS = frozenset(
    {"mineral_wool", "eps_foam", "pir_pur", "wood_fiber", "none"}
)
V2_VALID_ROOF_MATERIALS = frozenset(
    {
        "metal_profile",
        "rolled_bitumen",
        "slate_shingle",
        "sandwich_roof",
        "concrete_slab",
        NO_ROOF_TOKEN,
    }
)
V2_VALID_FLOOR_MATERIALS = frozenset(
    {
        "concrete_on_ground",
        "reinforced_slab",
        "wood_joist",
        "composite_insulated",
    }
)
V2_VALID_THERMAL_BRIDGES = frozenset({"low", "moderate", "high"})
V2_VALID_VESTIBULE_STATES = frozenset(
    {"standard_vestibule", "double_vestibule", NO_TAMBOUR_TOKEN}
)
V2_VALID_FUEL_TYPES = frozenset(
    {"natural_gas", "lpg", "coal", "wood_pellets", NOT_APPLICABLE_TOKEN}
)
V2_VALID_PIPE_INSULATION = frozenset(
    {"good", "partial", "none", NOT_APPLICABLE_TOKEN}
)
V2_VALID_EMITTER_TYPES = frozenset(
    {"radiators", "convectors", "registers", "air_heaters", "underfloor", "mixed"}
)
V2_VALID_WAREHOUSE_EMITTER_TYPES = frozenset(
    {"air_heaters", "registers", "radiators", "convectors"}
)
V2_VALID_ROOM_EMITTER_TYPES = frozenset(
    {"radiators", "convectors", "registers", "air_heaters", "underfloor", "none"}
)
V2_VALID_ROOM_PURPOSES = frozenset(
    {"hall", "office", "utility", "warehouse_room", "vestibule_room"}
)
V2_VALID_BOILER_TYPES = frozenset(
    {"gas_condensing", "gas_atmospheric", "solid_manual", "solid_pellet"}
)
V2_VALID_BUILDING_ARCHETYPES = frozenset(
    {
        "embedded_panel_mkd",
        "embedded_brick_mkd",
        "embedded_monolith_modern",
        "detached_brick_soviet",
        "detached_wood_rural",
        "detached_aerated_concrete",
        "detached_modular_modern",
        "warehouse_hangar_metal",
        "warehouse_masonry_heated",
    }
)

V2_CORE_BRANCH_FIELDS = (
    "branch_id",
    "filial_id",
    "filial_name",
    "location_id",
    "synthetic_address",
    "active_from",
    "object_type",
    "placement_type",
    "total_area_m2",
    "heated_area_m2",
    "avg_ceiling_height_m",
    "total_volume_m3",
    "heated_volume_m3",
    "building_floors",
    "branch_on_top_floor",
    "has_major_overhaul",
    "roof_in_thermal_envelope",
    "has_vestibule",
    "gate_count",
    "exterior_door_count",
    "gates_included_in_door_minutes",
    "has_heat_curtain",
    "heating_type",
    "weekly_schedule",
    "boiler_count",
    "target_indoor_temp_c",
    "is_synthetic",
)

V2_SECONDARY_BRANCH_FIELDS = (
    "building_archetype",
    "build_year",
    "last_overhaul_year",
    "cooled_area_m2",
    "wall_material",
    "insulation_level",
    "insulation_material",
    "window_type",
    "adjacent_heated_spaces",
    "facade_area_m2",
    "facade_glazing_ratio",
    "door_airtightness",
    "window_airtightness",
    "roof_material",
    "roof_insulated",
    "floor_material",
    "floor_insulated",
    "thermal_bridges_level",
    "vestibule_state",
    "vestibule_heated",
    "gate_total_area_m2",
    "exterior_door_total_area_m2",
    "curtain_operational",
    "curtain_installed_power_kw",
    "weather_automation",
    "fuel_type",
    "zonal_control_capable",
    "hydraulic_balancing_present",
    "pipe_insulation_state",
)

V2_PUBLIC_TABLE_SCHEMAS = {
    "locations.csv": (
        "location_id",
        "region_code",
        "region_name",
        "federal_district",
        "settlement_name",
        "settlement_type",
        "climate_profile",
        "latitude",
        "longitude",
        "annual_mean_temp_c",
        "annual_temp_amp_c",
        "coord_precision",
        "is_synthetic",
    ),
    "branches.csv": (
        "branch_id",
        "filial_id",
        "filial_name",
        "location_id",
        "synthetic_address",
        "active_from",
        "object_type",
        "placement_type",
        "building_archetype",
        "total_area_m2",
        "heated_area_m2",
        "avg_ceiling_height_m",
        "total_volume_m3",
        "heated_volume_m3",
        "building_floors",
        "branch_on_top_floor",
        "build_year",
        "has_major_overhaul",
        "last_overhaul_year",
        "cooled_area_m2",
        "wall_material",
        "insulation_level",
        "insulation_material",
        "window_type",
        "adjacent_heated_spaces",
        "facade_area_m2",
        "facade_glazing_ratio",
        "door_airtightness",
        "window_airtightness",
        "roof_in_thermal_envelope",
        "roof_material",
        "roof_insulated",
        "floor_material",
        "floor_insulated",
        "thermal_bridges_level",
        "has_vestibule",
        "vestibule_state",
        "vestibule_heated",
        "gate_count",
        "gate_total_area_m2",
        "exterior_door_count",
        "exterior_door_total_area_m2",
        "gates_included_in_door_minutes",
        "has_heat_curtain",
        "curtain_operational",
        "curtain_installed_power_kw",
        "heating_type",
        "weather_automation",
        "weekly_schedule",
        "fuel_type",
        "boiler_count",
        "boiler_total_power_kw",
        "heater_units_count",
        "dominant_emitter_type",
        "zonal_control_capable",
        "hydraulic_balancing_present",
        "pipe_insulation_state",
        "target_indoor_temp_c",
        "is_synthetic",
    ),
    "rooms.csv": (
        "room_id",
        "branch_id",
        "room_purpose",
        "area_m2",
        "height_m",
        "is_double_height",
        "heated_share",
        "emitter_type",
        "emitter_count",
        "is_synthetic",
    ),
    "boilers.csv": (
        "boiler_id",
        "branch_id",
        "boiler_type",
        "rated_power_kw",
        "efficiency_pct",
        "is_synthetic",
    ),
    "weather_daily.csv": (
        "location_id",
        "date",
        "t_mean_c",
        "t_min_c",
        "t_max_c",
        "hdd_18",
        "heating_season_active",
        "season_id",
        "is_synthetic",
    ),
    "heating_seasons.csv": (
        "season_id",
        "location_id",
        "season_start_date",
        "season_end_date",
        "season_duration_days",
        "is_synthetic",
    ),
    "meters.csv": (
        "meter_id",
        "branch_id",
        "accounting_boundary",
        "meter_scope",
        "unit",
        "installed_before_2023",
        "is_synthetic",
    ),
    "readings.csv": (
        "reading_id",
        "meter_id",
        "reading_date",
        "reading_gcal",
        "reading_status",
        "is_synthetic",
    ),
    "contracts.csv": (
        "contract_id",
        "branch_id",
        "payment_scheme",
        "billing_unit",
        "contract_start_date",
        "contract_end_date",
        "is_synthetic",
    ),
    "tariffs.csv": (
        "tariff_id",
        "contract_id",
        "valid_from",
        "valid_to",
        "fixed_part_rub_per_month",
        "variable_tariff_rub_per_gcal",
        "is_synthetic",
    ),
    "heat_intervals.csv": (
        "interval_id",
        "meter_id",
        "branch_id",
        "location_id",
        "contract_id",
        "start_date",
        "end_date",
        "duration_days",
        "months_spanned",
        "accounting_boundary",
        "meter_scope",
        "is_individual_comparable",
        "heated_area_m2",
        "avg_temp_c",
        "hdd_18",
        "start_reading_gcal",
        "end_reading_gcal",
        "consumption_gcal",
        "branch_attributed_gcal",
        "payment_scheme",
        "cost_rub",
        "cost_status",
        "cost_uncertainty_note",
        "is_synthetic",
    ),
    "heat_operation_hours.csv": (
        "branch_id",
        "month",
        "operating_hours",
        "door_open_minutes_per_day",
        "is_synthetic",
    ),
    "heat_room_temperatures.csv": (
        "temp_obs_id",
        "branch_id",
        "room_id",
        "month",
        "target_indoor_temp_c",
        "actual_work_temp_c",
        "actual_nonwork_temp_c",
        "measurement_kind",
        "is_synthetic",
    ),
}

V2_FORBIDDEN_PUBLIC_COLUMNS = FORBIDDEN_PUBLIC_COLUMNS | frozenset(
    {
        "power_deficit_flag",
        "infiltration_multiplier",
        "is_admissible_forecast",
        "is_admissible_peer_month",
    }
)

__all__ = [
    "AIR_TEMPERATURE_KIND",
    "ARCHIVE_EVAL_ROOT",
    "ARCHIVE_PUBLIC_ROOT",
    "ARCHIVE_RAW_ROOT",
    "DEFAULT_V2_CONFIG",
    "DatasetV2Config",
    "NON_APPLICABLE_TOKENS",
    "NOT_APPLICABLE_TOKEN",
    "NO_ROOF_TOKEN",
    "NO_TAMBOUR_TOKEN",
    "SYNTHETIC_FALSE_TOKEN",
    "SYNTHETIC_TRUE_TOKEN",
    "V2_CORE_BRANCH_FIELDS",
    "V2_FORBIDDEN_PUBLIC_COLUMNS",
    "V2_PUBLIC_TABLE_SCHEMAS",
    "V2_SECONDARY_BRANCH_FIELDS",
    "V2_VALID_AIRTIGHTNESS",
    "V2_VALID_BOILER_TYPES",
    "V2_VALID_BOOL",
    "V2_VALID_BOOL_OR_NA",
    "V2_VALID_BUILDING_ARCHETYPES",
    "V2_VALID_EMITTER_TYPES",
    "V2_VALID_FLOOR_MATERIALS",
    "V2_VALID_FUEL_TYPES",
    "V2_VALID_INSULATION_MATERIALS",
    "V2_VALID_OBJECT_TYPES",
    "V2_VALID_PIPE_INSULATION",
    "V2_VALID_ROOF_MATERIALS",
    "V2_VALID_ROOM_EMITTER_TYPES",
    "V2_VALID_ROOM_PURPOSES",
    "V2_VALID_THERMAL_BRIDGES",
    "V2_VALID_VESTIBULE_STATES",
    "V2_VALID_WAREHOUSE_EMITTER_TYPES",
    "V2_VALID_WINDOW_AIRTIGHTNESS",
    "V2_VALID_WINDOW_TYPES",
    "V2_VALID_YES_PARTIAL_NO",
    "V2_VALID_YES_PARTIAL_NO_NA",
    "VALID_ACCOUNTING_BOUNDARIES",
    "VALID_ADJACENT_SPACES",
    "VALID_COST_STATUSES",
    "VALID_HEATING_TYPES",
    "VALID_INSULATION_LEVELS",
    "VALID_METER_SCOPES",
    "VALID_PAYMENT_SCHEMES",
    "VALID_PLACEMENT_TYPES",
    "VALID_READING_STATUSES",
    "VALID_WALL_MATERIALS",
    "VALID_WEATHER_AUTOMATION",
    "VALID_WEEKLY_SCHEDULES",
    "WAREHOUSE_OBJECT_TYPE",
    "WAREHOUSE_ROOM_ID",
]
