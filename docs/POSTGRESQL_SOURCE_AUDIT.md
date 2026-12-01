# Инвентаризация источников PostgreSQL — 1 декабря 2026 года

Это исторический отчёт первого этапа, когда разрешались только подтверждённые реальные данные. После него пользователь отдельно разрешил импорт большого демонстрационного набора и ZONT с исключением прежних 64 ОПС. Текущий результат — 4 019 ОПС в PostgreSQL; источники, перенос связей и проверки описаны в [отчёте демонстрационного импорта](POSTGRESQL_DEMO_IMPORT.md). Приведённые ниже нулевые количества относятся к первоначальному этапу.

Исходная рабочая копия: ветка `integration/zont-monitoring`, HEAD `78fc248` («Обновить окно ZONT и подготовить хранение хешей в PostgreSQL»). При начале работы Git не показывал незакоммиченных изменений. Доработки интерфейса ZONT и прежний механизм вынесения хешей сохранены; новый рабочий режим заменяет частичное хранение.

Перенесено в рабочие базы: **0 записей**. Подтверждённых рабочих источников не найдено. Все перечисленные записи исключены; неоднозначных записей в найденных источниках — 0. Проверены оба каталога: `Postcode-github` (рабочий Git) и `Postcode` (прежняя локальная копия).

Числа относятся к срезу инвентаризации `outputs/postgres-inventory.json`. Демо-приложение может продолжать менять свой изолированный снимок. Архивные строки и записи JSON/SQLite считаются по каждому физическому источнику, включая резервные копии; это не количество уникальных объектов.

## Фактические результаты по источникам

| Путь | Формат | Найдено | Пригодно | Перенесено | Исключено | Неоднозначно | Причина и проверка происхождения |
|---|---|---:|---:|---:|---:|---:|---|
| `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\data.zip` | .zip | 239205 | 0 | 0 | 239205 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\energy_v2_network\heat-operations-v2-network-private_eval.zip` | .zip | 129338 | 0 | 0 | 129338 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\energy_v2_network\heat-operations-v2-network-public.zip` | .zip | 1437154 | 0 | 0 | 1437154 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\energy_v2_network_gas_personnel\heat-operations-v2-network-private_eval.zip` | .zip | 224761 | 0 | 0 | 224761 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\energy_v2_network_gas_personnel\heat-operations-v2-network-public.zip` | .zip | 1692546 | 0 | 0 | 1692546 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\energy_v2_network_gas_personnel_training\heat_gap_evaluation.zip` | .zip | 9240 | 0 | 0 | 9240 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\energy_v2_network_gas_personnel_training\training_by_resource.zip` | .zip | 632113 | 0 | 0 | 632113 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\energy_v2_network_training\heat_gap_evaluation.zip` | .zip | 9240 | 0 | 0 | 9240 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\energy_v2_network_training\training_by_resource.zip` | .zip | 469180 | 0 | 0 | 469180 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\leaderboard-demo.zip` | .zip | 239663 | 0 | 0 | 239663 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\seed-43.zip` | .zip | 240765 | 0 | 0 | 240765 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\seed-44.zip` | .zip | 241115 | 0 | 0 | 241115 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode-github\outputs\zont-demo\demo-state.backup.json` | .json | 4471 | 0 | 0 | 4471 | 0 | Изолированное демо: путь outputs/zont-demo, is_demo=true; SQLite относится к этому снимку. Исключены также инциденты и заявки. |
| `C:\Users\Алексей\Desktop\Postcode-github\outputs\zont-demo\demo-state.json` | .json | 4473 | 0 | 0 | 4473 | 0 | Изолированное демо: путь outputs/zont-demo, is_demo=true; SQLite относится к этому снимку. Исключены также инциденты и заявки. |
| `C:\Users\Алексей\Desktop\Postcode-github\outputs\zont-demo\demo-state.telemetry.sqlite3` | .sqlite3 | 1988 | 0 | 0 | 1988 | 0 | Изолированное демо: путь outputs/zont-demo, is_demo=true; SQLite относится к этому снимку. Исключены также инциденты и заявки. |
| `C:\Users\Алексей\Desktop\Postcode\data\demo-state.backup.json` | .json | 4477 | 0 | 0 | 4477 | 0 | Демонстрационный JSON: is_demo=true; рабочее происхождение отсутствует. |
| `C:\Users\Алексей\Desktop\Postcode\data\demo-state.json` | .json | 4488 | 0 | 0 | 4488 | 0 | Демонстрационный JSON: is_demo=true; рабочее происхождение отсутствует. |
| `C:\Users\Алексей\Desktop\Postcode\data\synthetic\data.zip` | .zip | 239205 | 0 | 0 | 239205 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode\data\synthetic\energy_v2_network\heat-operations-v2-network-private_eval.zip` | .zip | 129338 | 0 | 0 | 129338 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode\data\synthetic\energy_v2_network\heat-operations-v2-network-public.zip` | .zip | 1437154 | 0 | 0 | 1437154 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode\data\synthetic\energy_v2_network_gas_personnel\heat-operations-v2-network-private_eval.zip` | .zip | 224761 | 0 | 0 | 224761 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode\data\synthetic\energy_v2_network_gas_personnel\heat-operations-v2-network-public.zip` | .zip | 1692546 | 0 | 0 | 1692546 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode\data\synthetic\energy_v2_network_gas_personnel_training\heat_gap_evaluation.zip` | .zip | 9240 | 0 | 0 | 9240 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode\data\synthetic\energy_v2_network_gas_personnel_training\training_by_resource.zip` | .zip | 632113 | 0 | 0 | 632113 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode\data\synthetic\energy_v2_network_training\heat_gap_evaluation.zip` | .zip | 9240 | 0 | 0 | 9240 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode\data\synthetic\energy_v2_network_training\training_by_resource.zip` | .zip | 469180 | 0 | 0 | 469180 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode\data\synthetic\leaderboard-demo.zip` | .zip | 239663 | 0 | 0 | 239663 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode\data\synthetic\seed-43.zip` | .zip | 240765 | 0 | 0 | 240765 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode\data\synthetic\seed-44.zip` | .zip | 241115 | 0 | 0 | 241115 | 0 | Синтетический архив: путь data/synthetic; публичные манифесты synthetic=true, код app.seed.dataset проверяет синтетический источник. |
| `C:\Users\Алексей\Desktop\Postcode-github\data\dataset-2.1.zip` | ZIP | 0 | 0 | 0 | 0 | 0 | Файл отсутствует. Код backend/app/seed/dataset.py строит его из синтетической поставки 2.1; имя архива не подтверждает рабочие данные. |
| `C:\Users\Алексей\Desktop\Postcode\data\dataset-2.1.zip` | ZIP | 0 | 0 | 0 | 0 | 0 | Файл отсутствует. Код backend/app/seed/dataset.py строит его из синтетической поставки 2.1; имя архива не подтверждает рабочие данные. |

## Состав источников

Для каждого источника ниже указаны типы и точное число записей в предварительном прогоне. Во всех строках пригодно/перенесено = 0, исключено = найдено.

### `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\data.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `data/synthetic/energy_v1/evaluation/branches_full_truth.csv` | 2000 |
| `data/synthetic/energy_v1/evaluation/knn_heated_area_truth.csv` | 160 |
| `data/synthetic/energy_v1/evaluation/missing_readings_truth.csv` | 978 |
| `data/synthetic/energy_v1/public/branches.csv` | 2000 |
| `data/synthetic/energy_v1/public/contracts.csv` | 2000 |
| `data/synthetic/energy_v1/public/heat_intervals.csv` | 56586 |
| `data/synthetic/energy_v1/public/locations.csv` | 100 |
| `data/synthetic/energy_v1/public/meters.csv` | 1599 |
| `data/synthetic/energy_v1/public/readings.csv` | 59163 |
| `data/synthetic/energy_v1/public/tariffs.csv` | 5002 |
| `data/synthetic/energy_v1/public/weather_daily.csv` | 109600 |
| `data/synthetic/energy_v1/raw_import/raw_branches_sample.csv` | 8 |
| `data/synthetic/energy_v1/raw_import/raw_readings_sample.csv` | 9 |

