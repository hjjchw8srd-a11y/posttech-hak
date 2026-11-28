# Контракт синтетического датасета отопления ОПС v2 (`energy_v2`)

Статус документа: проект контракта по итогам доработки `DS-01` (замечания `R1`–`R5`, `C1` из `tasks/reports/DS-01_REVIEW.md`, на повторной проверке Codex).
Базовая кодовая основа: ветка `molget` (`5c36fd771b496006d0317c7d8c00deb6225f8eb5`), исходный архив `data/synthetic/heat-operations-demo.zip` (`energy_v1`).
Масштаб сети: 2 000 ОПС, 100 населённых пунктов РФ (~30 субъектов), горизонт `[2023-01-01, 2026-01-01)` (1 096 календарных дней, 36 месяцев).

Все данные набора `energy_v2` являются синтетическими (`is_synthetic = true`). Наименования субъектов РФ, населённых пунктов, их климат (`annual_mean_temp_c`, `annual_temp_amp_c`) берутся из `tools/energy_dataset/geography.py`; координаты соответствуют центроиду населённого пункта (`coord_precision = city_centroid`).

---

## 1. Закрытие замечаний DS-00 и DS-01_REVIEW

| ID | Суть замечания | Принятое решение в контракте `v2` | Статус |
|---|---|---|---|
| **DS-00 R1 / R1** | Неполнота входов (610 ОПС без высоты в v1); риск утечки через `actual_work_temp_c` / `actual_nonwork_temp_c` | Геометрия (`avg_ceiling_height_m`, `heated_volume_m3`) и все `core`-входы генерируются полными для 100% ОПС; популяция допустимых строк фиксируется до маскирования. Задан строгий **allowlist** признаков нормативного прогноза: `actual_work_temp_c` и `actual_nonwork_temp_c` (рассчитываемые из дефицита тепла) полностью исключены из нормативного прогноза во всех опытах `A–D` и используются только в контуре контроля комфорта/недотопа. Имена полей унифицированы. | Закрыто |
| **DS-00 R2 / R2** | Потеря интервалов на границах лет; обходное восстановление маскированных агрегатов из дочерних таблиц | Пересекающие `cutoff` интервалы сохраняются в `heat_intervals.csv`, учитываются в счётчике `cross_year_cutoff_boundary` и знаменателе покрытия и проверяются в `cross_boundary_eval`. Для зависимых полей определён единственный первичный источник в `raw_import/` (агрегаты котлов в `branches_raw` не дублируются — маскируется `rated_power_kw` в `boilers_raw.csv`); структурные флаги применимости защищены от маскирования пропусков; конвейер `D` изолирован от `public/` и `evaluation/`. | Закрыто |
| **DS-00 R3 / R3** | Неоднозначность источника аналогов и порядка переключения методов (`A` vs `B–D`, `cold_start`) | Разделены ML-контур (`A–D`) и контур аналогов. Для ML: `history_norm` -> `passport_weather_cold_start` (`A` — строго на входах `v1`, `B–D` — на расширенных входах `v1+v2`). Для аналогов: зафиксированы единое историческое окно (`>= 90` дней за 24 месяца строго `end_date <= month_start`, `>= 5` уникальных `branch_id != target`), метрика близости климата для `peer_relaxed`, и единая таблица переходов без противоречий. | Закрыто |
| **DS-00 R4 / R4** | Неполная схема таблиц, ключей, периодичности, весов агрегации, складов и истории капремонтов | Выбрана единственная таблица эксплуатации `heat_operation_hours.csv` и таблица температур воздуха `heat_room_temperatures.csv` с месячной периодичностью `(branch_id, room_id, month)` (для `warehouse`: `room_id = "WAREHOUSE_MAIN"`, приборы в `branches.csv`). Заданы веса агрегации (объём комнат и дни перекрытия). Паспорта зафиксированы неизменными на `2023–2025`, капремонты ограничены `<= 2022`. Описаны все поля `v1` и `v2`. | Закрыто |
| **DS-00 R5 / R5** | Токены неприменимости, склады и несоответствия в матрице 268 признаков | Единые машинные маркеры (`""`, `"not_applicable"`, `"no_roof"`, `"no_tambour"`, `0`/`0.0`). Раздел 7 заменён полной попозиционной таблицей всех **268** пунктов исходного списка (вкл. исправление п.72, п.193, п.203), проверенной на отсутствие пропусков и дублей. | Закрыто |
| **DS-00 R6 / R6** | Смешение эффекта признаков и пропусков, утечка KNN; новые погодные поля в опыте A | Заданы `A_clean`, `A_masked`, `B_clean`, `C`, `D` (`D_knn`, `D_group`, `D_lgb_native`) на единой популяции. Для `A` и `B–D` заданы отдельные поимённые allowlist-списки: `t_min_c`, `t_max_c`, `heating_season_active`, `season_elapsed_days` допущены **только в `B–D`**, а `season_id` исключён из входов моделей (`assert` отсутствия `v2`-полей в `A`). Банк доноров KNN, скейлеры и статистики обучаются строго на `train (2023)` без `unseen_branches`. | Закрыто |
| **DS-00 R7 / R7 / C1** | Неопределённость порядка импутации и агрегации котлов/приборов; формула MAE/bootstrap; открытый допуск `0%`/`+2%` | Зафиксирован единый порядок `разбор и ключи -> split -> импутация первичных полей -> агрегация`, с сохранением `NaN` в агрегате (`boiler_total_power_kw`, `boiler_weighted_efficiency`, `heater_units_count`, `dominant_emitter_type`) при хотя бы одной неизвестной составляющей (вкл. тест-кейс с двумя котлами для `KNN`/`group`/`native_nan`). Определены pooled MAE и кластерный bootstrap. Выбор допуска `0%` или `+2%` остаётся открытым решением владельца до запуска `DS-05`. | Статистика и порядок закрыты; допуск — открыто для владельца (до `DS-05`) |

---

## 2. Единица прогноза, применимость, границы лет и покрытие

### 2.1. Единица прогноза и целевая переменная
- **Единица прогноза:** одно ОПС `branch_id` за один закрытый интервал индивидуального учёта отопления `interval_id` = `[start_date, end_date)` (включая `start_date`, исключая `end_date`).
- **Целевая переменная:** `branch_attributed_gcal` (Гкал за интервал `[start_date, end_date)`).

### 2.2. Правила применимости объектов и интервалов (фиксируются ДО маскирования)
До маскирования второстепенных полей формируется эталонный реестр `evaluation/admissible_universe.csv`:

| Группа объектов / интервалов | `is_admissible_forecast` | `is_admissible_peer_month` | Причина исключения (`exclusion_reason`) |
|---|---|---|---|
| `heating_type = "electric_only"` | `false` | `false` | `electric_heating` |
| `has_meter = false` (безучётная аренда) | `false` | `false` | `no_heat_meter` |
| `accounting_boundary = "whole_building_shared"` | `false` | `false` | `shared_meter` |
| `meter_scope = "heating_and_dhw"` | `false` | `false` | `heat_and_dhw` |
| `branch_individual` + `heating_only` + неактивный интервал (`end_date <= active_from`) | `false` | `false` | `branch_inactive` |
| `branch_individual` + `heating_only` + `duration_days > 0`, но неполный/объединённый месяц | **`true`** | `false` (`non_monthly_interval`) | Прогноз по погоде за фактический `[start_date, end_date)` строится всегда |
| `branch_individual` + `heating_only` + полный месяц `[YYYY-01, next_month-01)` + `hdd_per_day >= 5` + `cold_share >= 0.20` + `operating_hours > 0` и `>= 0.70 * scheduled_hours` | **`true`** | **`true`** | Входит и в ML-прогноз, и в оценку по аналогам |

При `payment_scheme = "fixed_rent_all_inclusive"` и наличии индивидуального счётчика `heating_only` расход прогнозируется на общих основаниях (`is_admissible_forecast = true`), а денежный эффект перерасхода равен `0.00 ₽` (`excess_price_status = "fixed_rent"`).

### 2.3. Обязательные входы и 100% полнота
Все обязательные входы защищены от маскирования пропусков (`required_core` / структурные индикаторы) и имеют 0% пропусков в `public/` и `raw_import/`:
- **Общие обязательные входы `v2` (для 100% строк `is_admissible_forecast = true`):** `branch_id`, `location_id`, `interval_id`, `meter_id`, `contract_id`, `start_date`, `end_date`, `duration_days > 0`, `months_spanned`, `accounting_boundary`, `meter_scope`, `is_individual_comparable`, `object_type` (вкл. `warehouse`), `placement_type`, `heating_type`, `weekly_schedule`, `active_from`, `total_area_m2 > 0`, `heated_area_m2` (`0 < heated <= total`), `avg_ceiling_height_m > 0`, `heated_volume_m3 > 0`, `total_volume_m3 >= heated_volume_m3`, `building_floors >= 1`, `target_indoor_temp_c`, непрерывный ряд `weather_daily.csv` за `[start_date, end_date)` (`t_mean_c`, `t_min_c`, `t_max_c`, `hdd_18`, `heating_season_active`).
- **Защищённые структурные флаги применимости:** `branch_on_top_floor`, `roof_in_thermal_envelope`, `has_vestibule`, `has_heat_curtain`, `has_major_overhaul`, `gate_count`, `boiler_count`, `exterior_door_count`, `gates_included_in_door_minutes`, `installed_before_2023`.

### 2.4. Интервалы на границах лет и знаменатели покрытия (R2)
1. **Запрет произвольного дробления:** объединённые интервалы при `reading_status = "missing"` остаются единой строкой `[start_date, end_date)` в `public/heat_intervals.csv`.
2. **Основной сплит экспериментов `A–D`:**
   - `Train (2023)`: `end_date <= "2024-01-01"`, только ОПС с `active_from <= "2023-01-01"` и вне `unseen_branches`.
   - `Validation / Calibration (2024)`: `start_date >= "2024-01-01"` и `end_date <= "2025-01-01"`.
   - `Test (2025)`: `start_date >= "2025-01-01"` и `end_date <= "2026-01-01"`.
   - Интервалы с `start_date < cutoff < end_date` (`2024-01-01` или `2025-01-01`) в замороженном сплите `A–D` исключаются из обучения и оценки с явной причиной `cross_year_cutoff_boundary`.
3. **Знаменатели покрытия и расширяющаяся проверка:**
   - `strict_split_coverage = scored_in_test / admissible_strict_test` (должен быть `100.0%`).
   - `all_admissible_reconciliation`: `admissible_total == scored_in_splits + excluded_cross_year_boundary`.
   - **Дополнительный прогон `cross_boundary_eval` (`DS-05`):** все допустимые интервалы, пересекающие `"2025-01-01"`, дополнительно оцениваются моделью и исторической статистикой, обученными строго до `cutoff_i = start_date` каждого такого интервала.

---

## 3. Детерминированное дерево методов прогнозирования (R3)

Каждый прогноз обязан содержать: `expected_gcal >= 0`, `method_used`, `fallback_reason`, `peer_count`, `history_source`.

