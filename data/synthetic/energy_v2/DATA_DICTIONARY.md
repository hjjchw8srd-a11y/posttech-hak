# Словарь данных эталона `energy_v2`

Все таблицы и сущности данного набора полностью **синтетические** (`is_synthetic = true`).
Горизонт наблюдений: `[2023-01-01, 2026-01-01)` (1 096 дней, 36 месяцев).
Координаты населённых пунктов заданы на уровне центроидов (`coord_precision = city_centroid`).

## Маркеры неприменимости
- `not_applicable` — атрибут не применим к данному типу объекта, инженерной системе или схеме оплаты.
- `no_roof` — у встроенного помещения нет крыши в тепловом контуре (`roof_in_thermal_envelope = false`).
- `no_tambour` — на входе отсутствует тамбур (`has_vestibule = false`).
- `0` / `0.00` — физически применимый числовой показатель равен нулю (например, нет ворот или отсутствует тепловая завеса).

## Публичные таблицы (`public/`)
### `locations.csv`
Поля: `location_id`, `region_code`, `region_name`, `federal_district`, `settlement_name`, `settlement_type`, `climate_profile`, `latitude`, `longitude`, `annual_mean_temp_c`, `annual_temp_amp_c`, `coord_precision`, `is_synthetic`

### `branches.csv`
Поля: `branch_id`, `filial_id`, `filial_name`, `location_id`, `synthetic_address`, `active_from`, `object_type`, `placement_type`, `building_archetype`, `total_area_m2`, `heated_area_m2`, `avg_ceiling_height_m`, `total_volume_m3`, `heated_volume_m3`, `building_floors`, `branch_on_top_floor`, `build_year`, `has_major_overhaul`, `last_overhaul_year`, `cooled_area_m2`, `wall_material`, `insulation_level`, `insulation_material`, `window_type`, `adjacent_heated_spaces`, `facade_area_m2`, `facade_glazing_ratio`, `door_airtightness`, `window_airtightness`, `roof_in_thermal_envelope`, `roof_material`, `roof_insulated`, `floor_material`, `floor_insulated`, `thermal_bridges_level`, `has_vestibule`, `vestibule_state`, `vestibule_heated`, `gate_count`, `gate_total_area_m2`, `exterior_door_count`, `exterior_door_total_area_m2`, `gates_included_in_door_minutes`, `has_heat_curtain`, `curtain_operational`, `curtain_installed_power_kw`, `heating_type`, `weather_automation`, `weekly_schedule`, `fuel_type`, `boiler_count`, `boiler_total_power_kw`, `heater_units_count`, `dominant_emitter_type`, `zonal_control_capable`, `hydraulic_balancing_present`, `pipe_insulation_state`, `target_indoor_temp_c`, `is_synthetic`

### `rooms.csv`
Поля: `room_id`, `branch_id`, `room_purpose`, `area_m2`, `height_m`, `is_double_height`, `heated_share`, `emitter_type`, `emitter_count`, `is_synthetic`

### `boilers.csv`
Поля: `boiler_id`, `branch_id`, `boiler_type`, `rated_power_kw`, `efficiency_pct`, `is_synthetic`

### `weather_daily.csv`
Поля: `location_id`, `date`, `t_mean_c`, `t_min_c`, `t_max_c`, `hdd_18`, `heating_season_active`, `season_id`, `is_synthetic`

### `heating_seasons.csv`
Поля: `season_id`, `location_id`, `season_start_date`, `season_end_date`, `season_duration_days`, `is_synthetic`

### `meters.csv`
Поля: `meter_id`, `branch_id`, `accounting_boundary`, `meter_scope`, `unit`, `installed_before_2023`, `is_synthetic`

### `readings.csv`
Поля: `reading_id`, `meter_id`, `reading_date`, `reading_gcal`, `reading_status`, `is_synthetic`

### `contracts.csv`
Поля: `contract_id`, `branch_id`, `payment_scheme`, `billing_unit`, `contract_start_date`, `contract_end_date`, `is_synthetic`

### `tariffs.csv`
Поля: `tariff_id`, `contract_id`, `valid_from`, `valid_to`, `fixed_part_rub_per_month`, `variable_tariff_rub_per_gcal`, `is_synthetic`

### `heat_intervals.csv`
Поля: `interval_id`, `meter_id`, `branch_id`, `location_id`, `contract_id`, `start_date`, `end_date`, `duration_days`, `months_spanned`, `accounting_boundary`, `meter_scope`, `is_individual_comparable`, `heated_area_m2`, `avg_temp_c`, `hdd_18`, `start_reading_gcal`, `end_reading_gcal`, `consumption_gcal`, `branch_attributed_gcal`, `payment_scheme`, `cost_rub`, `cost_status`, `cost_uncertainty_note`, `is_synthetic`

### `heat_operation_hours.csv`
Поля: `branch_id`, `month`, `operating_hours`, `door_open_minutes_per_day`, `is_synthetic`

### `heat_room_temperatures.csv`
Поля: `temp_obs_id`, `branch_id`, `room_id`, `month`, `target_indoor_temp_c`, `actual_work_temp_c`, `actual_nonwork_temp_c`, `measurement_kind`, `is_synthetic`

## Таблицы оценки (`evaluation/`)
- `branches_full_truth.csv` — скрытые истинные множители эффективности, предельной мощности котла/системы и базовых параметров.
- `admissible_universe.csv` — допустимость ОПС и интервалов для задач прогнозирования и peer-сравнений с кодами исключения (`electric_heating`, `no_heat_meter`, `shared_meter`, `heat_and_dhw`, `branch_inactive`).
- `missing_readings_truth.csv` — истинные значения умышленно скрытых показаний счётчиков.
- `scenarios_truth.json` — эталонные контрольные сценарии и результаты парных физических проверок `ceteris paribus`.
