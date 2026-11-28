import argparse
from pathlib import Path

import pandas as pd


DIRECT = {
    'branches': ('heated_volume_m3 door_tightness window_tightness facade_glazing_pct last_renovation_year roof_material floor_material insulation_material thermal_bridges loading_gates floor_insulated cooled_area_m2 loading_gate_area_m2 exterior_door_area_m2 placement_type total_area_m2 heated_area_m2 avg_ceiling_height_m branch_floor wall_material wall_area_m2 insulation_condition roof_area_m2 roof_insulation_condition adjacent_heated_spaces window_area_m2 window_type build_year insulation_thickness_mm wall_r_m2k_w window_u_w_m2k door_closer_condition heating_fuel zonal_regulation heater_count boiler_capacity_kw boiler_count heating_pipe_insulation target_temperature_c heating_type heat_source boiler_efficiency_pct electric_heater_power_kw heating_system_condition installed_equipment_kw led_share_pct lighting_kw toilets cleaning_days_per_week daily_cleaned_area_m2 employees_per_shift',
                 [1,2,3,4,5,9,10,11,14,15,18,19,20,21,25,26,27,28,29,30,31,32,33,34,35,36,37,40,41,42,43,46,51,52,53,54,55,57,62,67,68,69,70,73,110,112,113,120,132,134,136]),
    'passport_history': ('curtain_installed curtain_condition curtain_power_kw has_vestibule vestibule_heating curtain_type curtain_automatic balanced weather_control', [6,7,8,13,16,38,44,56,72]),
    'rooms': ('purpose area_m2 emitter_type', [12,22,61]),
    'heat_operation_hours': ('door_open_minutes_day curtain_runtime_hours_day ventilation_hours_day electric_heater_hours_day equipment_hours_day lighting_hours_day outdoor_lighting_hours_day visitors person_hours working_hours average_people_during_open_hours working_days', [24,39,45,71,108,114,115,135,138,139,140,143]),
    'weather_daily': ('t_max_c t_min_c is_heating_day hdd_18 cdd_22 daylight_hours weekday', [47,48,49,64,65,66,141]),
    'heating_seasons': ('heating_days', [50]),
    'heat_intervals': ('avg_temp_c', [63]),
    'boilers': ('boiler_type', [60]),
    'monthly_invoices': ('total_cost_rub', [171]),
}

FILTERED = {
    17: 'branches.roof_insulated', 23: 'rooms.area_m2 [purpose=warehouse]',
    58: 'heat_room_temperatures.temperature_c [working]', 59: 'heat_room_temperatures.temperature_c [non_working]',
    137: 'heat_operation_hours.outside_schedule_hours > 0', 142: 'weather_daily.weekday + branches.weekly_schedule',
    146: 'calendar month(heat_operation_hours.month)',
    150: 'resource_intervals.quantity; strictly prior completed intervals',
    154: 'tariffs.variable_tariff_rub_per_unit via contracts.resource=gas',
    156: 'tariffs.variable_tariff_rub_per_unit via contracts.resource=water; total water in this version',
    157: 'tariffs.variable_tariff_rub_per_unit via contracts.resource=electricity',
    158: 'private_eval/simulation_truth.event_code', 161: 'private_eval/peer_leaders.oriented_gcal',
    162: 'private_eval/simulation_truth.reference_load_gcal; technical load proxy, independent of observed leader',
    163: 'private_eval/peer_leaders.true_gap_gcal',
    164: 'readings.reading_value [resource=gas]', 166: 'readings.reading_value [resource=water; not split by temperature]',
    167: 'readings.reading_value [resource=electricity]', 168: 'private_eval/demo_cases.direct_bill_saving_rub',
    169: 'private_eval/simulation_truth.event_code',
}


def crosswalk(source, output):
    names = pd.read_excel(source, header=None, engine='openpyxl')
    published = {i: f'{table}.{field}' for table, (fields, numbers) in DIRECT.items()
                 for field, i in zip(fields.split(), numbers, strict=True)}
    records = []
    for i, (label, description, unit) in enumerate(names.itertuples(index=False, name=None), 1):
        dest = published.get(i) or FILTERED.get(i, '')
        status = 'published' if i in published else 'private_eval' if dest.startswith('private_eval') else (
            'derived_or_filtered' if dest else 'outside_delivered_scope')
        records.append((i, label, description, unit, status, dest))
    pd.DataFrame(records, columns=['xlsx_row', 'xlsx_feature', 'description', 'xlsx_unit', 'coverage', 'field_or_rule']).to_csv(
        output, index=False, lineterminator='\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Map the supplied Excel glossary to public and private fields')
    parser.add_argument('source', type=Path)
    parser.add_argument('--out', type=Path, default=Path(__file__).with_name('xlsx_feature_crosswalk.csv'))
    args = parser.parse_args()
    crosswalk(args.source, args.out)