### 3.1. Контур ML-экспериментов `A–D` (`DS-05`, 100% покрытие `is_admissible_forecast = true`)
Внутри ML-контура последовательность едина и не зависит от наличия аналогов:
1. Если у ОПС имеется `>= 2` прошлых холодных интервалов (`hdd_per_day >= 18`, `branch_attributed_gcal > 0`) с `end_date <= cutoff` -> **`history_norm`** (`fallback_reason = "none"`, `history_source = "branch_history"`).
2. Иначе (новые ОПС `active_from >= cutoff` или `< 2` холодных интервалов) -> **`passport_weather_cold_start`** (`fallback_reason = "no_branch_history"`, `history_source = "none_cold_start"`, `peer_count = 0`).
   - **Для опытов `A_clean` и `A_masked`:** модель `passport_weather_cold_start` использует **строго `v1`-признаки** из allowlist `A` (без `heated_volume_m3` и новых полей `v2`), заменяя `past_intensity` групповой медианой по `(climate_profile, object_type, placement_type)`, вычисленной на `train`.
   - **Для опытов `B_clean`, `C`, `D`:** модель `passport_weather_cold_start` представляет собой отдельный `LGBMRegressor`, обученный на `train` **строго без `past_intensity` и `past_heat_estimate`**, на полном наборе независимых паспортных (вкл. `heated_volume_m3`, ограждения, завесу, уставку) и погодных признаков `B/C/D`.

### 3.2. Контур оценки по аналогам (закрытый месяц `month`, `[month_start, month_end)`)
- **Единый источник исторических доноров для нормы (`peer_historical`):** доноры отбираются **строго из закрытых периодов до начала оцениваемого месяца (`end_date <= month_start`) за скользящее окно 24 месяца** (не менее `MIN_HISTORY_DAYS = 90` отопительных дней с `hdd_per_day >= 5` на одного донора); удельная интенсивность донора считается как `sum(branch_attributed_gcal) / sum(heated_area_m2 * hdd_18)`, что автоматически нормирует разницу погоды.
- **Операционный скрининг текущего месяца (`same_month_peers`, вспомогательный индикатор сети):** если сравниваются ОПС внутри одного закрытого месяца `month`, это помечается отдельным режимом `same_month_peers` и **не смешивается** с исторической нормой `peer_historical`.
- **Обязательное правило исключения оцениваемого ОПС и уникальности:** во всех расчётах по аналогам строго `donor.branch_id != target.branch_id`, а порог `MIN_PEERS = 5` (максимум `MAX_PEERS = 15` ближайших) считается строго по **числу уникальных `branch_id` доноров** (а не по числу интервалов!).
- **Метрика близости климата для `peer_relaxed`:** на основе `annual_mean_temp_c` ($T$) и `annual_temp_amp_c` ($A$) из `locations.csv`:
  $$d_{\text{climate}}(l_1, l_2) = \frac{|T_1 - T_2|}{3.0} + \frac{|A_1 - A_2|}{4.0}$$
  Совместимыми считаются локации с $d_{\text{climate}} \le 1.5$ и $|T_1 - T_2| \le 3.0\ ^\circ\text{C}$ (приоритет сортировки: сначала совпадение `climate_profile`, затем минимальное $d_{\text{climate}}$, затем расстояние по площади/часам).

**Таблица переходов контура аналогов:**

| Условие входа | Применяемый метод (`method_used`) | `fallback_reason` | Условие успеха и следующий шаг |
|---|---|---|---|
| `is_admissible_peer_month == false` | Напрямую ML-контур (`history_norm` или `passport_weather_cold_start`) | `non_monthly_interval` / `low_heating_load` / `modified_operations` | Всегда 100% результат |
| `is_admissible_peer_month == true` -> отбор `>= 5` уникальных доноров в точной корзине `(climate_profile, placement_type, heating_type, object_group)`, площадь `[0.5x; 2x]`, часы `[0.7x; x/0.7]`, `cold_share ± 0.30` | **`peer_exact`** | `none` | Успех при `peer_count >= 5` и `iqr_ratio <= 0.8`. Иначе -> `peer_relaxed` |
| Неудача `peer_exact` -> снятие точного `object_group` внутри `placement_type`, расширение площади до `[0.35x; 2.85x]` и климата до $d_{\text{climate}} \le 1.5$ | **`peer_relaxed`** | `insufficient_peers` или `wide_peer_iqr` | Успех при `peer_count >= 5` и `iqr_ratio <= 1.0`. Иначе -> ML-контур |
| Неудача `peer_relaxed` и есть `>= 2` холодных интервалов ОПС до `month_start` | **`history_norm`** | `insufficient_peers` или `wide_peer_iqr` | Всегда 100% результат |
| Неудача `peer_relaxed` и нет истории ОПС до `month_start` | **`passport_weather_cold_start`** | `no_branch_history` | Всегда 100% результат |

---

## 4. Временная доступность, режимы и allowlist нормативного прогноза (R1, R4)

### 4.1. Режимы работы
- **Базовый режим `v2` (обязательный для `DS-02`–`DS-06`):** **оценка ожидаемого расхода за закрытый интервал `[start_date, end_date)` по известной фактической погоде и закрытым показаниям**.
- **Расширение Stage B (вынесено за пределы `DS-02`–`DS-06`):** прогноз будущего периода по таблице архивных прогнозов погоды `weather_forecasts.csv` (`location_id`, `issued_at`, `target_date`, `horizon_days`, `forecast_t_*`). Требует отдельной команды владельца.

### 4.2. Исключение зависимых от нарушения входов (R1)
1. **Жёсткий allowlist нормативного прогноза:** в расчёт `expected_gcal` во всех опытах `A–D` **запрещено** передавать:
   - фактические комнатные температуры `actual_work_temp_c`, `actual_nonwork_temp_c` (и любые производные от них),
   - замеры теплоносителя `heat_quality_observations.csv` и жалобы `heat_quality_complaints.csv`,
   - фактический расход/показания текущего или будущего интервалов (`end_reading_gcal`, `consumption_gcal`, `branch_attributed_gcal`, `cost_rub`),
   - скрытые поля `evaluation/*`.
2. **Контур контроля комфорта и качества:** `actual_work_temp_c` и `actual_nonwork_temp_c` используются исключительно для детектирования недотопа (`actual_work_temp_c < target_indoor_temp_c - 1.5 °C`) и проверки физической согласованности генератора `DS-02`.
3. **Обязательный инвариант-тест в `DS-05`:** при изменении только фактической комнатной температуры и/или факта поставки тепла (сценарии недотопа/перетопа) при неизменных паспорте, уставке `target_indoor_temp_c` и погоде нормативный прогноз `expected_gcal` обязан оставаться **идентичным (`max |Δexpected_gcal| == 0.0`)**.
4. **Ограничение итоговой длительности сезона:** признак `season_duration_days` имеет доступность `post_season_end` и в нормативном прогнозе внутри ещё не завершённого отопительного сезона **запрещён** (допустимо только `season_elapsed_days` на `end_date`).
5. **Неизменность паспорта во времени (R4):** характеристики `branches.csv`, `rooms.csv`, `boilers.csv` неизменны на всём горизонте `[2023-01-01, 2026-01-01)`; капремонт может относиться только к прошлому до старта наблюдения (`build_year <= last_overhaul_year <= 2022`).

---

## 5. Схемы таблиц, агрегация, склады и правила применимости (R4, R5)

Формат публичных CSV: UTF-8, `,`, `\n`, десятичная точка `.`.

### 5.1. Перечень таблиц архива `energy_v2`
- `public/locations.csv` — ПК `location_id` (добавляется `annual_mean_temp_c`, `annual_temp_amp_c` для воспроизводимого `peer_relaxed`, либо читаются из справочника локаций).
- `public/branches.csv` — ПК `branch_id`, FK `location_id` (неизменные паспорта на `2023–2025`).
- `public/rooms.csv` — ПК `room_id`, FK `branch_id`. Создаётся для всех ОПС, **кроме `object_type = "warehouse"`**.
- `public/boilers.csv` — ПК `boiler_id`, FK `branch_id`. Создаётся **только** для `heating_type in {"own_boiler_gas", "own_boiler_solid_fuel"}`.
- `public/weather_daily.csv` — ПК `(location_id, date)`, FK `location_id`.
- `public/heating_seasons.csv` — ПК `season_id`, FK `location_id`.
- `public/meters.csv` (ПК `meter_id`), `public/readings.csv` (ПК `reading_id`), `public/contracts.csv` (ПК `contract_id`), `public/tariffs.csv` (ПК `tariff_id`), `public/heat_intervals.csv` (ПК `interval_id`).
- `public/heat_operation_hours.csv` — **единственная** таблица фактической эксплуатации, ПК `(branch_id, month)`, месячная периодичность `YYYY-MM` для всех активных месяцев ОПС.
- `public/heat_room_temperatures.csv` — **единственная** таблица температурного режима воздуха, ПК `(branch_id, room_id, month)`, месячная периодичность `YYYY-MM`.
- Операционные таблицы `heat_service_notices.csv`, `heat_quality_terms.json`, `heat_quality_observations.csv`, `heat_quality_complaints.csv` (без изменений совместимости с `v1`).

### 5.2. Точные правила для складов, комнат, агрегации и весов (R4, R5)
1. **Склады (`object_type = "warehouse"`):**
   - В `rooms.csv` строк для `warehouse` **нет** (0 строк).
   - `total_area_m2`, `heated_area_m2`, `avg_ceiling_height_m`, `total_volume_m3 = round(total_area_m2 * avg_ceiling_height_m, 2)`, `heated_volume_m3 = round(heated_area_m2 * avg_ceiling_height_m, 2)`, а также `dominant_emitter_type` (`air_heaters`, `registers`, `radiators`, `convectors`) и `heater_units_count >= 1` задаются непосредственно в `branches.csv`.
   - В `heat_room_temperatures.csv` для склада используется единственное зарезервированное значение **`room_id = "WAREHOUSE_MAIN"`** (для не-складов — конкретный `room_id` из `rooms.csv`).
2. **Не-склады (6 остальных `object_type`):**
   - Обязательные балансы `rooms.csv -> branches.csv`:
     - `branches.total_area_m2 == round(sum(room.area_m2), 1)`,
     - `branches.heated_area_m2 == round(sum(room.area_m2 * room.heated_share), 1)`,
     - `branches.total_volume_m3 == round(sum(room.area_m2 * room.height_m), 2)`,
     - `branches.heated_volume_m3 == round(sum(room.area_m2 * room.heated_share * room.height_m), 2)` (двойной свет отражается высотой `height_m in [4.50, 8.50]` при `is_double_height = true`, считается один раз!),
     - `branches.avg_ceiling_height_m == round(sum(room.area_m2 * room.height_m) / branches.total_area_m2, 2)`,
     - `branches.heater_units_count == sum(room.emitter_count)`.