### `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\energy_v2_network\heat-operations-v2-network-private_eval.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `counterfactuals.csv` | 6486 |
| `demo_cases.csv` | 10 |
| `dirty_expected.csv` | 10 |
| `dirty_journal.csv` | 5 |
| `dirty_recovered.csv` | 10 |
| `peer_leaders.csv` | 9240 |
| `peer_pairs.csv` | 41577 |
| `simulation_truth.csv` | 72000 |

### `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\energy_v2_network\heat-operations-v2-network-public.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `docs/data_dictionary.csv` | 285 |
| `docs/xlsx_feature_crosswalk.csv` | 176 |
| `data/synthetic/energy_v2_network/public/boilers.csv` | 620 |
| `data/synthetic/energy_v2_network/public/branches.csv` | 2000 |
| `data/synthetic/energy_v2_network/public/claim_payments.csv` | 40 |
| `data/synthetic/energy_v2_network/public/contracts.csv` | 19635 |
| `data/synthetic/energy_v2_network/public/contractual_events.csv` | 123 |
| `data/synthetic/energy_v2_network/public/heat_intervals.csv` | 72000 |
| `data/synthetic/energy_v2_network/public/heat_operation_hours.csv` | 72000 |
| `data/synthetic/energy_v2_network/public/heat_room_temperatures.csv` | 573192 |
| `data/synthetic/energy_v2_network/public/heating_seasons.csv` | 300 |
| `data/synthetic/energy_v2_network/public/locations.csv` | 100 |
| `data/synthetic/energy_v2_network/public/meters.csv` | 6545 |
| `data/synthetic/energy_v2_network/public/monthly_invoices.csv` | 72000 |
| `data/synthetic/energy_v2_network/public/passport_changes.csv` | 580 |
| `data/synthetic/energy_v2_network/public/passport_history.csv` | 2577 |
| `data/synthetic/energy_v2_network/public/readings.csv` | 242165 |
| `data/synthetic/energy_v2_network/public/resource_intervals.csv` | 235620 |
| `data/synthetic/energy_v2_network/public/rooms.csv` | 7961 |
| `data/synthetic/energy_v2_network/public/tariffs.csv` | 19635 |
| `data/synthetic/energy_v2_network/public/weather_daily.csv` | 109600 |

