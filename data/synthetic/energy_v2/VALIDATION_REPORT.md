# Отчёт валидации `energy_v2` — PASS

- Seed генерации: `20260405`
- Итого нарушений: `0`

## Проверки правил
- `required_files_and_schemas`: `0`
- `no_hidden_fields_in_public`: `0`
- `synthetic_and_coordinate_markers`: `0`
- `primary_keys_unique`: `0`
- `foreign_keys_exist`: `0`
- `scale_and_period_coverage`: `0`
- `passport_core_and_enum_invariants`: `0`
- `passport_physical_and_applicability_invariants`: `0`
- `rooms_boilers_and_warehouse_balances`: `0`
- `weather_seasons_operations_temperatures`: `0`
- `heating_meter_contract_consistency`: `0`
- `readings_monotonic_and_endpoints`: `0`
- `tariffs_non_overlapping_and_covering`: `0`
- `heat_intervals_reconstruction_and_rules`: `0`
- `evaluation_consistency`: `0`

## Метрики покрытия и масштаба
- `total_branches`: `2000`
- `warehouse_branches`: `161`
- `new_branches_no_history`: `76`
- `admissible_branches`: `1090`
- `admissible_forecast_intervals`: `37021`
- `rooms_count`: `6870`
- `boilers_count`: `644`
- `heating_seasons_count`: `400`
- `cross_2024_intervals`: `14`
- `cross_2025_intervals`: `28`

## Парные физические проверки (`ceteris paribus`)
- `cold_snap_increases_heat`: `{"passed": true, "q_mild_gcal": 0.045807, "q_frost_gcal": 0.085132}`
- `winter_door_open_increase`: `{"passed": true, "q_door_low_gcal": 0.084408, "q_door_high_gcal": 0.090555, "t_capped_low_c": 18.25, "t_capped_high_c": 15.79}`
- `curtain_working_vs_broken`: `{"passed": true, "installed_power_kw": "12.00", "q_curtain_on_gcal": 0.088195, "q_curtain_off_gcal": 0.090732}`
- `overheat_and_underheat`: `{"passed": true, "q_underheat_gcal": 0.027623, "q_normal_gcal": 0.050224, "q_overheat_gcal": 0.087891, "target_temp_preserved_c": "20.5", "t_work_under_c": 5.0, "t_work_normal_c": 20.5, "t_work_over_c": 22.15}`

## Воспроизводимость и архив
- Архив: `heat-operations-v2.zip`
- Итоговый SHA-256 архива указан во внешнем `manifest.json`.