3. **Агрегация до 1 строки ОПС за интервал (выполняется строго ПОСЛЕ импутации первичных полей и строго ДО join с `heat_intervals.csv`, см. п. 8.2):**
   - **`boilers_raw -> branches` (`boiler_total_power_kw`, `boiler_weighted_efficiency`):**
     - если `boiler_count == 0` (`central_water` / `electric_only`), то `boiler_total_power_kw = 0.00` и `boiler_weighted_efficiency = "not_applicable"`;
     - если `boiler_count >= 1`, агрегаты вычисляются **только при наличии и известности всех $k = \text{boiler\_count}$ составляющих**: `boiler_total_power_kw = sum(rated_power_kw)` и `boiler_weighted_efficiency = sum(rated_power_kw * efficiency_pct) / boiler_total_power_kw`. Если у **хотя бы одного** котла `rated_power_kw` остаётся `NaN` (как в `D_lgb_native` или при отказе импутации), то **весь агрегат `boiler_total_power_kw = NaN` (`unknown`) и `boiler_weighted_efficiency = NaN`** (частичное суммирование известных котлов запрещено!). Если у всех котлов известна `rated_power_kw`, но хотя бы у одного `efficiency_pct` = `NaN` -> `boiler_weighted_efficiency = NaN`.
   - **`rooms_raw -> branches` (`heater_units_count`, `dominant_emitter_type`):**
     - для `warehouse` берутся из `branches_raw`;
     - для не-складов: если хотя бы у одной отапливаемой комнаты (`heated_share > 0`) `emitter_count` остаётся `NaN` -> `heater_units_count = NaN` (ноль `0` допустим только если все составляющие известны и равны `0`); если хотя бы у одной отапливаемой комнаты `emitter_type` остаётся `NaN` -> `dominant_emitter_type = NaN`.
   - **`heat_operation_hours_raw -> (branch_id, interval_id)`:** для интервала `[start_date, end_date)`, пересекающегося с месяцами $m \in M$ ($d_m$ календарных дней пересечения, $\sum_m d_m = \text{duration\_days}$):
     - `operating_hours_interval = sum_m operating_hours_{b,m} * (d_m / days_in_month_m)` (для одного целого месяца — точное `operating_hours_{b,m}`),
     - `door_open_minutes_per_day_interval = sum_m (d_m * door_open_minutes_per_day_{b,m}) / duration_days`, но **только если `door_open_minutes_per_day_{b,m}` известен во всех пересекающихся месяцах $m \in M$**; при хотя бы одном `NaN` -> `door_open_minutes_per_day_interval = NaN`.
   - **`heat_room_temperatures.csv -> (branch_id, interval_id)` (только для контура комфорта!):**
     - сначала по отапливаемым помещениям ($r: \text{heated\_share}_r > 0$, либо единственный `WAREHOUSE_MAIN`) с весом по отапливаемому объёму $w_r = \text{area}_r \cdot \text{heated\_share}_r \cdot \text{height}_r$ (исключая редкие $w_r = 0$), затем по календарным дням $d_m$ пересечения с месяцами:
       $$\overline{T}_{\text{interval}} = \sum_m \frac{d_m}{\text{duration\_days}} \cdot \frac{\sum_r w_r \, T_{b,r,m}}{\sum_r w_r}$$
4. **Канонические маркеры отсутствия, неизвестности и неприменимости:**
   - **Фактический ноль:** `0` / `0.00` при истинном флаге отсутствия (`has_heat_curtain = false => curtain_installed_power_kw = 0.00`, `gate_count = 0 => gate_total_area_m2 = 0.00`, `boiler_count = 0 => boiler_total_power_kw = 0.00`).
   - **Неприменимость:** `"not_applicable"`, а также специализированные каноны `"no_roof"` (при `roof_in_thermal_envelope = false`, отображается как `no roof`) и `"no_tambour"` (при `has_vestibule = false`, в сыром вводе принимает `no tambuor`, `no tambour`, `нет тамбура`). Все три токена входят в `NON_APPLICABLE_TOKENS = {"not_applicable", "no_roof", "no_tambour"}` при подсчёте полноты и валидации.
   - **Неизвестность:** пустая строка `""` в CSV (`NaN`/`"unknown"` после чтения). Зависимые от отсутствующего объекта поля строго принимают `"not_applicable"`, а не `""`.

---

## 6. Полный словарь всех полей таблиц `energy_v2`

Обозначения:
- **Обяз.:** `core` (не маскируется, 0% пропусков), `core_flag` (защищённый структурный флаг/счётчик, не маскируется), `secondary` (разрешено маскировать 5–15% *применимых* ячеек в `DS-03`), `derived` (агрегат/вычисляемое, в `raw_import` не дублируется), `target` (целевое показание/расход).
- **Allowlist (`Norm`):** `A` (только `v1`), `B-D` (`v1+v2`), `CS` (только `cold_start` `B-D`), `NO` (запрещено в нормативном прогнозе!).

### 6.1. `public/locations.csv` (ключ `location_id`, 100 строк)
| Поле | Тип | Ед. | Диапазон / enum | Обяз. | Применимость | Доступность | Маск. | Norm |
|---|---|---|---|---|---|---|---|---|
| `location_id` | string | — | `LOC-001`..`LOC-100` | `core` | Все | `static_passport` | нет | Ключ |
| `region_code` | string | — | 2 цифры субъекта РФ | `core` | Все | `static_passport` | нет | Ключ |
| `region_name` | string | — | Субъект РФ | `core` | Все | `static_passport` | нет | NO |
| `federal_district` | string | — | Федеральный округ | `core` | Все | `static_passport` | нет | NO |
| `settlement_name` | string | — | Населённый пункт | `core` | Все | `static_passport` | нет | NO |
| `settlement_type` | enum | — | `город`, `пгт`, `село` | `core` | Все | `static_passport` | нет | NO |
| `climate_profile` | enum | — | 11 профилей `geography.py` | `core` | Все | `static_passport` | нет | `A`, `B-D` |
| `latitude` | float(4) | ° | центроид НП | `core` | Все | `static_passport` | нет | NO |
| `longitude` | float(4) | ° | центроид НП | `core` | Все | `static_passport` | нет | NO |
| `annual_mean_temp_c` | float(1) | °C | `[-12.0, 16.0]` | `core` | Все | `static_passport` | нет | `B-D` (и `peer_relaxed`) |
| `annual_temp_amp_c` | float(1) | °C | `[8.0, 30.0]` | `core` | Все | `static_passport` | нет | `B-D` (и `peer_relaxed`) |
| `coord_precision` | const | — | `city_centroid` | `core` | Все | `static_passport` | нет | NO |
| `is_synthetic` | const | — | `true` | `core` | Все | `static_passport` | нет | NO |

### 6.2. `public/branches.csv` (ключ `branch_id`, 2 000 строк — ВСЕ поля `v1` + `v2`)
| Поле | Происх. | Тип | Ед. | Диапазон / enum | Обяз. | Применимость | Доступность | Маск. | Norm |
|---|---|---|---|---|---|---|---|---|---|
| `branch_id` | v1 | string | — | `OPS-0001`..`OPS-2000` | `core` | Все | `static_passport` | нет | Ключ |
| `filial_id` | v1 | string | — | `FIL-xx` | `core` | Все | `static_passport` | нет | NO |
| `filial_name` | v1 | string | — | Наименование филиала | `core` | Все | `static_passport` | нет | NO |
| `location_id` | v1 | string | — | FK -> `locations` | `core` | Все | `static_passport` | нет | Ключ |
| `synthetic_address` | v1 | string | — | Условный адрес | `core` | Все | `static_passport` | нет | NO |
| `active_from` | **v2** | date | YYYY-MM-DD | `[2023-01-01, 2025-06-01]` | `core` | Все | `static_passport` | нет | Фильтр |
| `object_type` | v1+**v2** | enum | — | 6 типов v1 + `warehouse` | `core` | Все | `static_passport` | нет | `A`, `B-D` |
| `placement_type` | v1 | enum | — | `embedded`, `detached` | `core` | Все | `static_passport` | нет | `A`, `B-D` |
| `building_archetype` | v1+**v2** | enum | — | Архетипы v1 + складские | `secondary` | Все | `static_passport` | **да** | `B-D` |
| `total_area_m2` | v1 | dec(1) | м² | `> 0` | `core` | Все (`= sum(rooms.area)` для не-складов) | `static_passport` | нет | `A`, `B-D` |
| `heated_area_m2` | v1 | dec(1) | м² | `(0, total_area_m2]` | `core` | Все | `static_passport` | нет | `A`, `B-D` |
| `avg_ceiling_height_m` | v1->**core** | dec(2) | м | `[2.40, 12.00]` | `core` | Все | `static_passport` | нет | `A`, `B-D` |
| `total_volume_m3` | **v2** | dec(2) | м³ | `>= heated_volume_m3` | `core` | Все | `static_passport` | нет | `B-D` |
| `heated_volume_m3` | **v2** | dec(2) | м³ | `> 0` | `core` | Все | `static_passport` | нет | `B-D` |
| `building_floors` | v1 | int | эт. | `[1, 30]` | `core` | Все | `static_passport` | нет | `A`, `B-D` |
| `branch_on_top_floor` | **v2** | enum | — | `true`, `false`, `not_applicable` | `core_flag` | `embedded`; для `detached` -> `not_applicable` | `static_passport` | нет | `B-D` |
| `build_year` | v1 | int | год | `[1920, 2022]` | `secondary` | Все | `static_passport` | **да** | `A`, `B-D` |
| `has_major_overhaul` | **v2** | bool | — | `true`, `false` | `core_flag` | Все | `static_passport` | нет | `B-D` |
| `last_overhaul_year` | **v2** | int/tok | год | `[build_year, 2022]` или `not_applicable` | `secondary` | `has_major_overhaul=true`, иначе `not_applicable` | `static_passport` | **да** | `B-D` |
| `cooled_area_m2` | **v2** | dec(1) | м² | `[0.0, total_area_m2]` | `secondary` | Все | `static_passport` | **да** | `B-D` |
| `wall_material` | v1 | enum | — | `brick`, `panel`, `monolith`, `wood`, `aerated_concrete`, `modular_sandwich` | `secondary` | Все | `static_passport` | **да** | `A`, `B-D` |
| `insulation_level` | v1 | enum | — | `none`, `basic`, `modern_standard`, `high_retrofitted` | `secondary` | Все | `static_passport` | **да** | `A`, `B-D` |
| `insulation_material` | **v2** | enum | — | `mineral_wool`, `eps_foam`, `pir_pur`, `wood_fiber`, `none` | `secondary` | `none` если `insulation_level=none` | `static_passport` | **да** | `B-D` |
| `window_type` | v1 | enum | — | `old_wood_double`, `pvc_double_pane`, `pvc_triple_energy_saving` | `secondary` | Все (`not_applicable` при `glazing=0`) | `static_passport` | **да** | `A`, `B-D` |
| `adjacent_heated_spaces` | v1 | enum | — | 4 значения или `not_applicable` | `secondary` | `embedded`; `detached` -> `not_applicable` | `static_passport` | **да** | `A`, `B-D` |
| `facade_area_m2` | **v2** | dec(1) | м² | `> 0` | `secondary` | Все | `static_passport` | **да** | `B-D` |
| `facade_glazing_ratio` | **v2** | dec(3) | доля | `[0.000, 0.900]` | `secondary` | Все | `static_passport` | **да** | `B-D` |
| `door_airtightness` | **v2** | enum | — | `poor`, `standard`, `tight` | `secondary` | Все | `static_passport` | **да** | `B-D` |
| `window_airtightness` | **v2** | enum | — | `poor`, `standard`, `tight`, `not_applicable` | `secondary` | Если `facade_glazing_ratio > 0` | `static_passport` | **да** | `B-D` |
| `roof_in_thermal_envelope` | **v2** | bool | — | `true`, `false` | `core_flag` | `true` для `detached` или `branch_on_top_floor=true` | `static_passport` | нет | `B-D` |
| `roof_material` | **v2** | enum | — | `metal_profile`, `rolled_bitumen`, `slate_shingle`, `sandwich_roof`, `concrete_slab`, `no_roof` | `secondary` | `no_roof` при `roof_in_thermal_envelope=false` | `static_passport` | **да** (только при `true`) | `B-D` |
| `roof_insulated` | **v2** | enum | — | `yes`, `partial`, `no`, `not_applicable` | `secondary` | `not_applicable` при `roof_in_thermal_envelope=false` | `static_passport` | **да** (при `true`) | `B-D` |
| `floor_material` | **v2** | enum | — | `concrete_on_ground`, `reinforced_slab`, `wood_joist`, `composite_insulated` | `secondary` | Все | `static_passport` | **да** | `B-D` |
| `floor_insulated` | **v2** | enum | — | `yes`, `partial`, `no` | `secondary` | Все | `static_passport` | **да** | `B-D` |
| `thermal_bridges_level` | **v2** | enum | — | `low`, `moderate`, `high` | `secondary` | Все | `static_passport` | **да** | `B-D` |
| `has_vestibule` | **v2** | bool | — | `true`, `false` | `core_flag` | Все | `static_passport` | нет | `B-D` |
| `vestibule_state` | **v2** | enum | — | `standard_vestibule`, `double_vestibule`, `no_tambour` | `secondary` | `no_tambour` при `has_vestibule=false` | `static_passport` | **да** (при `true`) | `B-D` |
| `vestibule_heated` | **v2** | enum | — | `true`, `false`, `not_applicable` | `secondary` | `not_applicable` при `has_vestibule=false` | `static_passport` | **да** (при `true`) | `B-D` |
| `gate_count` | **v2** | int | шт | `[0, 12]` | `core_flag` | Все (`0` = ворот нет) | `static_passport` | нет | `B-D` |
| `gate_total_area_m2` | **v2** | dec(2) | м² | `0.00` или `> 0` | `secondary` | `0.00` при `gate_count=0` | `static_passport` | **да** (при `>0`) | `B-D` |
| `exterior_door_count` | **v2** | int | шт | `[1, 10]` | `core_flag` | Все | `static_passport` | нет | `B-D` |
| `exterior_door_total_area_m2` | **v2** | dec(2) | м² | `> 0` | `secondary` | Все | `static_passport` | **да** | `B-D` |
| `gates_included_in_door_minutes` | **v2** | bool | — | `true`, `false` | `core_flag` | Все (`false` при `gate_count=0`) | `static_passport` | нет | `B-D` |
| `has_heat_curtain` | **v2** | bool | — | `true`, `false` | `core_flag` | Все | `static_passport` | нет | `B-D` |
| `curtain_operational` | **v2** | enum | — | `true`, `false`, `not_applicable` | `secondary` | `not_applicable` при `false` | `static_passport` | **да** (при `true`) | `B-D` |
| `curtain_installed_power_kw` | **v2** | dec(2) | кВт | `0.00` или `(0, 60.0]` | `secondary` | `0.00` при `false`; неисправная > 0 | `static_passport` | **да** (при `true`) | `B-D` |
| `heating_type` | v1 | enum | — | `central_water`, `own_boiler_gas`, `own_boiler_solid_fuel`, `electric_only` | `core` | Все | `static_passport` | нет | `A`, `B-D` |
| `weather_automation` | v1 | enum | — | `yes`, `no`, `not_applicable` | `secondary` | `not_applicable` при `electric_only` | `static_passport` | **да** (при != el.) | `A`, `B-D` |
| `weekly_schedule` | v1 | enum | — | 5 графиков v1 | `core` | Все | `static_passport` | нет | `B-D` |
| `fuel_type` | **v2** | enum | — | `natural_gas`, `lpg`, `coal`, `wood_pellets`, `not_applicable` | `secondary` | Только `own_boiler_*` | `static_passport` | **да** (при котле) | `B-D` |
| `boiler_count` | **v2** | int | шт | `[0, 6]` | `core_flag` | `0` при ЦО/электро; `>= 1` при `own_boiler_*` | `static_passport` | нет | `B-D` |
| `boiler_total_power_kw` | **v2** | dec(2) | кВт | `0.00` или `> 0` | `derived` | В `public/` = `sum(boilers.rated_power_kw)`; в `raw_import/` НЕ дублируется (маскируется `boilers_raw.rated_power_kw`) | `static_passport` | см. R2 | `B-D` |
| `heater_units_count` | **v2** | int | шт | `[0, 120]` | `derived`/`secondary` | Для `warehouse` — в `branches_raw` (маскируется); для не-складов — агрегат из `rooms_raw.emitter_count` | `static_passport` | **да** (перв.) | `B-D` |
| `dominant_emitter_type` | **v2** | enum | — | `radiators`, `convectors`, `registers`, `air_heaters`, `underfloor`, `mixed` | `derived`/`secondary` | Для `warehouse` — в `branches_raw`; для не-складов — из `rooms` | `static_passport` | **да** (перв.) | `B-D` |
| `zonal_control_capable` | **v2** | bool | — | `true`, `false` | `secondary` | Все | `static_passport` | **да** | `B-D` |
| `hydraulic_balancing_present` | **v2** | enum | — | `true`, `false`, `not_applicable` | `secondary` | `not_applicable` при `electric_only` | `static_passport` | **да** | `B-D` |
| `pipe_insulation_state` | **v2** | enum | — | `good`, `partial`, `none`, `not_applicable` | `secondary` | `none` = голые трубы; без труб -> `not_applicable` | `static_passport` | **да** | `B-D` |
| `target_indoor_temp_c` | **v2** | dec(1) | °C | `[14.0, 23.0]` | `core` | Все (не снижается при недотопе) | `static_passport` | нет | `B-D` |
| `is_synthetic` | v1 | const | — | `true` | `core` | Все | `static_passport` | нет | NO |