### `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\energy_v2_network_gas_personnel\heat-operations-v2-network-private_eval.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `counterfactuals.csv` | 6486 |
| `demo_cases.csv` | 10 |
| `dirty_expected.csv` | 10 |
| `dirty_journal.csv` | 5 |
| `dirty_recovered.csv` | 10 |
| `gas_events.csv` | 157 |
| `gas_input_defects.csv` | 658 |
| `gas_input_expected.csv` | 19620 |
| `peer_leaders.csv` | 9240 |
| `peer_pairs.csv` | 41577 |
| `personnel_events.csv` | 576 |
| `personnel_input_defects.csv` | 2412 |
| `personnel_input_expected.csv` | 72000 |
| `simulation_truth.csv` | 72000 |

### `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\energy_v2_network_gas_personnel\heat-operations-v2-network-public.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `docs/data_dictionary.csv` | 330 |
| `docs/xlsx_feature_crosswalk.csv` | 176 |
| `raw/gas_inputs.csv` | 19643 |
| `raw/personnel_inputs.csv` | 72084 |
| `data/synthetic/energy_v2_network/public/boilers.csv` | 620 |
| `data/synthetic/energy_v2_network/public/branches.csv` | 2000 |
| `data/synthetic/energy_v2_network/public/claim_payments.csv` | 40 |
| `data/synthetic/energy_v2_network/public/contracts.csv` | 19635 |
| `data/synthetic/energy_v2_network/public/contractual_events.csv` | 123 |
| `data/synthetic/energy_v2_network/public/gas_equipment.csv` | 19620 |
| `data/synthetic/energy_v2_network/public/heat_intervals.csv` | 72000 |
| `data/synthetic/energy_v2_network/public/heat_operation_hours.csv` | 72000 |
| `data/synthetic/energy_v2_network/public/heat_room_temperatures.csv` | 573192 |
| `data/synthetic/energy_v2_network/public/heating_seasons.csv` | 300 |
| `data/synthetic/energy_v2_network/public/locations.csv` | 100 |
| `data/synthetic/energy_v2_network/public/meters.csv` | 6545 |
| `data/synthetic/energy_v2_network/public/monthly_invoices.csv` | 72000 |
| `data/synthetic/energy_v2_network/public/passport_changes.csv` | 580 |
| `data/synthetic/energy_v2_network/public/passport_history.csv` | 2577 |
| `data/synthetic/energy_v2_network/public/personnel_payroll.csv` | 72000 |
| `data/synthetic/energy_v2_network/public/personnel_plan.csv` | 72000 |
| `data/synthetic/energy_v2_network/public/readings.csv` | 242165 |
| `data/synthetic/energy_v2_network/public/resource_intervals.csv` | 235620 |
| `data/synthetic/energy_v2_network/public/rooms.csv` | 7961 |
| `data/synthetic/energy_v2_network/public/tariffs.csv` | 19635 |
| `data/synthetic/energy_v2_network/public/weather_daily.csv` | 109600 |

### `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\energy_v2_network_gas_personnel_training\heat_gap_evaluation.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `heat_peer_gap.csv` | 9240 |

### `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\energy_v2_network_gas_personnel_training\training_by_resource.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `diagnostics/gas_realized_weather.csv` | 19620 |
| `electricity/features.csv` | 71640 |
| `electricity/targets.csv` | 71640 |
| `feature_catalog.csv` | 133 |
| `gas/features.csv` | 19620 |
| `gas/targets.csv` | 19620 |
| `heat/features.csv` | 71640 |
| `heat/targets.csv` | 71640 |
| `personnel/features.csv` | 71640 |
| `personnel/targets.csv` | 71640 |
| `water/features.csv` | 71640 |
| `water/targets.csv` | 71640 |

### `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\energy_v2_network_training\heat_gap_evaluation.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `heat_peer_gap.csv` | 9240 |

### `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\energy_v2_network_training\training_by_resource.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `electricity/features.csv` | 71640 |
| `electricity/targets.csv` | 71640 |
| `feature_catalog.csv` | 100 |
| `gas/features.csv` | 19620 |
| `gas/targets.csv` | 19620 |
| `heat/features.csv` | 71640 |
| `heat/targets.csv` | 71640 |
| `water/features.csv` | 71640 |
| `water/targets.csv` | 71640 |

### `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\leaderboard-demo.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `data/synthetic/energy_v1/evaluation/branches_full_truth.csv` | 2000 |
| `data/synthetic/energy_v1/evaluation/knn_heated_area_truth.csv` | 0 |
| `data/synthetic/energy_v1/evaluation/missing_readings_truth.csv` | 982 |
| `data/synthetic/energy_v1/public/branches.csv` | 2000 |
| `data/synthetic/energy_v1/public/contracts.csv` | 2000 |
| `data/synthetic/energy_v1/public/heat_intervals.csv` | 56834 |
| `data/synthetic/energy_v1/public/locations.csv` | 100 |
| `data/synthetic/energy_v1/public/meters.csv` | 1606 |
| `data/synthetic/energy_v1/public/readings.csv` | 59422 |
| `data/synthetic/energy_v1/public/tariffs.csv` | 5102 |
| `data/synthetic/energy_v1/public/weather_daily.csv` | 109600 |
| `data/synthetic/energy_v1/raw_import/raw_branches_sample.csv` | 8 |
| `data/synthetic/energy_v1/raw_import/raw_readings_sample.csv` | 9 |

