# Отчёт валидации `energy_v2` — PASS

- Seed генерации: `20260407`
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
- `warehouse_branches`: `145`
- `new_branches_no_history`: `56`
- `admissible_branches`: `1092`
- `admissible_forecast_intervals`: `37559`
- `rooms_count`: `6983`
- `boilers_count`: `691`
- `heating_seasons_count`: `400`
- `cross_2024_intervals`: `32`
- `cross_2025_intervals`: `27`

## Парные физические проверки (`ceteris paribus`)
- `cold_snap_increases_heat`: `{"passed": true, "q_mild_gcal": 0.112791, "q_frost_gcal": 0.211643}`
- `winter_door_open_increase`: `{"passed": true, "q_door_low_gcal": 0.209646, "q_door_high_gcal": 0.22662, "t_capped_low_c": 17.88, "t_capped_high_c": 15.19}`
- `curtain_working_vs_broken`: `{"passed": true, "installed_power_kw": "12.00", "q_curtain_on_gcal": 0.217235, "q_curtain_off_gcal": 0.222626}`
- `overheat_and_underheat`: `{"passed": true, "q_underheat_gcal": 0.200543, "q_normal_gcal": 0.364625, "q_overheat_gcal": 0.638093, "target_temp_preserved_c": "16.3", "t_work_under_c": 5.0, "t_work_normal_c": 16.3, "t_work_over_c": 17.95}`

## Воспроизводимость и архив
- Архив: `heat-operations-v2.zip`
- Итоговый SHA-256 архива указан во внешнем `manifest.json`.