### 6.3. Остальные таблицы `public/` (все поля с ролью и доступностью)
- **`rooms.csv`** (только для не-`warehouse`): `room_id` (`core`, `static_passport`), `branch_id` (`core`), `room_purpose` (`core`: `hall`/`office`/`utility`/`warehouse_room`/`vestibule_room`), `area_m2` (`core`, > 0), `height_m` (`core`, `[2.30, 8.50]`), `is_double_height` (`core`, `bool`), `heated_share` (`core`, `[0.00, 1.00]`), `emitter_type` (`secondary` в `rooms_raw`, маскируется), `emitter_count` (`secondary` в `rooms_raw`, маскируется), `is_synthetic` (`core`).
- **`boilers.csv`** (только при `boiler_count >= 1`): `boiler_id` (`core`, `static_passport`), `branch_id` (`core`), `boiler_type` (`secondary` в `boilers_raw`), `rated_power_kw` (`secondary` в `boilers_raw`, > 0 — единственный первичный источник мощности котлов в `raw_import` по R2!), `efficiency_pct` (`secondary` в `boilers_raw`, `[65.0, 98.0]`), `is_synthetic` (`core`).
- **`weather_daily.csv`:** `location_id` (`core`, Ключ), `date` (`core`, Ключ), `t_mean_c` (`core`, `post_period_only`, **Norm: `A`, `B-D`**), `hdd_18` (`core`, `post_period_only`, **Norm: `A`, `B-D`**), `t_min_c` (`core`, `post_period_only`, `<= t_mean_c`, **Norm: только `B-D`**), `t_max_c` (`core`, `post_period_only`, `>= t_mean_c`, **Norm: только `B-D`**), `heating_season_active` (`core`, `post_period_only`, **Norm: только `B-D`**), `season_id` (`core`, `post_period_only`, **Ключ/связь, `Norm: NO`** — запрещён как числовой/категориальный вход модели), `is_synthetic` (`core`, `Norm: NO`).
- **`heating_seasons.csv`:** `season_id` (`core`, **Ключ, `Norm: NO`**), `location_id` (`core`, Ключ), `season_start_date` (`core`, `period_start_known` после начала, **Norm: только `B-D`** через `season_elapsed_days`), `season_end_date` (`core`, `post_season_end`, **`Norm: NO`**), `season_duration_days` (`core`, `post_season_end` — **запрещено** до закрытия сезона, **`Norm: NO`**), `is_synthetic` (`core`, `Norm: NO`).
- **`meters.csv`:** `meter_id`, `branch_id`, `accounting_boundary`, `meter_scope`, `unit` (`Gcal`), `installed_before_2023`, `is_synthetic` (все `core`, `static_passport`, `Norm: Фильтр`).
- **`readings.csv`:** `reading_id`, `meter_id`, `reading_date` (`core`), `reading_gcal` (`target`, `""` при `reading_status="missing"`), `reading_status` (`core`), `is_synthetic`. (`Norm: только для end_date <= cutoff` при вычислении `past_intensity`).
- **`contracts.csv` и `tariffs.csv`:** без изменений относительно v1 (`contract_id`, `branch_id`, `payment_scheme`, `billing_unit`, `contract_start_date`, `contract_end_date`; `tariff_id`, `contract_id`, `valid_from`, `valid_to`, `fixed_part_rub_per_month`, `variable_tariff_rub_per_gcal`, `is_synthetic`).
- **`heat_intervals.csv`:** все 24 поля v1 (`interval_id`, `meter_id`, `branch_id`, `location_id`, `contract_id`, `start_date`, `end_date`, `duration_days`, `months_spanned`, `accounting_boundary`, `meter_scope`, `is_individual_comparable`, `heated_area_m2`, `avg_temp_c`, `hdd_18`, `start_reading_gcal`, `end_reading_gcal`, `consumption_gcal`, `branch_attributed_gcal`, `payment_scheme`, `cost_rub`, `cost_status`, `cost_uncertainty_note`, `is_synthetic`), где `start_reading_gcal`/`end_reading_gcal`/`consumption_gcal`/`branch_attributed_gcal` имеют роль **`target`** и строго запрещены в allowlist прогноза этого интервала!
- **`heat_operation_hours.csv`:** `branch_id` (`core`), `month` (`core`, `YYYY-MM`), `operating_hours` (`core`/`period_start_known` или `post_period_only`, `[0, 744]`), `door_open_minutes_per_day` (`secondary`, `post_period_only`, `[0, 1440 * doors]`, разрешено маскирование `5–15%`, в allowlist `B-D` только в базовом режиме закрытого периода), `is_synthetic` (`core`).
- **`heat_room_temperatures.csv`:** `temp_obs_id` (`core`), `branch_id` (`core`), `room_id` (`core`: FK -> `rooms.room_id` либо `"WAREHOUSE_MAIN"` для склада), `month` (`core`, `YYYY-MM`), `target_indoor_temp_c` (`core`, `static_passport`), `actual_work_temp_c` (`core`, `post_period_only`, **Norm = NO**), `actual_nonwork_temp_c` (`core`, `post_period_only`, **Norm = NO**), `measurement_kind` (`const = "air_temperature"`), `is_synthetic` (`core`).

---

## 7. Полная матрица покрытия 268 признаков исходного списка

Сопоставление выполнено по всем 268 пунктам исходного перечня (`outputs/feature-merge/ОПС_единый_список_признаков.txt` / `.work/merged.json`) без пропусков и повторов (1..268):