### `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\seed-43.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `data/synthetic/energy_v1/evaluation/branches_full_truth.csv` | 2000 |
| `data/synthetic/energy_v1/evaluation/knn_heated_area_truth.csv` | 160 |
| `data/synthetic/energy_v1/evaluation/missing_readings_truth.csv` | 981 |
| `data/synthetic/energy_v1/public/branches.csv` | 2000 |
| `data/synthetic/energy_v1/public/contracts.csv` | 2000 |
| `data/synthetic/energy_v1/public/heat_intervals.csv` | 57303 |
| `data/synthetic/energy_v1/public/locations.csv` | 100 |
| `data/synthetic/energy_v1/public/meters.csv` | 1619 |
| `data/synthetic/energy_v1/public/readings.csv` | 59903 |
| `data/synthetic/energy_v1/public/tariffs.csv` | 5082 |
| `data/synthetic/energy_v1/public/weather_daily.csv` | 109600 |
| `data/synthetic/energy_v1/raw_import/raw_branches_sample.csv` | 8 |
| `data/synthetic/energy_v1/raw_import/raw_readings_sample.csv` | 9 |

### `C:\Users\Алексей\Desktop\Postcode-github\data\synthetic\seed-44.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `data/synthetic/energy_v1/evaluation/branches_full_truth.csv` | 2000 |
| `data/synthetic/energy_v1/evaluation/knn_heated_area_truth.csv` | 0 |
| `data/synthetic/energy_v1/evaluation/missing_readings_truth.csv` | 1008 |
| `data/synthetic/energy_v1/public/branches.csv` | 2000 |
| `data/synthetic/energy_v1/public/contracts.csv` | 2000 |
| `data/synthetic/energy_v1/public/heat_intervals.csv` | 57528 |
| `data/synthetic/energy_v1/public/locations.csv` | 100 |
| `data/synthetic/energy_v1/public/meters.csv` | 1626 |
| `data/synthetic/energy_v1/public/readings.csv` | 60162 |
| `data/synthetic/energy_v1/public/tariffs.csv` | 5074 |
| `data/synthetic/energy_v1/public/weather_daily.csv` | 109600 |
| `data/synthetic/energy_v1/raw_import/raw_branches_sample.csv` | 8 |
| `data/synthetic/energy_v1/raw_import/raw_readings_sample.csv` | 9 |

### `C:\Users\Алексей\Desktop\Postcode-github\outputs\zont-demo\demo-state.backup.json`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `networks` | 1 |
| `roles` | 3 |
| `users` | 3 |
| `regions` | 4 |
| `settlements` | 8 |
| `branch_types` | 3 |
| `equipment_types` | 17 |
| `resource_types` | 5 |
| `maintenance_types` | 4 |
| `contractors` | 3 |
| `branches` | 64 |
| `equipment` | 145 |
| `meters` | 209 |
| `meter_readings` | 2706 |
| `tariffs` | 209 |
| `visitor_statistics` | 768 |
| `service_requests` | 4 |
| `engineering_records` | 0 |
| `maintenance_tasks` | 30 |
| `maintenance_logs` | 12 |
| `custom_field_definitions` | 6 |
| `custom_field_values` | 257 |
| `notifications` | 4 |
| `audit_logs` | 3 |
| `sessions` | 2 |
| `import_previews` | 0 |
| `idempotency_records` | 1 |
| `monthly_receipts` | 0 |
| `media` | 0 |

### `C:\Users\Алексей\Desktop\Postcode-github\outputs\zont-demo\demo-state.json`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `networks` | 1 |
| `roles` | 3 |
| `users` | 3 |
| `regions` | 4 |
| `settlements` | 8 |
| `branch_types` | 3 |
| `equipment_types` | 17 |
| `resource_types` | 5 |
| `maintenance_types` | 4 |
| `contractors` | 3 |
| `branches` | 64 |
| `equipment` | 145 |
| `meters` | 209 |
| `meter_readings` | 2706 |
| `tariffs` | 209 |
| `visitor_statistics` | 768 |
| `service_requests` | 4 |
| `engineering_records` | 0 |
| `maintenance_tasks` | 30 |
| `maintenance_logs` | 12 |
| `custom_field_definitions` | 6 |
| `custom_field_values` | 257 |
| `notifications` | 4 |
| `audit_logs` | 4 |
| `sessions` | 3 |
| `import_previews` | 0 |
| `idempotency_records` | 1 |
| `monthly_receipts` | 0 |
| `media` | 0 |

### `C:\Users\Алексей\Desktop\Postcode-github\outputs\zont-demo\demo-state.telemetry.sqlite3`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `devices` | 2 |
| `samples` | 0 |
| `slots` | 0 |
| `daily` | 0 |
| `incidents` | 16 |
| `acknowledgements` | 0 |
| `metadata` | 1 |
| `incident_details` | 16 |
| `monitor_devices` | 2 |
| `monitor_readings` | 1940 |
| `monitor_runs` | 11 |
| `monitor_leases` | 0 |

