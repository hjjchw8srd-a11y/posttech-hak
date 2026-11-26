from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class DatasetConfig:
    start_date: date = date(2023, 1, 1)
    end_date: date = date(2026, 1, 1)
    total_branches: int = 2000
    total_locations: int = 100
    expected_months: int = 36
    expected_days: int = 1096
    hdd_base_temp_c: Decimal = Decimal("18.0")
    heating_season_threshold_c: Decimal = Decimal("8.5")
    target_passport_completeness: float = 0.70
    knn_holdout_count: int = 160
    min_peers_per_scenario: int = 6
    missing_reading_rate: float = 0.018
    temp_decimals: int = 1
    area_decimals: int = 1
    height_decimals: int = 2
    reading_decimals: int = 3
    cost_decimals: int = 2
    coord_precision_label: str = "city_centroid"
    min_branches_per_location: int = 4
    preserve_heat_passports: bool = False
    require_core_passports: bool = False


DEFAULT_CONFIG = DatasetConfig()

DESCRIPTIVE_PASSPORT_FIELDS = (
    "object_type",
    "placement_type",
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
)

REQUIRED_PASSPORT_FIELDS = (
    "location_id",
    "synthetic_address",
    "object_type",
    "placement_type",
    "total_area_m2",
    "heated_area_m2",
    "building_floors",
    "heating_type",
    "weekly_schedule",
)

DEMO_PASSPORT_COMPLETENESS = 0.85

NOT_APPLICABLE_TOKEN = "not_applicable"
SYNTHETIC_TRUE_TOKEN = "true"
SYNTHETIC_FALSE_TOKEN = "false"

PUBLIC_TABLE_SCHEMAS = {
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
        "coord_precision",
        "is_synthetic",
    ),
    "branches.csv": (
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
        "is_synthetic",
    ),
    "weather_daily.csv": (
        "location_id",
        "date",
        "t_mean_c",
        "hdd_18",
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
}

FORBIDDEN_PUBLIC_COLUMNS = frozenset(
    {
        "true_heated_area_m2",
        "true_total_area_m2",
        "true_reading_gcal",
        "true_delta_gcal",
        "individual_efficiency_factor",
        "anomaly_label",
        "is_anomaly",
        "scenario_id",
        "scenario_role",
        "excess_gcal",
        "excess_cost_rub",
        "counterfactual_gcal",
        "knn_holdout",
        "is_knn_target",
        "latent_k_eff",
        "building_multiplier",
    }
)

VALID_OBJECT_TYPES = frozenset(
    {
        "urban_main",
        "urban_standard",
        "urban_compact",
        "district_hub",
        "rural_standard",
        "rural_small",
    }
)
VALID_PLACEMENT_TYPES = frozenset({"embedded", "detached"})
VALID_WALL_MATERIALS = frozenset(
    {
        "brick",
        "panel",
        "monolith",
        "wood",
        "aerated_concrete",
        "modular_sandwich",
    }
)
VALID_INSULATION_LEVELS = frozenset(
    {"none", "basic", "modern_standard", "high_retrofitted"}
)
VALID_WINDOW_TYPES = frozenset(
    {"old_wood_double", "pvc_double_pane", "pvc_triple_energy_saving"}
)
VALID_ADJACENT_SPACES = frozenset(
    {
        "heated_above_and_sides",
        "heated_sides_only",
        "heated_above_only",
        "partial_heated_neighbors",
        NOT_APPLICABLE_TOKEN,
    }
)
VALID_HEATING_TYPES = frozenset(
    {
        "central_water",
        "own_boiler_gas",
        "own_boiler_solid_fuel",
        "electric_only",
    }
)
VALID_WEATHER_AUTOMATION = frozenset({"yes", "no", NOT_APPLICABLE_TOKEN})
VALID_WEEKLY_SCHEDULES = frozenset(
    {
        "daily_8_20",
        "mon_sat_8_20",
        "mon_fri_9_18",
        "rural_5d_short",
        "rural_3d_week",
    }
)
VALID_ACCOUNTING_BOUNDARIES = frozenset(
    {"branch_individual", "whole_building_shared"}
)
VALID_METER_SCOPES = frozenset({"heating_only", "heating_and_dhw"})
VALID_PAYMENT_SCHEMES = frozenset(
    {
        "gcal_metered",
        "two_part_gcal",
        "fixed_rent_all_inclusive",
        "shared_building_unallocated",
        "not_applicable_electric_only",
    }
)
VALID_READING_STATUSES = frozenset({"valid", "missing"})
VALID_COST_STATUSES = frozenset(
    {
        "exact",
        "uncertain_tariff_change_in_gap",
        "shared_meter_unallocated",
    }
)