| № | Признак (из исходного списка) | Статус в `energy_v2` | Поле / таблица / формула или причина исключения |
|---|---|---|---|
| 1 | Адрес | Есть | `branches.csv: synthetic_address` (синтетические адреса) |
| 2 | Долгота | Есть | `locations.csv: longitude` (`city_centroid`) |
| 3 | Идентификатор отделения | Есть | `branches.csv: branch_id` |
| 4 | Населённый пункт | Есть | `locations.csv: settlement_name` |
| 5 | Регион | Есть | `locations.csv: region_code`, `region_name` |
| 6 | Тип населённого пункта | Есть | `locations.csv: settlement_type` |
| 7 | Тип объекта | Есть | `branches.csv: object_type` (расширен типом `warehouse`) |
| 8 | Широта | Есть | `locations.csv: latitude` (`city_centroid`) |
| 9 | Высота потолков | Есть | `branches.csv: avg_ceiling_height_m` (`core`, 100% заполненность) |
| 10 | Высота потолков каждой комнаты | Есть | `rooms.csv: height_m`, `is_double_height` (для `warehouse` — `branches.csv: avg_ceiling_height_m`) |
| 11 | Герметичность дверей | Есть | `branches.csv: door_airtightness` |
| 12 | Герметичность окон | Есть | `branches.csv: window_airtightness` (`not_applicable` при `facade_glazing_ratio == 0`) |
| 13 | Герметичность строительных конструкций | Частично | Через `door_airtightness`, `window_airtightness`, `thermal_bridges_level`, `insulation_level` |
| 14 | Год последнего капитального ремонта | Есть | `branches.csv: last_overhaul_year` (`<= 2022` при `has_major_overhaul=true`, иначе `not_applicable`) |
| 15 | Год постройки / возраст здания | Есть | `branches.csv: build_year` (возраст = `report_year - build_year`) |
| 16 | Доля остекления фасада | Есть | `branches.csv: facade_glazing_ratio` (доля от `facade_area_m2`) |
| 17 | Интенсивность / кратность инфильтрации наружного воздуха | Частично | Физический расчёт инфильтрации внутри симулятора `physics.py`; входы в `branches.csv` и `heat_operation_hours.csv` |
| 18 | Исправность доводчиков | Вне скоупа | Эффект учтён через `door_airtightness` и `door_open_minutes_per_day` |
| 19 | Исправность тепловой завесы | Есть | `branches.csv: curtain_operational` (`not_applicable` при `has_heat_curtain=false`) |
| 20 | Количество окон | Вне скоупа | Заменено агрегатом `facade_glazing_ratio` и `window_type` |
| 21 | Коэффициент теплопередачи крыши | Вне скоупа | Внутри `physics.py` из `roof_in_thermal_envelope`, `roof_material`, `roof_insulated` |
| 22 | Коэффициент теплопередачи окон | Вне скоупа | Внутри `physics.py` из `window_type` и `window_airtightness` |
| 23 | Коэффициент теплопередачи пола | Вне скоупа | Внутри `physics.py` из `floor_material` и `floor_insulated` |
| 24 | Материал наружных стен | Есть | `branches.csv: wall_material` |
| 25 | Материал теплоизоляции | Есть | `branches.csv: insulation_material` |
| 26 | Модульное или капитальное здание | Частично | `branches.csv: building_archetype` (в т.ч. `detached_modular_modern`) |
| 27 | Мощность тепловой завесы | Есть | `branches.csv: curtain_installed_power_kw` (`0.00` при `has_heat_curtain=false`) |
| 28 | Назначение помещения / категория комнаты | Есть | `rooms.csv: room_purpose` (вкл. `warehouse_room`); для складов `object_type=warehouse` |
| 29 | Наличие автоматического управления тепловой завесой | Вне скоупа | Учитывается через `curtain_operational` и `curtain_installed_power_kw` |
| 30 | Наличие входного тамбура | Есть | `branches.csv: has_vestibule`, `vestibule_state` (`no_tambour` при `has_vestibule=false`) |
| 31 | Наличие жалюзи | Вне скоупа | Вне теплового контура `energy_v2` |
| 32 | Наличие загрузочных ворот | Есть | `branches.csv: gate_count` (`0` = ворот нет) |
| 33 | Наличие мостиков холода | Есть | `branches.csv: thermal_bridges_level` |
| 34 | Наличие отапливаемых соседних помещений | Есть | `branches.csv: adjacent_heated_spaces` (`not_applicable` для `detached`) |
| 35 | Наличие отопления в тамбуре | Есть | `branches.csv: vestibule_heated` (`not_applicable` при `has_vestibule=false`) |
| 36 | Наличие солнцезащитной плёнки | Вне скоупа | Вне теплового контура `energy_v2` |
| 37 | Наличие утепления | Есть | `branches.csv: insulation_level`, `roof_insulated`, `floor_insulated`, `insulation_material` |
| 38 | Наличие утепления крыши | Есть | `branches.csv: roof_insulated` (`not_applicable` при `roof_in_thermal_envelope=false`) |
| 39 | Наличие утепления пола | Есть | `branches.csv: floor_insulated` |
| 40 | Общая площадь помещения | Есть | `branches.csv: total_area_m2` (для не-складов = `sum(rooms.area_m2)`) |
| 41 | Общий объём помещений | Есть | `branches.csv: total_volume_m3` (`sum(rooms.area_m2 * rooms.height_m)` или `total_area_m2 * avg_ceiling_height_m` для склада) |
| 42 | Ориентация окон по сторонам света | Вне скоупа | Ориентация окон не моделируется в `energy_v2` |
| 43 | Отапливаемая площадь | Есть | `branches.csv: heated_area_m2` (для не-складов = `sum(rooms.area_m2 * rooms.heated_share)`) |
| 44 | Отапливаемый или холодный подвал | Вне скоупа | Граничные потери пола заданы через `floor_material` и `floor_insulated` |
| 45 | Отапливаемый или холодный чердак | Вне скоупа | Граничные потери кровли заданы через `roof_in_thermal_envelope` и `roof_insulated` |
| 46 | Отапливаемый объём | Есть | `branches.csv: heated_volume_m3` (`core`, с учётом `is_double_height`) |
| 47 | Отдельно стоящее или встроенное здание | Есть | `branches.csv: placement_type` |
| 48 | Охлаждаемая площадь | Есть | `branches.csv: cooled_area_m2` (`<= total_area_m2`) |
| 49 | План и перечень помещений с привязкой к ОПС | Частично | `rooms.csv` задаёт табличный перечень комнат по `branch_id` для не-складов; графических планов БТИ нет |
| 50 | Площадь загрузочных ворот | Есть | `branches.csv: gate_total_area_m2` (`0.00` при `gate_count == 0`) |
| 51 | Площадь каждой комнаты | Есть | `rooms.csv: area_m2` (для `warehouse` — агрегат `branches.csv: total_area_m2`) |
| 52 | Площадь кровли | Вне скоупа | Задаётся через `roof_in_thermal_envelope`, `roof_material`, `roof_insulated` |
| 53 | Площадь наружных дверей | Есть | `branches.csv: exterior_door_total_area_m2` |
| 54 | Площадь наружных стен | Есть | `branches.csv: facade_area_m2` (площадь наружного фасада с проёмами) |
| 55 | Площадь наружных стен без окон | Расчётный | `facade_area_m2 * (1 - facade_glazing_ratio)` |
| 56 | Площадь пола над холодным пространством | Вне скоупа | Задаётся через `floor_material` и `floor_insulated` |
| 57 | Площадь склада | Есть | `branches.csv: total_area_m2` для `warehouse`; сумма `rooms.area_m2` при `room_purpose=warehouse_room` для обычных ОПС |
| 58 | Продолжительность работы тепловой завесы | Вне скоупа | Определяется `curtain_operational` и графиком/часами работы ОПС |
| 59 | Размеры отдельных окон | Вне скоупа | Размеры отдельных окон не детализируются |
| 60 | Состояние окон и дверей | Частично | `door_airtightness`, `window_airtightness`, `window_type` |
| 61 | Состояние теплоизоляции | Есть | `branches.csv: insulation_level` |
| 62 | Состояние утепления кровли | Есть | `branches.csv: roof_insulated` (`not_applicable` при `no_roof`) |
| 63 | Средняя продолжительность проветривания | Вне скоупа | Воздухообмен задан через герметичность и `door_open_minutes_per_day` |
| 64 | Суммарная площадь окон | Расчётный | `facade_area_m2 * facade_glazing_ratio` |
| 65 | Суммарное время открытия дверей за сутки | Есть | `heat_operation_hours.csv: door_open_minutes_per_day` (с правилом `gates_included_in_door_minutes`) |
| 66 | Теплопередача наружных стен (U / сопротивление R) | Вне скоупа | Эффективное `U` вычисляется внутри симулятора `physics.py`, не дублируется в `public/` |
| 67 | Теплопроводность утеплителя | Вне скоупа | Задаётся внутри симулятора по `insulation_material` |
| 68 | Тип окон и остекления | Есть | `branches.csv: window_type` |
| 69 | Тип тепловой завесы | Вне скоупа | Задаётся через `curtain_installed_power_kw` и `curtain_operational` |
| 70 | Толщина наружных стен | Вне скоупа | Скрытая конструктивная деталь внутри `wall_material` |
| 71 | Толщина утеплителя | Вне скоупа | Скрытая деталь внутри `insulation_level` и `insulation_material` |
| 72 | Этаж расположения отделения | Частично | `branches.csv: branch_on_top_floor` (`true`/`false`/`not_applicable`) фиксирует верхний этаж для применимости крыши без точного номера этажа |
| 73 | Этажность | Есть | `branches.csv: building_floors` |
| 74 | Градусо-сутки отопления (HDD) | Есть | `weather_daily.csv` и `heat_intervals.csv`: `hdd_18` |
| 75 | Градусо-сутки охлаждения (CDD) | Расчётный | Рассчитывается по `weather_daily.csv: t_mean_c` (при `cooled_area_m2 > 0`) |
| 76 | Климатическая зона | Есть | `locations.csv: climate_profile` |
| 77 | Количество морозных дней за месяц | Расчётный | Дни с `t_min_c < 0` и/или `t_mean_c < 0` по `weather_daily.csv` |
| 78 | Максимальная скорость ветра | Вне скоупа | Ветер, облачность, осадки, влажность и солнечная радиация не моделируются в `energy_v2` |
| 79 | Максимальная температура воздуха | Есть | `weather_daily.csv: t_max_c` |
| 80 | Минимальная температура воздуха | Есть | `weather_daily.csv: t_min_c` |
| 81 | Облачность | Вне скоупа | Ветер, облачность, осадки, влажность и солнечная радиация не моделируются в `energy_v2` |
| 82 | Осадки | Вне скоупа | Ветер, облачность, осадки, влажность и солнечная радиация не моделируются в `energy_v2` |
| 83 | Относительная влажность воздуха | Вне скоупа | Ветер, облачность, осадки, влажность и солнечная радиация не моделируются в `energy_v2` |
| 84 | Отопительный сезон | Есть | `weather_daily.csv: heating_season_active`, `season_id`; `heating_seasons.csv` |
| 85 | Продолжительность отопительного сезона | Есть | `heating_seasons.csv: season_duration_days` (доступна только после `season_end_date`) |
| 86 | Продолжительность светового дня | Вне скоупа | Ветер, облачность, осадки, влажность и солнечная радиация не моделируются в `energy_v2` |
| 87 | Продолжительность тёмного времени суток | Вне скоупа | Ветер, облачность, осадки, влажность и солнечная радиация не моделируются в `energy_v2` |
| 88 | Солнечная радиация / интенсивность излучения | Вне скоупа | Ветер, облачность, осадки, влажность и солнечная радиация не моделируются в `energy_v2` |
| 89 | Средняя наружная температура за период | Есть | `weather_daily.csv: t_mean_c`; `heat_intervals.csv: avg_temp_c` |
| 90 | Средняя скорость ветра | Вне скоупа | Ветер, облачность, осадки, влажность и солнечная радиация не моделируются в `energy_v2` |
| 91 | Суточный перепад температуры | Расчётный | `weather_daily.csv: t_max_c - t_min_c` |
| 92 | Вид топлива | Частично | `branches.csv: fuel_type` для `own_boiler_*`; `not_applicable` для `central_water` и `electric_only` |
| 93 | Возможность зонального регулирования отопления | Есть | `branches.csv: zonal_control_capable` |
| 94 | Количество обогревателей | Есть | `branches.csv: heater_units_count` (согласовано с `sum(rooms.emitter_count)`) |
| 95 | КПД котлов | Частично | `boilers.csv: efficiency_pct` для `own_boiler_*`; `not_applicable` для `central_water`/`electric_only` |
| 96 | Мощность котлов | Есть | `boilers.csv: rated_power_kw` и агрегат `boiler_total_power_kw` (`0.00` при `boiler_count == 0`) |
| 97 | Мощность циркуляционных насосов | Вне скоупа | Детализация насосов/ИТП/клапанов/аварий не выделена в `v2` (эффекты ограничений и перетопа отражены через `boiler_total_power_kw`, `zonal_control_capable` и `heat_room_temperatures.csv`) |
| 98 | Наличие балансировки системы отопления | Есть | `branches.csv: hydraulic_balancing_present` (`not_applicable` при `electric_only`) |
| 99 | Наличие индивидуального теплового пункта | Вне скоупа | Детализация насосов/ИТП/клапанов/аварий не выделена в `v2` (эффекты ограничений и перетопа отражены через `boiler_total_power_kw`, `zonal_control_capable` и `heat_room_temperatures.csv`) |
| 100 | Наличие комнатных термостатов | Вне скоупа | Детализация насосов/ИТП/клапанов/аварий не выделена в `v2` (эффекты ограничений и перетопа отражены через `boiler_total_power_kw`, `zonal_control_capable` и `heat_room_temperatures.csv`) |
| 101 | Наличие отопления в каждой комнате | Есть | `rooms.csv: heated_share > 0` (для `warehouse` — `branches.csv: heated_area_m2 > 0`) |
| 102 | Наличие погодозависимого регулирования | Есть | `branches.csv: weather_automation` (`not_applicable` при `electric_only`) |
| 103 | Наличие теплового насоса | Вне скоупа | Детализация насосов/ИТП/клапанов/аварий не выделена в `v2` (эффекты ограничений и перетопа отражены через `boiler_total_power_kw`, `zonal_control_capable` и `heat_room_temperatures.csv`) |
| 104 | Наличие тепловой завесы | Есть | `branches.csv: has_heat_curtain` |
| 105 | Наличие термостатических клапанов | Вне скоупа | Детализация насосов/ИТП/клапанов/аварий не выделена в `v2` (эффекты ограничений и перетопа отражены через `boiler_total_power_kw`, `zonal_control_capable` и `heat_room_temperatures.csv`) |
| 106 | Наличие утечек теплоносителя | Вне скоупа | Детализация насосов/ИТП/клапанов/аварий не выделена в `v2` (эффекты ограничений и перетопа отражены через `boiler_total_power_kw`, `zonal_control_capable` и `heat_room_temperatures.csv`) |
| 107 | Наличие частотного регулирования насосов | Вне скоупа | Детализация насосов/ИТП/клапанов/аварий не выделена в `v2` (эффекты ограничений и перетопа отражены через `boiler_total_power_kw`, `zonal_control_capable` и `heat_room_temperatures.csv`) |
| 108 | Основной источник тепловой энергии | Есть | `branches.csv: heating_type` |
| 109 | Продолжительность аварийных отключений | Вне скоупа | Детализация насосов/ИТП/клапанов/аварий не выделена в `v2` (эффекты ограничений и перетопа отражены через `boiler_total_power_kw`, `zonal_control_capable` и `heat_room_temperatures.csv`) |
| 110 | Продолжительность работы отопления | Вне скоупа | Детализация насосов/ИТП/клапанов/аварий не выделена в `v2` (эффекты ограничений и перетопа отражены через `boiler_total_power_kw`, `zonal_control_capable` и `heat_room_temperatures.csv`) |
| 111 | Продолжительность работы электрообогревателей | Вне скоупа | Детализация насосов/ИТП/клапанов/аварий не выделена в `v2` (эффекты ограничений и перетопа отражены через `boiler_total_power_kw`, `zonal_control_capable` и `heat_room_temperatures.csv`) |
| 112 | Проектная тепловая нагрузка / расчётная мощность отопления | Вне скоупа | Детализация насосов/ИТП/клапанов/аварий не выделена в `v2` (эффекты ограничений и перетопа отражены через `boiler_total_power_kw`, `zonal_control_capable` и `heat_room_temperatures.csv`) |
| 113 | Состояние системы отопления | Вне скоупа | Детализация насосов/ИТП/клапанов/аварий не выделена в `v2` (эффекты ограничений и перетопа отражены через `boiler_total_power_kw`, `zonal_control_capable` и `heat_room_temperatures.csv`) |
| 114 | Состояние теплоизоляции труб отопления (включая отсутствие) | Есть | `branches.csv: pipe_insulation_state` (`none` для голых труб, `not_applicable` без труб) |
| 115 | Суммарная мощность электрообогревателей | Вне скоупа | Детализация насосов/ИТП/клапанов/аварий не выделена в `v2` (эффекты ограничений и перетопа отражены через `boiler_total_power_kw`, `zonal_control_capable` и `heat_room_temperatures.csv`) |
| 116 | Температура в нерабочее время | Только комфорт | `heat_room_temperatures.csv: actual_nonwork_temp_c` (используется в проверке недотопа/комфорта; запрещена в allowlist нормативного прогноза) |
| 117 | Температура в рабочее время | Только комфорт | `heat_room_temperatures.csv: actual_work_temp_c` (используется в проверке недотопа/комфорта; запрещена в allowlist нормативного прогноза) |
| 118 | Температура внутри помещения (измеренная) | Только комфорт | `heat_room_temperatures.csv: actual_work_temp_c`, `actual_nonwork_temp_c` (`measurement_kind=air_temperature`, отдельно от `supply_temperature`) |
| 119 | Температурное расписание по комнатам и времени суток | Частично | `target_indoor_temp_c` + режимы `working_hours`/`non_working_hours` по `weekly_schedule` |
| 120 | Тип отопительного котла | Есть | `boilers.csv: boiler_type` для `own_boiler_*` (`not_applicable` для ЦО/электро) |
| 121 | Тип отопительных приборов по комнатам | Есть | `rooms.csv: emitter_type`; для склада — `branches.csv: dominant_emitter_type` |
| 122 | Тип отопления | Есть | `branches.csv: heating_type` |
| 123 | Целевая температура отопления / уставка | Есть | `branches.csv` и `heat_room_temperatures.csv`: `target_indoor_temp_c` (уставка, не снижаемая недотопом) |
| 124 | Мощность вентиляторов | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 125 | Мощность подогрева приточного воздуха | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 126 | Наличие автоматического управления вентиляцией | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 127 | Наличие подогрева приточного воздуха | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 128 | Наличие рекуператора | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 129 | Продолжительность работы вентиляции | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 130 | Производительность вытяжной вентиляции | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 131 | Работа вентиляции в нерабочее время | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 132 | Расход / производительность приточной вентиляции | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 133 | Состояние вентиляции | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 134 | Состояние вентиляционных фильтров | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 135 | Температура приточного воздуха | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 136 | Тип вентиляции | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 137 | Эффективность / КПД рекуперации | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 138 | Использование кондиционеров для отопления | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 139 | Количество кондиционеров | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 140 | Коэффициент эффективности теплового насоса (COP) | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 141 | Наличие автоматического отключения кондиционеров | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 142 | Наличие открытых окон при работающих кондиционерах | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 143 | Одновременная работа отопления и кондиционеров | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 144 | Продолжительность работы кондиционеров | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 145 | Суммарная электрическая мощность кондиционеров | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 146 | Холодопроизводительность кондиционеров | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 147 | Целевая температура кондиционирования | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 148 | Эффективность охлаждения EER | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 149 | Возраст оборудования | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 150 | Доля оборудования, работающего ночью | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 151 | Доля светодиодного освещения | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 152 | Количество компьютеров | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 153 | Количество принтеров | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 154 | Количество светильников по типам | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 155 | Коэффициент загрузки оборудования | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 156 | Модель, тип и количество оборудования по комнатам | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 157 | Мощность наружной вывески | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 158 | Мощность оборудования в режиме ожидания | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 159 | Наличие автоматического отключения оборудования | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 160 | Наличие датчиков движения | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 161 | Наличие датчиков освещённости | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 162 | Наличие зонального управления освещением | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 163 | Продолжительность работы вывески | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 164 | Продолжительность работы наружного освещения | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 165 | Продолжительность работы оборудования | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 166 | Продолжительность работы освещения | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 167 | Светильники и оборудование: привязка к комнате | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 168 | Состояние электропроводки | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 169 | Суммарная мощность освещения | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 170 | Суммарная установленная мощность оборудования | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 171 | Тип освещения | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 172 | Удельная мощность освещения | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 173 | Уровень естественной освещённости | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 174 | Измеренный расход воды ночью | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 175 | Использование горячей воды при уборке | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 176 | Количество санузлов | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 177 | Количество точек водоразбора | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 178 | Мощность бойлера | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 179 | Наличие автоматической защиты от протечек | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 180 | Наличие водосберегающей сантехники | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 181 | Наличие протечек воды | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 182 | Наличие центрального водоснабжения | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 183 | Наличие циркуляции горячей воды | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 184 | Объём сливного бачка | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 185 | Площадь ежедневно убираемых помещений | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 186 | Расход воды через смеситель | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 187 | Состояние теплоизоляции труб горячего водоснабжения | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 188 | Температура горячей воды | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 189 | Температура холодной воды | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 190 | Тип / источник горячего водоснабжения | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 191 | Частота уборки помещений | Вне скоупа | Вентиляция, кондиционирование, освещение, ИТ и водоснабжение вынесены за рамки теплового датасета `energy_v2` (связаны только `cooled_area_m2` п.48 и `heating_and_dhw` в `meters.csv`) |
| 192 | Количество операций | Вне скоупа | Детальный трафик посетителей/персонала не моделируется; режим задан через `weekly_schedule` и `operating_hours` |
| 193 | Количество открываний входной двери | Вне скоупа | Отдельный счётчик циклов открывания не задаётся; моделируются только суммарные минуты `door_open_minutes_per_day` (п.65) |
| 194 | Количество посетителей в месяц | Вне скоупа | Детальный трафик посетителей/персонала не моделируется; режим задан через `weekly_schedule` и `operating_hours` |
| 195 | Наличие круглосуточного доступа в отдельные зоны | Вне скоупа | Детальный трафик посетителей/персонала не моделируется; режим задан через `weekly_schedule` и `operating_hours` |
| 196 | Плановые часы работы отделения | Есть | `branches.csv: weekly_schedule` -> плановые часы по `SCHEDULES` |
| 197 | Работа вне графика | Вне скоупа | Детальный трафик посетителей/персонала не моделируется; режим задан через `weekly_schedule` и `operating_hours` |
| 198 | Среднее количество одновременно находящихся людей | Вне скоупа | Детальный трафик посетителей/персонала не моделируется; режим задан через `weekly_schedule` и `operating_hours` |
| 199 | Среднее количество сотрудников в смену | Вне скоупа | Детальный трафик посетителей/персонала не моделируется; режим задан через `weekly_schedule` и `operating_hours` |
| 200 | Фактические часы работы отделения за период | Есть | `heat_operation_hours.csv: operating_hours` |
| 201 | Человеко-часы присутствия за период | Вне скоупа | Детальный трафик посетителей/персонала не моделируется; режим задан через `weekly_schedule` и `operating_hours` |
| 202 | Влажность внутри помещения | Вне скоупа | Влажность, журналы ТО/поверок и праздничный календарь отсутствуют в исходных таблицах `energy_v2` (капремонт учтён в `last_overhaul_year` п.14) |
| 203 | Возраст счётчика | Частично | `meters.csv: installed_before_2023` (бинарный флаг); точная дата ввода есть только через `branches.csv: active_from` для новых ОПС `>= 2024-01-01` |
| 204 | Дата измерения | Есть | `readings.csv: reading_date`, `weather_daily.csv: date`, `heat_operation_hours.csv` и `heat_room_temperatures.csv`: `month` |
| 205 | Дата последнего ремонта | Вне скоупа | Влажность, журналы ТО/поверок и праздничный календарь отсутствуют в исходных таблицах `energy_v2` (капремонт учтён в `last_overhaul_year` п.14) |
| 206 | Даты утепления, замены окон и настройки отопления | Вне скоупа | Влажность, журналы ТО/поверок и праздничный календарь отсутствуют в исходных таблицах `energy_v2` (капремонт учтён в `last_overhaul_year` п.14) |
| 207 | Дней до поверки счётчика | Вне скоупа | Влажность, журналы ТО/поверок и праздничный календарь отсутствуют в исходных таблицах `energy_v2` (капремонт учтён в `last_overhaul_year` п.14) |
| 208 | Дней после последнего ТО конкретной системы | Вне скоупа | Влажность, журналы ТО/поверок и праздничный календарь отсутствуют в исходных таблицах `energy_v2` (капремонт учтён в `last_overhaul_year` п.14) |
| 209 | Количество просроченных работ | Вне скоупа | Влажность, журналы ТО/поверок и праздничный календарь отсутствуют в исходных таблицах `energy_v2` (капремонт учтён в `last_overhaul_year` п.14) |
| 210 | Час измерения (для почасовых данных) | Частично | `heat_quality_observations.csv: start`, `end` для замеров теплоносителя; почасового учёта тепла нет |
| 211 | Выходной день | Расчётный | По `branches.csv: weekly_schedule` и календарной дате (без учёта праздников) |
| 212 | День недели | Расчётный | Из календарной даты (`start_date` / `date`) |
| 213 | Историческое потребление за доступные интервалы | Есть | `readings.csv` и `heat_intervals.csv` за `[2023-01-01, 2026-01-01)` |
| 214 | Количество рабочих дней месяца | Расчётный | По `weekly_schedule` и календарю месяца |
| 215 | Месяц года / сезонность (синус и косинус) | Расчётный | `month_sin`, `month_cos` из даты |
| 216 | Потребление ресурса за предыдущий день | Вне скоупа | Показания тепла интервальные/месячные; произвольное деление до суток запрещено (R2) |
| 217 | Потребление ресурса неделю назад | Вне скоупа | Показания тепла интервальные/месячные; произвольное деление до суток запрещено (R2) |
| 218 | Праздничный день | Вне скоупа | Влажность, журналы ТО/поверок и праздничный календарь отсутствуют в исходных таблицах `energy_v2` (капремонт учтён в `last_overhaul_year` п.14) |
| 219 | Среднее потребление за предыдущие доступные интервалы | Расчётный | Из прошлых `heat_intervals.csv` строго с `end_date <= cutoff` |
| 220 | Среднее потребление ресурса за предыдущие 30 суток | Вне скоупа | Показания тепла интервальные/месячные; 30-суточные скользящие агрегаты не восстанавливаются |
| 221 | Среднее потребление ресурса за предыдущие 7 суток | Вне скоупа | Показания тепла интервальные/месячные; 7-суточные скользящие агрегаты не восстанавливаются |
| 222 | HDD за дни с температурой не выше +8 °C | Расчётный | `cold_hdd` (и с учётом `heating_season_active`) по `weather_daily.csv` |
| 223 | HDD с условием по температуре, сглаженной за 5 дней | Расчётный | `smooth_cold_hdd` по скользящему среднему `t_mean_c` за 5 дней |
| 224 | Базовый погодный прогноз расхода тепла | Расчётный | `weather_reference_gcal` (`past_intensity` или `group_reference` * `heated_area_m2` * `cold_hdd`) |
| 225 | Градусо-сутки относительно +12 °C | Расчётный | `degree_days_12` по `weather_daily.csv: t_mean_c` |
| 226 | Градусо-сутки относительно +15 °C | Расчётный | `degree_days_15` по `weather_daily.csv: t_mean_c` |
| 227 | Длительность периода учёта в днях | Есть | `heat_intervals.csv: duration_days` |
| 228 | Доля холодных дней за интервал | Расчётный | `cold_share` по `weather_daily.csv` |
| 229 | Исторический удельный расход тепла | Расчётный | `past_intensity` строго по интервалам `end_date <= cutoff` |
| 230 | Оценка расхода по исторической интенсивности | Расчётный | `past_heat_estimate = past_intensity * area_hdd` |
| 231 | Произведение отапливаемой площади на HDD | Расчётный | `area_hdd = heated_area_m2 * hdd_18` |
| 232 | Средние градусо-сутки за день | Расчётный | `hdd_per_day = hdd_18 / duration_days` |
| 233 | Дата начала действия тарифа | Есть | `tariffs.csv: valid_from`, `valid_to` (тепло) |
| 234 | Дневной тариф на электроэнергию | Вне скоупа | Прочие энергоресурсы (электричество, газ, вода) и суточные показания тепла вне скоупа `energy_v2` |
| 235 | Ночной тариф на электроэнергию | Вне скоупа | Прочие энергоресурсы (электричество, газ, вода) и суточные показания тепла вне скоупа `energy_v2` |
| 236 | Схема оплаты отопления | Есть | `contracts.csv` и `heat_intervals.csv`: `payment_scheme` |
| 237 | Тариф на водоотведение | Вне скоупа | Прочие энергоресурсы (электричество, газ, вода) и суточные показания тепла вне скоупа `energy_v2` |
| 238 | Тариф на газ | Вне скоупа | Прочие энергоресурсы (электричество, газ, вода) и суточные показания тепла вне скоупа `energy_v2` |
| 239 | Тариф на горячую воду | Вне скоупа | Прочие энергоресурсы (электричество, газ, вода) и суточные показания тепла вне скоупа `energy_v2` |
| 240 | Тариф на тепло | Есть | `tariffs.csv: variable_tariff_rub_per_gcal` (тепло) |
| 241 | Тариф на холодную воду | Вне скоупа | Прочие энергоресурсы (электричество, газ, вода) и суточные показания тепла вне скоупа `energy_v2` |
| 242 | Тариф на электроэнергию | Вне скоупа | Прочие энергоресурсы (электричество, газ, вода) и суточные показания тепла вне скоупа `energy_v2` |
| 243 | Фиксированная часть коммунального платежа | Есть | `tariffs.csv: fixed_part_rub_per_month` (тепло) |
| 244 | Наличие аномалии | Результат модели | Сигнал тревоги модели/приложения и разметка `evaluation/` (не вход прогноза) |
| 245 | Начало аномалии | Только разметка | `evaluation/heat_operations_truth.json`, `scenarios_truth.json`, `heat_quality_*` (не вход прогноза) |
| 246 | Нормальное потребление ресурса (эталон симулятора) | Только разметка | `evaluation/*: baseline_gcal` / `counterfactual_gcal` (не вход прогноза) |
| 247 | Окончание аномалии | Только разметка | `evaluation/*` и периоды эпизодов (не вход прогноза) |
| 248 | Оптимальное достижимое потребление (сценарий) | Вне скоупа | Отдельная переменная оптимального потребления не задана |
| 249 | Перерасход ресурса | Результат модели | `max(actual - expected, 0)` (выход модели, не вход) |
| 250 | Показание газового счётчика (накопительное) | Вне скоупа | Прочие энергоресурсы (электричество, газ, вода) и суточные показания тепла вне скоупа `energy_v2` |
| 251 | Показание счётчика горячей воды (накопительное) | Вне скоупа | Прочие энергоресурсы (электричество, газ, вода) и суточные показания тепла вне скоупа `energy_v2` |
| 252 | Показание счётчика холодной воды (накопительное) | Вне скоупа | Прочие энергоресурсы (электричество, газ, вода) и суточные показания тепла вне скоупа `energy_v2` |
| 253 | Показание теплосчётчика (накопительное) | Есть | `readings.csv: reading_gcal`, `reading_date` (цель через разность интервала) |
| 254 | Показание электросчётчика (накопительное) | Вне скоупа | Прочие энергоресурсы (электричество, газ, вода) и суточные показания тепла вне скоупа `energy_v2` |
| 255 | Потенциальная экономия | Результат модели | Денежный эффект перерасхода/регулировки (выход модели) |
| 256 | Скрытая интенсивность утечки (разметка) | Вне скоупа | Прочие энергоресурсы (электричество, газ, вода) и суточные показания тепла вне скоупа `energy_v2` |
| 257 | Степень серьёзности аномалии | Вне скоупа | Индекс тяжести `[0, 1]` не задаётся |
| 258 | Тип аномалии | Только разметка | `evaluation/heat_operations_truth.json` (`chronic`, `low_heat_delivery`, `cold_snap`, `shared_heat_regime`) |
| 259 | Удельное потребление на площадь | Расчётный | `branch_attributed_gcal / heated_area_m2` (связано с целью, не вход) |
| 260 | Фактические расходы на ресурсы | Частично | `heat_intervals.csv: cost_rub`, `cost_status` (только отопление) |
| 261 | Фактическое потребление газа за сутки | Вне скоупа | Прочие энергоресурсы (электричество, газ, вода) и суточные показания тепла вне скоупа `energy_v2` |
| 262 | Фактическое потребление горячей воды за сутки | Вне скоупа | Прочие энергоресурсы (электричество, газ, вода) и суточные показания тепла вне скоупа `energy_v2` |
| 263 | Фактическое потребление тепла за сутки | Вне скоупа | Прочие энергоресурсы (электричество, газ, вода) и суточные показания тепла вне скоупа `energy_v2` |
| 264 | Фактическое потребление холодной воды за сутки | Вне скоупа | Прочие энергоресурсы (электричество, газ, вода) и суточные показания тепла вне скоупа `energy_v2` |
| 265 | Фактическое потребление электроэнергии за сутки | Вне скоупа | Прочие энергоресурсы (электричество, газ, вода) и суточные показания тепла вне скоупа `energy_v2` |
| 266 | Договорный температурный график подачи тепла | Есть | `heat_quality_terms.json` (`curve`, `tolerance_c`, `minimum_hours`) |
| 267 | Жалобы на отопление с датой | Есть | `heat_quality_complaints.csv` (`observed_at`, `issue`) |
| 268 | Измеренная температура в договорной точке теплоснабжения | Есть | `heat_quality_observations.csv` (`supply_temperature`, отдельно от `air_temperature`) |