### `C:\Users\Алексей\Desktop\Postcode\data\demo-state.backup.json`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `roles` | 5 |
| `users` | 6 |
| `regions` | 4 |
| `settlements` | 8 |
| `branch_types` | 3 |
| `equipment_types` | 4 |
| `resource_types` | 5 |
| `maintenance_types` | 4 |
| `contractors` | 3 |
| `branches` | 64 |
| `equipment` | 143 |
| `meters` | 209 |
| `meter_readings` | 2706 |
| `tariffs` | 209 |
| `visitor_statistics` | 768 |
| `maintenance_tasks` | 26 |
| `maintenance_logs` | 12 |
| `custom_field_definitions` | 6 |
| `custom_field_values` | 257 |
| `notifications` | 17 |
| `audit_logs` | 11 |
| `sessions` | 7 |
| `import_previews` | 0 |
| `idempotency_records` | 0 |
| `media` | 0 |

### `C:\Users\Алексей\Desktop\Postcode\data\demo-state.json`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `networks` | 0 |
| `roles` | 6 |
| `users` | 6 |
| `regions` | 4 |
| `settlements` | 8 |
| `branch_types` | 3 |
| `equipment_types` | 14 |
| `resource_types` | 5 |
| `maintenance_types` | 4 |
| `contractors` | 3 |
| `branches` | 64 |
| `equipment` | 143 |
| `meters` | 209 |
| `meter_readings` | 2706 |
| `tariffs` | 209 |
| `visitor_statistics` | 768 |
| `maintenance_tasks` | 26 |
| `maintenance_logs` | 12 |
| `custom_field_definitions` | 6 |
| `custom_field_values` | 257 |
| `notifications` | 17 |
| `audit_logs` | 11 |
| `sessions` | 7 |
| `import_previews` | 0 |
| `idempotency_records` | 0 |
| `monthly_receipts` | 0 |
| `media` | 0 |

### `C:\Users\Алексей\Desktop\Postcode\data\synthetic\data.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `data/synthetic/energy_v1/evaluation/branches_full_truth.csv` | 2000 |
| `data/synthetic/energy_v1/evaluation/knn_heated_area_truth.csv` | 160 |
| `data/synthetic/energy_v1/evaluation/missing_readings_truth.csv` | 978 |
| `data/synthetic/energy_v1/public/branches.csv` | 2000 |
| `data/synthetic/energy_v1/public/contracts.csv` | 2000 |
| `data/synthetic/energy_v1/public/heat_intervals.csv` | 56586 |
| `data/synthetic/energy_v1/public/locations.csv` | 100 |
| `data/synthetic/energy_v1/public/meters.csv` | 1599 |
| `data/synthetic/energy_v1/public/readings.csv` | 59163 |
| `data/synthetic/energy_v1/public/tariffs.csv` | 5002 |
| `data/synthetic/energy_v1/public/weather_daily.csv` | 109600 |
| `data/synthetic/energy_v1/raw_import/raw_branches_sample.csv` | 8 |
| `data/synthetic/energy_v1/raw_import/raw_readings_sample.csv` | 9 |

### `C:\Users\Алексей\Desktop\Postcode\data\synthetic\energy_v2_network\heat-operations-v2-network-private_eval.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `counterfactuals.csv` | 6486 |
| `demo_cases.csv` | 10 |
| `dirty_expected.csv` | 10 |
| `dirty_journal.csv` | 5 |
| `dirty_recovered.csv` | 10 |
| `peer_leaders.csv` | 9240 |
| `peer_pairs.csv` | 41577 |
| `simulation_truth.csv` | 72000 |

### `C:\Users\Алексей\Desktop\Postcode\data\synthetic\energy_v2_network\heat-operations-v2-network-public.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `docs/data_dictionary.csv` | 285 |
| `docs/xlsx_feature_crosswalk.csv` | 176 |
| `data/synthetic/energy_v2_network/public/boilers.csv` | 620 |
| `data/synthetic/energy_v2_network/public/branches.csv` | 2000 |
| `data/synthetic/energy_v2_network/public/claim_payments.csv` | 40 |
| `data/synthetic/energy_v2_network/public/contracts.csv` | 19635 |
| `data/synthetic/energy_v2_network/public/contractual_events.csv` | 123 |
| `data/synthetic/energy_v2_network/public/heat_intervals.csv` | 72000 |
| `data/synthetic/energy_v2_network/public/heat_operation_hours.csv` | 72000 |
| `data/synthetic/energy_v2_network/public/heat_room_temperatures.csv` | 573192 |
| `data/synthetic/energy_v2_network/public/heating_seasons.csv` | 300 |
| `data/synthetic/energy_v2_network/public/locations.csv` | 100 |
| `data/synthetic/energy_v2_network/public/meters.csv` | 6545 |
| `data/synthetic/energy_v2_network/public/monthly_invoices.csv` | 72000 |
| `data/synthetic/energy_v2_network/public/passport_changes.csv` | 580 |
| `data/synthetic/energy_v2_network/public/passport_history.csv` | 2577 |
| `data/synthetic/energy_v2_network/public/readings.csv` | 242165 |
| `data/synthetic/energy_v2_network/public/resource_intervals.csv` | 235620 |
| `data/synthetic/energy_v2_network/public/rooms.csv` | 7961 |
| `data/synthetic/energy_v2_network/public/tariffs.csv` | 19635 |
| `data/synthetic/energy_v2_network/public/weather_daily.csv` | 109600 |

### `C:\Users\Алексей\Desktop\Postcode\data\synthetic\energy_v2_network_gas_personnel\heat-operations-v2-network-private_eval.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `counterfactuals.csv` | 6486 |
| `demo_cases.csv` | 10 |
| `dirty_expected.csv` | 10 |
| `dirty_journal.csv` | 5 |
| `dirty_recovered.csv` | 10 |
| `gas_events.csv` | 157 |
| `gas_input_defects.csv` | 658 |
| `gas_input_expected.csv` | 19620 |
| `peer_leaders.csv` | 9240 |
| `peer_pairs.csv` | 41577 |
| `personnel_events.csv` | 576 |
| `personnel_input_defects.csv` | 2412 |
| `personnel_input_expected.csv` | 72000 |
| `simulation_truth.csv` | 72000 |

### `C:\Users\Алексей\Desktop\Postcode\data\synthetic\energy_v2_network_gas_personnel\heat-operations-v2-network-public.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `docs/data_dictionary.csv` | 330 |
| `docs/xlsx_feature_crosswalk.csv` | 176 |
| `raw/gas_inputs.csv` | 19643 |
| `raw/personnel_inputs.csv` | 72084 |
| `data/synthetic/energy_v2_network/public/boilers.csv` | 620 |
| `data/synthetic/energy_v2_network/public/branches.csv` | 2000 |
| `data/synthetic/energy_v2_network/public/claim_payments.csv` | 40 |
| `data/synthetic/energy_v2_network/public/contracts.csv` | 19635 |
| `data/synthetic/energy_v2_network/public/contractual_events.csv` | 123 |
| `data/synthetic/energy_v2_network/public/gas_equipment.csv` | 19620 |
| `data/synthetic/energy_v2_network/public/heat_intervals.csv` | 72000 |
| `data/synthetic/energy_v2_network/public/heat_operation_hours.csv` | 72000 |
| `data/synthetic/energy_v2_network/public/heat_room_temperatures.csv` | 573192 |
| `data/synthetic/energy_v2_network/public/heating_seasons.csv` | 300 |
| `data/synthetic/energy_v2_network/public/locations.csv` | 100 |
| `data/synthetic/energy_v2_network/public/meters.csv` | 6545 |
| `data/synthetic/energy_v2_network/public/monthly_invoices.csv` | 72000 |
| `data/synthetic/energy_v2_network/public/passport_changes.csv` | 580 |
| `data/synthetic/energy_v2_network/public/passport_history.csv` | 2577 |
| `data/synthetic/energy_v2_network/public/personnel_payroll.csv` | 72000 |
| `data/synthetic/energy_v2_network/public/personnel_plan.csv` | 72000 |
| `data/synthetic/energy_v2_network/public/readings.csv` | 242165 |
| `data/synthetic/energy_v2_network/public/resource_intervals.csv` | 235620 |
| `data/synthetic/energy_v2_network/public/rooms.csv` | 7961 |
| `data/synthetic/energy_v2_network/public/tariffs.csv` | 19635 |
| `data/synthetic/energy_v2_network/public/weather_daily.csv` | 109600 |

### `C:\Users\Алексей\Desktop\Postcode\data\synthetic\energy_v2_network_gas_personnel_training\heat_gap_evaluation.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `heat_peer_gap.csv` | 9240 |

### `C:\Users\Алексей\Desktop\Postcode\data\synthetic\energy_v2_network_gas_personnel_training\training_by_resource.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `diagnostics/gas_realized_weather.csv` | 19620 |
| `electricity/features.csv` | 71640 |
| `electricity/targets.csv` | 71640 |
| `feature_catalog.csv` | 133 |
| `gas/features.csv` | 19620 |
| `gas/targets.csv` | 19620 |
| `heat/features.csv` | 71640 |
| `heat/targets.csv` | 71640 |
| `personnel/features.csv` | 71640 |
| `personnel/targets.csv` | 71640 |
| `water/features.csv` | 71640 |
| `water/targets.csv` | 71640 |

### `C:\Users\Алексей\Desktop\Postcode\data\synthetic\energy_v2_network_training\heat_gap_evaluation.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `heat_peer_gap.csv` | 9240 |

### `C:\Users\Алексей\Desktop\Postcode\data\synthetic\energy_v2_network_training\training_by_resource.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `electricity/features.csv` | 71640 |
| `electricity/targets.csv` | 71640 |
| `feature_catalog.csv` | 100 |
| `gas/features.csv` | 19620 |
| `gas/targets.csv` | 19620 |
| `heat/features.csv` | 71640 |
| `heat/targets.csv` | 71640 |
| `water/features.csv` | 71640 |
| `water/targets.csv` | 71640 |