---

## 8. Генерация эталона (`DS-02`), сырого ввода (`DS-03`) и очистка (`DS-04`)

### 8.1. Генератор чистого эталона (`DS-02`)
1. Порядок генерации: 100 локаций -> 2 000 ОПС (`active_from`, включая `~150` `warehouse` и `~100` новых ОПС с `active_from >= 2024-01-01`) -> `rooms.csv` (не-склады, вкл. двойной свет) + агрегация в `branches.csv` -> ограждения, входы/ворота, завеса, котлы `boilers.csv` (часть с дефицитом мощности ~5%) и уставка `target_indoor_temp_c` -> погода `weather_daily.csv` и `heating_seasons.csv` (порог `8.5 °C`, 5-дневное скользящее среднее) -> физический расчёт `Q_demand(t)`, `Q_delivered(t) = min(Q_demand(t), Q_max)`, `actual_work_temp_c` / `actual_nonwork_temp_c` в `heat_room_temperatures.csv` (снижаются при дефиците тепла, не меняя `target_indoor_temp_c`) -> `readings.csv`, `heat_intervals.csv`, `tariffs.csv`.
2. **4 парных физических теста (`DS-02`):** холод без неисправности (`cold_snap`), увеличение `door_open_minutes_per_day` зимой (рост расхода; при дефиците мощности — падение `actual_work_temp_c`), включение/поломка завесы (исправная снижает потери, сломанная сохраняет `curtain_installed_power_kw > 0`), перерасход и недотоп.