### `C:\Users\Алексей\Desktop\Postcode\data\synthetic\leaderboard-demo.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `data/synthetic/energy_v1/evaluation/branches_full_truth.csv` | 2000 |
| `data/synthetic/energy_v1/evaluation/knn_heated_area_truth.csv` | 0 |
| `data/synthetic/energy_v1/evaluation/missing_readings_truth.csv` | 982 |
| `data/synthetic/energy_v1/public/branches.csv` | 2000 |
| `data/synthetic/energy_v1/public/contracts.csv` | 2000 |
| `data/synthetic/energy_v1/public/heat_intervals.csv` | 56834 |
| `data/synthetic/energy_v1/public/locations.csv` | 100 |
| `data/synthetic/energy_v1/public/meters.csv` | 1606 |
| `data/synthetic/energy_v1/public/readings.csv` | 59422 |
| `data/synthetic/energy_v1/public/tariffs.csv` | 5102 |
| `data/synthetic/energy_v1/public/weather_daily.csv` | 109600 |
| `data/synthetic/energy_v1/raw_import/raw_branches_sample.csv` | 8 |
| `data/synthetic/energy_v1/raw_import/raw_readings_sample.csv` | 9 |

### `C:\Users\Алексей\Desktop\Postcode\data\synthetic\seed-43.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `data/synthetic/energy_v1/evaluation/branches_full_truth.csv` | 2000 |
| `data/synthetic/energy_v1/evaluation/knn_heated_area_truth.csv` | 160 |
| `data/synthetic/energy_v1/evaluation/missing_readings_truth.csv` | 981 |
| `data/synthetic/energy_v1/public/branches.csv` | 2000 |
| `data/synthetic/energy_v1/public/contracts.csv` | 2000 |
| `data/synthetic/energy_v1/public/heat_intervals.csv` | 57303 |
| `data/synthetic/energy_v1/public/locations.csv` | 100 |
| `data/synthetic/energy_v1/public/meters.csv` | 1619 |
| `data/synthetic/energy_v1/public/readings.csv` | 59903 |
| `data/synthetic/energy_v1/public/tariffs.csv` | 5082 |
| `data/synthetic/energy_v1/public/weather_daily.csv` | 109600 |
| `data/synthetic/energy_v1/raw_import/raw_branches_sample.csv` | 8 |
| `data/synthetic/energy_v1/raw_import/raw_readings_sample.csv` | 9 |

### `C:\Users\Алексей\Desktop\Postcode\data\synthetic\seed-44.zip`

| Сущность или файл внутри архива | Найдено / исключено |
|---|---:|
| `data/synthetic/energy_v1/evaluation/branches_full_truth.csv` | 2000 |
| `data/synthetic/energy_v1/evaluation/knn_heated_area_truth.csv` | 0 |
| `data/synthetic/energy_v1/evaluation/missing_readings_truth.csv` | 1008 |
| `data/synthetic/energy_v1/public/branches.csv` | 2000 |
| `data/synthetic/energy_v1/public/contracts.csv` | 2000 |
| `data/synthetic/energy_v1/public/heat_intervals.csv` | 57528 |
| `data/synthetic/energy_v1/public/locations.csv` | 100 |
| `data/synthetic/energy_v1/public/meters.csv` | 1626 |
| `data/synthetic/energy_v1/public/readings.csv` | 60162 |
| `data/synthetic/energy_v1/public/tariffs.csv` | 5074 |
| `data/synthetic/energy_v1/public/weather_daily.csv` | 109600 |
| `data/synthetic/energy_v1/raw_import/raw_branches_sample.csv` | 8 |
| `data/synthetic/energy_v1/raw_import/raw_readings_sample.csv` | 9 |

## Подтверждённое состояние рабочих баз

На отдельном локальном PostgreSQL 18.6, `127.0.0.1:55432`, созданы `postcode_auth` и `postcode_ops`. В auth: 0 accounts, 0 credential_versions, 0 sessions. В ops: 0 сотрудников, сетей, ОПС, назначений, устройств, показаний, инцидентов и заявок. Служебные строки state_head и metadata не являются рабочим датасетом. Два запуска API подтвердили health=ok, is_demo=false и HTTP 404 для демонстрационного входа. План SQL истории устройства за период использовал Index Scan на локальной пустой таблице; нагрузочное испытание не проводилось.

Подтверждения: `outputs/postgres-runtime-verification.json`, `outputs/postgres-backend-tests.xml`. Исходные файлы не удалены и не заменены. Коммит и push не выполнялись.

## Что требуется для фактического переноса

Нужен JSON-экспорт реального рабочего состояния Postcode с подтверждённым происхождением и соседний SQLite-экспорт реальной телеметрии, если она есть. Нужен манифест с SHA-256, evidence происхождения и явным допуском ID по коллекциям/устройствам. Для вынесенных ранее хешей pgref нужен локально настроенный LEGACY_AUTH_DATABASE_DSN к прежней базе. Подробные команды и схема находятся в POSTGRESQL.md. Пароли, хеши и DSN в этом отчёте отсутствуют.

## Фактические результаты проверок