### 8.2. Сырой ввод, искажения, очистка и изоляция утечек (`DS-03`, `DS-04`)
1. **Обратимые искажения (`DS-03` -> опыт `C`):** пробелы разрядов, десятичная запятая, `Вт`/`W` vs `кВт`/`kW` (`"1 250,5 Вт"` -> `1.2505` кВт), синонимы категорий и меток неприменимости (`"no roof"` -> `"no_roof"`, `"no tambuor"`/`"no tambour"` -> `"no_tambour"`), разные форматы дат, точные дубли и конфликты ключей. Все неизвестные несловарные категории идут в `parse_errors.json` и `""`.
2. **Маскирование пропусков (`DS-03` -> опыт `D`):** маскируются **5–15% применимых ячеек** исключительно среди `secondary`-полей (смесь MCAR и MAR). Запрещено маскировать: все `core`, `core_flag`, ключи, показания, статусы `not_applicable` / `no_roof` / `no_tambour` и первичные копии при наличии дублей (`boilers_raw.rated_power_kw` маскируется при отсутствии агрегата `boiler_total_power_kw` в `branches_raw.csv`).
3. **Строгий 5-шаговый порядок конвейера `DS-04` и изоляция утечек (R2, R7):**
   - **Шаг 1 (Детерминированный разбор и ключи — строго на `raw_import/`):** парсинг чисел, единиц (`Вт`/`кВт` -> кВт), синонимов категорий (`no roof` -> `no_roof`, `no tambuor` -> `no_tambour`), дат, удаление точных дублей и проверка ключей `branch_id`, `boiler_id`, `room_id`. На этом шаге выполняется только проверка `core`-геометрии и **не** выполняется агрегация маскируемых дочерних `secondary`-полей. Доступ к `public/` и `evaluation/` запрещён тестом.
   - **Шаг 2 (Разделение выборок):** разделение на `train (2023)` (без `unseen_branches`), `validation (2024)` и `test (2025)` + `unseen_branches` строго по `branch_id` и границам интервалов.
   - **Шаг 3 (Обучение и применение импутера строго к первичным полям):** `KNN` (`StandardScaler`/`RobustScaler`/`log1p`) и `group_median_mode` обучаются **строго на `train`-строках** первичных таблиц (`boilers_raw`, `rooms_raw`, `branches_raw`, `heat_operation_hours_raw`) только по совместимым объектам (с тем же `core_flag`) и признакам `static_passport`/`period_start_known` без `target`, `past_intensity` и `post_period_only`. Импутер заполняет пропуски **в первичных полях** (`boilers_raw.rated_power_kw`, `boilers_raw.efficiency_pct`, `rooms_raw.emitter_count`, `rooms_raw.emitter_type`, `branches_raw.*`, `heat_operation_hours_raw.door_open_minutes_per_day`) до агрегации. Для стратегии `lgb_native_nan` импутация не применяется — первичные пропуски `NaN` сохраняются.
   - **Шаг 4 (Агрегация первичных таблиц -> уровень ОПС / интервала со строгим `NaN`-распространением):** выполняется агрегация по формулам раздела 5.2.3. Если хотя бы одна применимая составляющая осталась `NaN` (в `lgb_native_nan` или при неуспешной импутации), весь агрегат (`boiler_total_power_kw`, `boiler_weighted_efficiency`, `heater_units_count`, `dominant_emitter_type`, `door_open_minutes_per_day_interval`) обязан оставаться `NaN`, а не заниженной суммой известных частей. Обязательный тест `DS-04`: ОПС с `boiler_count = 2`, где у 1-го котла мощность `100.0` кВт, а у 2-го скрыта (`""`) — в `D_knn` и `D_group` сначала заполняется 2-й котёл, затем считается сумма; в `D_lgb_native` `boiler_total_power_kw` и `boiler_weighted_efficiency` остаются `NaN`.
   - **Шаг 5 (Пост-контроль и сборка матриц признаков):** проверка инвариантов (`has_curtain=false => 0`, `gate_count=0 => 0`, `boiler_count=0 => 0`), фиксация `imputation_method`, `donor_count`, `transform_version`, и контроль поимённых allowlist для `A` и `B–D`. Выбор лучшей стратегии импутации (`KNN` vs `group_median_mode` vs `lgb_native_nan`, в т.ч. без нормализации для деревьев) выполняется по `validation (2024)`.

---

## 9. Эксперимент A–D, метрики и статистический критерий (R6, R7, C1)

### 9.1. Поимённые allowlist и матрица опытов (строго на одних интервалах и `branch_attributed_gcal`)
- **Поимённый allowlist опытов `A_clean` / `A_masked` (только признаки `v1`, `V2_ONLY_FEATURES` полностью запрещены):**
  - *Геометрия и паспорт `v1`:* `object_type`, `placement_type`, `total_area_m2`, `heated_area_used` (`heated_area_m2`), `avg_ceiling_height_m`, `building_floors`, `build_year`, `wall_material`, `insulation_level`, `window_type`, `adjacent_heated_spaces`, `heating_type`, `weather_automation`, `climate_profile`.
  - *Погода и календарь `v1` (строго только из `t_mean_c` и `hdd_18`!):* `duration_days`, `hdd_18`, `area_hdd`, `hdd_per_day`, `cold_share`, `cold_hdd`, `smooth_cold_hdd`, `degree_days_12`, `degree_days_15`, `month_cos`, `month_sin`.
  - *История `v1` (только для `history_norm`, не для `cold_start`):* `past_intensity`, `past_heat_estimate`, `weather_reference_gcal`.
  - *Запрет `v2`-only признаков в `A` (проверяется явным `assert set(X_A.columns).isdisjoint(V2_ONLY_FEATURES)`):* в `A` **строго исключены** `t_min_c`, `t_max_c`, `diurnal_temp_range`, `heating_season_active`, `season_id`, `season_elapsed_days`, `heated_volume_m3`, `total_volume_m3`, `weekly_schedule`, `operating_hours_interval`, `door_open_minutes_per_day_interval` и все остальные новые паспортные/инженерные признаки `v2`.
- **Поимённый allowlist опытов `B_clean` / `C` / `D` (`v1 + v2`):** включает все поля allowlist `A` плюс все новые поля с отметкой `Norm: B-D` из раздела 6 (`heated_volume_m3`, `total_volume_m3`, `t_min_c`, `t_max_c`, `diurnal_temp_range`, `heating_season_active`, `season_elapsed_days`, `weekly_schedule`, `operating_hours_interval`, `door_open_minutes_per_day_interval`, ограждения, вход/ворота, завеса, котлы, трубы, уставка `target_indoor_temp_c`). Ключ `season_id` и поля `Norm: NO` (`actual_work_temp_c`, `actual_nonwork_temp_c`, `season_end_date`, `season_duration_days`, `heat_quality_*`) исключены.
- **Сценарии на единой популяции:**
  - **`A_clean`:** allowlist `A` на чистом эталоне (без пропусков).
  - **`A_masked`:** allowlist `A` с маской пропусков на старых `secondary`-полях `v1` (`build_year`, `wall_material`, `insulation_level`, `window_type`, `adjacent_heated_spaces`, `weather_automation`) и `cold_start` на входах `A`.
  - **`B_clean`:** allowlist `B–D` на чистом эталоне.
  - **`C`:** allowlist `B–D` после шага детерминированной очистки обратимых искажений (замороженная модель `B_clean`, проверка `max |pred_C - pred_B| <= 1e-6` Гкал).
  - **`D` (`D_knn`, `D_group`, `D_lgb_native`):** allowlist `B–D` на сыром вводе с искажениями и 5–15% пропусками после выполнения шагов 1–5; выбор лучшего метода заполнения по `validation (2024)`, итоговый тест на `2025`.

### 9.2. Единые формулы метрик и кластерного bootstrap (C1)
1. **Основная метрика по срезу $S$ (pooled row-level MAE):**
   $$\text{MAE}(M, S) = \frac{1}{|S|} \sum_{(b, t) \in S} \left|\hat{y}_{b,t}^{(M)} - y_{b,t}\right|$$
   (Аналогично $\text{WAPE}(M, S) = 100 \cdot \frac{\sum_{(b,t) \in S} |\hat{y}_{b,t}^{(M)} - y_{b,t}|}{\sum_{(b,t) \in S} y_{b,t}}$ при $\sum y_{b,t} > 0$).
2. **Парный кластерный бутстрэп по `branch_id` ($B = 2000$ ресемплов, фиксированный `seed`):**
   Для каждого уникального $b \in U(S)$ вычисляются: число интервалов $n_b = |S_b|$, сумма ошибок модели $M_1$ ($E_{1,b}$) и базовой модели $M_0$ ($E_{0,b}$). В каждом бутстрэп-ресемпле $r = 1,\dots,B$ выбирается $|U|$ идентификаторов ОПС с возвращением $b_1^{(r)}, \dots, b_{|U|}^{(r)}$, и **отношение MAE пересчитывается внутри ресемпла**:
   $$\text{MAE}^{(r)}(M_1) = \frac{\sum_{j=1}^{|U|} E_{1, b_j^{(r)}}}{\sum_{j=1}^{|U|} n_{b_j^{(r)}}}, \quad \text{MAE}^{(r)}(M_0) = \frac{\sum_{j=1}^{|U|} E_{0, b_j^{(r)}}}{\sum_{j=1}^{|U|} n_{b_j^{(r)}}}, \quad \Delta_{\text{rel}}^{(r)} = \frac{\text{MAE}^{(r)}(M_1) - \text{MAE}^{(r)}(M_0)}{\text{MAE}^{(r)}(M_0)} \times 100\%$$
   95% ДИ = перцентили `[2.5, 97.5]` по $\{\Delta_{\text{rel}}^{(r)}\}_{r=1}^B$.
3. **Граничные случаи:**
   - При $|S| == 0$ или $|U| == 0$ метрики и ДИ -> `null`, `status = "empty_slice"`.
   - При $\text{MAE}(M_0) == 0$ или $\text{MAE}^{(r)}(M_0) == 0$ в любом ресемпле деление запрещено -> `rel_delta_ci = null`, `status = "zero_baseline_mae"` (выводится абсолютная разность $\text{MAE}(M_1) - \text{MAE}(M_0)$).
   - При $|U| < 20$ в срезе выставляется флаг `low_cluster_count = true`.
4. **Обязательные срезы:** `warehouse`, `embedded`, `detached`, `climate_profile`, квантили пропусков (`0%`, `(0..10%]`, `>10%`), `unseen_branches` (`passport_weather_cold_start`), `cross_boundary_eval`, независимый `seed` генератора.
5. **Открытое решение владельца до запуска `DS-05` (R7):** зафиксировать допустимую верхнюю границу 95% ДИ для $\Delta_{\text{rel}}$ (`D` против `A_clean` и `B_clean`): **`<= +2.0%`** или **`<= 0.0%`**.


## Уточнения реализации DS-02–DS-06 от 28 ноября 2026

По команде владельца выполнить все этапы выбран строгий порог отсутствия деградации: верхняя граница 95% ДИ изменения MAE <= 0%. В B–D дополнительно вычисляются active_hdd_18, heating_load_index, passport_heat_reference_gcal, physical_heat_reference_gcal: производные разрешённых погоды, сезона, геометрии, уставки и исключительно предшествующей train-истории. В A они запрещены. Полный расширенный набор испытан; для передачи выбран устойчивый вариант на обязательных входах. Это явное уточнение набора производных, не изменение первичных источников или временной доступности.

В evaluation добавлена monthly_heat_truth.csv с первичным ключом (branch_id, month) и синтетическими latent-метками: поставка >120% / <90% контрфактического спроса. Файл запрещён обработке и нормативной модели. Отдельный сигнал температуры — средняя по отапливаемому объёму рабочая температура ниже уставки более чем на 1,5 °C; это инженерная демонстрация, не норматив и не автоматическое требование.

Итоговые SHA архивов хранятся во внешних manifest.json: отчёт внутри архива не содержит хеш самого архива, чтобы исключить самоссылку и обеспечить воспроизводимость между каталогами. Подробности: tasks/reports/DATASET_V2_FINAL.md.