| Проверка | Результат |
|---|---|
| Полный backend `pytest -q` | **186 passed, 3 skipped**, 279.21 с; отчёт `outputs/postgres-backend-tests.xml` |
| Новые тесты на PostgreSQL | **9 сценариев прошли** в полном прогоне; отдельные временные базы, без записей в рабочие базы |
| Старый пароль и смена | Прошли: исходный Argon2id перенесён; новый пароль принят, прежний отклонён |
| Один инженер, два ОПС, отзыв, чужая сеть | Прошли через HTTP API; employee_id сохранён, прямой недоступный ОПС отклонён |
| Историческое назначение из аудита | Прошло: автор/даты выдачи и отзыва восстановлены; неизвестные авторы остаются NULL |
| Перенос устройства, истории, инцидента и заявки | Прошёл через импортёр, существующие API, график истории и карту; исполнитель и ОПС сохранены |
| Синхронизация и повтор пакета | Прошли на тестовом адаптере ZONT и штатном шлюзовом ingress; без дублей, NULL сохранён |
| Повтор импорта и сверка dry-run | Прошли; повтор не меняет число записей, количество переноса соответствует предварительному прогону |
| Смешанный источник с демо | Прошёл: демо-устройство, его показания, инцидент, заявка, задача и аудит исключены |
| Частичный сбой создания и смены пароля | Прошёл: неактивная версия не даёт входа; повтор восстанавливает связность, прежний пароль остаётся при откате ops |
| Миграции down/up, парный backup/restore | Прошли на изолированном PostgreSQL; после восстановления старый пароль работает, связи корректны |
| Отказ БД | HTTP 503; запись в прежние JSON/SQLite не выполняется |
| Рабочий API после двух запусков | Health 200, is_demo=false; демонстрационный вход 404; рабочих записей 0 |
| Изоляция демо при наличии рабочего .env | Прошла: JSON, demo ZONT, рабочие DSN отсутствуют; временный каталог удалён |
| Frontend Vitest | **19 файлов, 86 тестов прошли** |
| Frontend typecheck / production build | Прошли; сборка сообщает о существующем крупном JS chunk, без ошибки |
| Ruff всех изменённых Python-файлов | Прошёл |
| PowerShell запуск | `test_dev_script.ps1` прошёл; синтаксис `zont_demo.ps1` проверен |

Три пропуска: тест отсутствующей поставки 2.1 (`POSTCODE_RECEIPT_DEMO_DIR`), тест прежнего переноса метаданных (`OPS_METADATA_TEST_DSN`) и тест прежнего хранилища хешей (отдельный тестовый DSN). Новые две базы и их полный путь хранения проверены реальным PostgreSQL. Некритичное предупреждение Starlette/httpx относится к установленным зависимостям.

## Неподтверждённые проверки

Боевой аккаунт ZONT и реальные пароли пользователей недоступны. Вход, смена пароля, многократные назначения, полная цепочка телеметрии, дедупликация, исключение демо-производных и резервное восстановление проверяются на изолированных PostgreSQL-базах с тестовым адаптером. Ручная проверка интерфейса с реальными объектами и перенос реальных записей не подтверждены. Legacy-тесты отдельных прежних хранилищ и проверка отсутствующей поставки 2.1 требуют своих дополнительных источников.

## Дополнительные производные экспорты

Проверены также `heat_results` и `output/pdf`. Манифесты `heat_cards/demo`, `passport_completeness/demo` и `resource_usage/2025-12` имеют `is_synthetic=true` и SHA-256 синтетического архива; README и код CLI описывают остальные результаты как выходы тех же генераторов/моделей. Квитанция receipt-v1-900304-2025-12 — демонстрационный пример из tools/energy_dataset/receipt_examples.py. Эти файлы не являются дополнительным подтверждённым рабочим набором.

Ниже считаются строки CSV без заголовка; найдено = исключено, пригодно/перенесено/неоднозначно = 0. JSON-манифесты и модельные параметры не считаются рабочими сущностями.

| Производный CSV | Найдено | Перенесено | Исключено |
|---|---:|---:|---:|
| `heat_results/features.csv` | 36666 | 0 | 36666 |
| `heat_results/heat_cards/demo/cards.csv` | 12957 | 0 | 12957 |
| `heat_results/heat_cards/demo/investment.csv` | 2000 | 0 | 2000 |
| `heat_results/heat_cards/demo/location_reviews.csv` | 37 | 0 | 37 |
| `heat_results/heat_cards/demo/review_queue.csv` | 770 | 0 | 770 |
| `heat_results/heat_norm/search.csv` | 15 | 0 | 15 |
| `heat_results/leaderboard/demo/branches.csv` | 2000 | 0 | 2000 |
| `heat_results/leaderboard/demo/locations.csv` | 100 | 0 | 100 |
| `heat_results/leaderboard/demo/regions.csv` | 30 | 0 | 30 |
| `heat_results/lightgbm/predictions_2025.csv` | 11074 | 0 | 11074 |
| `heat_results/lightgbm/search.csv` | 24 | 0 | 24 |
| `heat_results/passport_completeness/demo/branches.csv` | 2000 | 0 | 2000 |
| `heat_results/passport_completeness/demo/fields.csv` | 14 | 0 | 14 |
| `heat_results/passport_completeness/demo/filials.csv` | 30 | 0 | 30 |
| `heat_results/passport_completeness/demo/regions.csv` | 30 | 0 | 30 |
| `heat_results/predictions_2024.csv` | 11056 | 0 | 11056 |
| `heat_results/predictions_2025.csv` | 11074 | 0 | 11074 |
| `heat_results/resource_usage/2025-12/usage.csv` | 6000 | 0 | 6000 |
| `output/pdf/receipt-v1-900304-2025-12.csv` | 1 | 0 | 1 |
