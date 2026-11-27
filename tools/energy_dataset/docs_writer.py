from decimal import Decimal
import json
from pathlib import Path

from tools.energy_dataset.config import DESCRIPTIVE_PASSPORT_FIELDS, DatasetConfig
from tools.energy_dataset.validate import ValidationReport


def write_data_dictionary(output_dir: Path, config: DatasetConfig) -> Path:
    descriptive_list = ", ".join(f"`{f}`" for f in DESCRIPTIVE_PASSPORT_FIELDS)
    core_missing = "нет" if config.require_core_passports else '`""`'
    knn_note = (
        "пустая контрольная таблица для профиля с обязательными площадями."
        if config.require_core_passports else
        f"контрольная выборка из {config.knn_holdout_count} объектов с известной `total_area_m2` "
        "и скрытой в `public/branches.csv` `heated_area_m2` для воспроизводимой проверки KNN."
    )
    content = f"""# Словарь данных `energy_v1` (PostCode Challenge 2.0)

Все данные в наборе `energy_v1` являются **синтетическими** (`is_synthetic = true`).
Названия субъектов РФ и населённых пунктов реальны и географически согласованы; паспорта ОПС, условные адреса, показания приборов, погода и тарифы сгенерированы синтетически.

## Общие соглашения

- **Кодировка и разделители (в `public/` и `evaluation/`)**: UTF-8, разделитель `,`, перенос строки `\\n`, десятичный разделитель `.`.
- **Интервалы дат**: полуоткрытые `[start_date, end_date)` (включая `start_date`, исключая `end_date`). Весь горизонт наблюдения: `[2023-01-01, 2026-01-01)` (1 096 календарных дней, включая `2024-02-29`, 36 полных месяцев).
- **Обозначение пропусков и «не применимо»**:
  - `""` (пустая строка) — **пропуск / утерянное или неизвестное значение**. Например, незаполненное поле паспорта, пропущенное показание счётчика при `reading_status = missing` или неопределённая стоимость при пропуске через смену тарифа.
  - `"not_applicable"` — **не применимо** по физической/договорной природе объекта (например, `adjacent_heated_spaces` для отдельно стоящего здания, `weather_automation` при исключительно электрическом отоплении, тариф/единица начисления тепла в Гкал при `electric_only`).
  - `0.000` — **измеренный ноль** (достоверное нулевое потребление тепла в летний неотопительный период при `meter_scope = heating_only`).

---

## 1. Публичные таблицы (`public/`)

### 1.1 `public/locations.csv`
- **Что означает одна строка**: 1 реальный населённый пункт РФ.
- **Первичный ключ**: `location_id`.
- **Связи**: родительская таблица для `branches.location_id`, `weather_daily.location_id`, `heat_intervals.location_id`.
- **Единицы и точность координат**: широта и долгота в десятичных градусах WGS84 с явной точностью до центра населённого пункта (`coord_precision = city_centroid`). Не являются координатами конкретного здания ОПС.

| Поле | Тип / формат | Единицы | Пропуск | Описание |
|---|---|---|---|---|
| `location_id` | string | — | нет | Уникальный ID населённого пункта (`LOC-001`..`LOC-100`) |
| `region_code` | string | — | нет | Двузначный код субъекта РФ |
| `region_name` | string | — | нет | Официальное наименование субъекта РФ |
| `federal_district` | string | — | нет | Федеральный округ |
| `settlement_name` | string | — | нет | Название населённого пункта |
| `settlement_type` | string | — | нет | Тип (`город`, `пгт`, `село`) |
| `climate_profile` | enum | — | нет | Климатический профиль (`arctic_subarctic`, `subarctic_maritime`, `subarctic_continental`, `extreme_continental`, `continental_cold`, `continental_moderate`, `temperate_continental`, `temperate_humid`, `maritime_mild`, `southern_mild`, `far_east_monsoon`) |
| `latitude` | float(4) | градусы | нет | Широта центра населённого пункта |
| `longitude` | float(4) | градусы | нет | Долгота центра населённого пункта |
| `coord_precision` | const | — | нет | Всегда `city_centroid` |
| `is_synthetic` | const | — | нет | Всегда `true` |

### 1.2 `public/branches.csv`
- **Что означает одна строка**: наблюдаемый паспорт одного синтетического ОПС (набор за 2023–2025 гг. принят постоянным).
- **Первичный ключ**: `branch_id`.
- **Связи**: `location_id -> locations.location_id`; родитель для `meters.branch_id`, `contracts.branch_id`, `heat_intervals.branch_id`.
- **Предопределённый список из 14 применимых описательных полей для расчёта заполненности**: {descriptive_list}.

| Поле | Тип / формат | Единицы | Пропуск | Описание |
|---|---|---|---|---|
| `branch_id` | string | — | нет | Уникальный ID ОПС (`OPS-0001`..`OPS-2000`) |
| `filial_id` | string | — | нет | ID регионального филиала (`FIL-xx`) |
| `filial_name` | string | — | нет | Наименование филиала (синтетический маркер) |
| `location_id` | string | — | нет | FK -> `locations.location_id` |
| `synthetic_address` | string | — | нет | Условный синтетический адрес |
| `object_type` | enum | — | {core_missing} | Тип объекта (`urban_main`, `urban_standard`, `urban_compact`, `district_hub`, `rural_standard`, `rural_small`) |
| `placement_type` | enum | — | {core_missing} | Размещение (`embedded` — встроенное, `detached` — отдельно стоящее) |
| `building_archetype` | enum | — | `""` | Повторяющийся типовой конструктив здания (маскируется при пропуске материала стен/размещения) |
| `total_area_m2` | decimal(1) | м² | {core_missing} | Общая площадь самого ОПС |
| `heated_area_m2` | decimal(1) | м² | {core_missing} | Отапливаемая площадь самого ОПС (`0 < heated <= total`) |
| `avg_ceiling_height_m` | decimal(2) | м | `""` | Средняя высота потолков ОПС (объём = `heated_area_m2 * avg_ceiling_height_m`) |
| `building_floors` | int | этажи | {core_missing} | Этажность всего здания (не умножать на неё площадь ОПС) |
| `build_year` | int | год | `""` | Год постройки (`<= 2023`) |
| `wall_material` | enum | — | `""` | Материал стен (`brick`, `panel`, `monolith`, `wood`, `aerated_concrete`, `modular_sandwich`) |
| `insulation_level` | enum | — | `""` | Уровень утепления (`none`, `basic`, `modern_standard`, `high_retrofitted`) |
| `window_type` | enum | — | `""` | Тип окон (`old_wood_double`, `pvc_double_pane`, `pvc_triple_energy_saving`) |
| `adjacent_heated_spaces` | enum | — | `""` / `not_applicable` | Смежные отапливаемые помещения (`not_applicable` для `detached`) |
| `heating_type` | enum | — | {core_missing} | Тип отопления (`central_water`, `own_boiler_gas`, `own_boiler_solid_fuel`, `electric_only`) |
| `weather_automation` | enum | — | `""` / `not_applicable` | Наличие погодозависимой автоматики (`yes`, `no`, `not_applicable` при `electric_only`) |
| `weekly_schedule` | enum | — | {core_missing} | Недельный график работы ОПС |
| `is_synthetic` | const | — | нет | Всегда `true` |

### 1.3 `public/weather_daily.csv`
- **Что означает одна строка**: погодные характеристики для одной локации за 1 календарный день (едины для всех ОПС в этой локации).
- **Первичный ключ**: составной `(location_id, date)`.
- **Связи**: `location_id -> locations.location_id`.

| Поле | Тип / формат | Единицы | Пропуск | Описание |
|---|---|---|---|---|
| `location_id` | string | — | нет | FK -> `locations.location_id` |
| `date` | date | YYYY-MM-DD | нет | Календарная дата (`2023-01-01`..`2025-12-31`) |
| `t_mean_c` | decimal(1) | °C | нет | Среднесуточная наружная температура |
| `hdd_18` | decimal(1) | °C·сут | нет | Градусо-сутки отопительного периода: `max(0.0, {config.hdd_base_temp_c} - t_mean_c)` |
| `is_synthetic` | const | — | нет | Всегда `true` |

### 1.4 `public/meters.csv`
- **Что означает одна строка**: 1 узел учёта тепловой энергии в Гкал. У объектов с `electric_only` или безучётной фиксированной арендой записи в `meters.csv` отсутствуют.
- **Первичный ключ**: `meter_id`.
- **Связи**: `branch_id -> branches.branch_id`; родитель для `readings.meter_id`, `heat_intervals.meter_id`.

| Поле | Тип / формат | Единицы | Пропуск | Описание |
|---|---|---|---|---|
| `meter_id` | string | — | нет | Уникальный ID прибора (`MTR-0001`.. ) |
| `branch_id` | string | — | нет | FK -> `branches.branch_id` |
| `accounting_boundary` | enum | — | нет | Граница учёта: `branch_individual` (только ОПС) или `whole_building_shared` (общедомовой/общий на всё здание) |
| `meter_scope` | enum | — | нет | Состав нагрузки: `heating_only` (только отопление) или `heating_and_dhw` (отопление + ГВС) |
| `unit` | const | — | нет | Всегда `Gcal` |
| `installed_before_2023` | const | — | нет | Всегда `true` |
| `is_synthetic` | const | — | нет | Всегда `true` |

### 1.5 `public/readings.csv`
- **Что означает одна строка**: ежемесячный срез состояния прибора на 1-е число месяца (`2023-01-01` .. `2026-01-01`, 37 дат на прибор).
- **Первичный ключ**: `reading_id` (и альтернативный уникальный ключ `(meter_id, reading_date)`).
- **Связи**: `meter_id -> meters.meter_id`.

| Поле | Тип / формат | Единицы | Пропуск | Описание |
|---|---|---|---|---|
| `reading_id` | string | — | нет | Уникальный ID записи (`RDG-000001`..) |
| `meter_id` | string | — | нет | FK -> `meters.meter_id` |
| `reading_date` | date | YYYY-MM-DD | нет | Дата снятия показания (1-е число месяца) |
| `reading_gcal` | decimal(3) | Гкал | `""` | Накопительное показание счётчика (`""` при `reading_status = missing`) |
| `reading_status` | enum | — | нет | `valid` (достоверное показание) или `missing` (пропуск передачи показания) |
| `is_synthetic` | const | — | нет | Всегда `true` |

### 1.6 `public/contracts.csv`
- **Что означает одна строка**: действующий договор теплоснабжения / условия оплаты тепла для 1 ОПС за период 2023–2025 гг.
- **Первичный ключ**: `contract_id` (и 1:1 по `branch_id`).
- **Связи**: `branch_id -> branches.branch_id`; родитель для `tariffs.contract_id`, `heat_intervals.contract_id`.

| Поле | Тип / формат | Единицы | Пропуск | Описание |
|---|---|---|---|---|
| `contract_id` | string | — | нет | Уникальный ID договора (`CTR-0001`..`CTR-2000`) |
| `branch_id` | string | — | нет | FK -> `branches.branch_id` |
| `payment_scheme` | enum | — | нет | `gcal_metered`, `two_part_gcal`, `fixed_rent_all_inclusive`, `shared_building_unallocated`, `not_applicable_electric_only` |
| `billing_unit` | enum | — | нет | `Gcal`, `Gcal_and_month`, `month_flat`, `unallocated`, `not_applicable` |
| `contract_start_date` | date | YYYY-MM-DD | нет | Начало периода договора (`2023-01-01`) |
| `contract_end_date` | date | YYYY-MM-DD | нет | Исключающий конец периода (`2026-01-01`) |
| `is_synthetic` | const | — | нет | Всегда `true` |

### 1.7 `public/tariffs.csv`
- **Что означает одна строка**: тарифный период `[valid_from, valid_to)` одного договора. Периоды одного договора не пересекаются и без разрывов покрывают `[2023-01-01, 2026-01-01)`.
- **Первичный ключ**: `tariff_id`.
- **Связи**: `contract_id -> contracts.contract_id`.

| Поле | Тип / формат | Единицы | Пропуск | Описание |
|---|---|---|---|---|
| `tariff_id` | string | — | нет | Уникальный ID тарифного периода |
| `contract_id` | string | — | нет | FK -> `contracts.contract_id` |
| `valid_from` | date | YYYY-MM-DD | нет | Начало действия тарифа (включительно) |
| `valid_to` | date | YYYY-MM-DD | нет | Окончание действия тарифа (исключая, на границе месяца) |
| `fixed_part_rub_per_month` | decimal(2) / const | руб./мес. | `not_applicable` | Фиксированная составляющая в месяц (`0.00` при одноставочном, `not_applicable` при `electric_only`/`unallocated`) |
| `variable_tariff_rub_per_gcal` | decimal(2) / const | руб./Гкал | `not_applicable` | Переменный тариф за Гкал (`0.00` при фиксированной аренде, `not_applicable` при `electric_only`/`unallocated`) |
| `is_synthetic` | const | — | нет | Всегда `true` |

### 1.8 `public/heat_intervals.csv`
- **Что означает одна строка**: один интервал `[start_date, end_date)` между двумя соседними достоверными (`valid`) показаниями одного прибора.
- **Первичный ключ**: `interval_id`.
- **Связи**: `meter_id -> meters.meter_id`, `branch_id -> branches.branch_id`, `location_id -> locations.location_id`, `contract_id -> contracts.contract_id`.

| Поле | Тип / формат | Единицы | Пропуск | Описание |
|---|---|---|---|---|
| `interval_id` | string | — | нет | Уникальный ID интервала (`INT-000001`..) |
| `meter_id` | string | — | нет | FK -> `meters.meter_id` |
| `branch_id` | string | — | нет | FK -> `branches.branch_id` |
| `location_id` | string | — | нет | FK -> `locations.location_id` |
| `contract_id` | string | — | нет | FK -> `contracts.contract_id` |
| `start_date` | date | YYYY-MM-DD | нет | Начало интервала (включительно) |
| `end_date` | date | YYYY-MM-DD | нет | Конец интервала (исключительно) |
| `duration_days` | int | дни | нет | Число дней (`end_date - start_date`, учитывает 29.02.2024) |
| `months_spanned` | int | мес. | нет | Число полных календарных месяцев в интервале |
| `accounting_boundary` | enum | — | нет | Граница учёта прибора (`branch_individual` / `whole_building_shared`) |
| `meter_scope` | enum | — | нет | Состав нагрузки прибора (`heating_only` / `heating_and_dhw`) |
| `is_individual_comparable` | bool str | — | нет | `true` только при `branch_individual`; `false` для общедомовых приборов |
| `heated_area_m2` | decimal(1) | м² | `""` | Отапливаемая площадь строго из **наблюдаемого** `public/branches.csv` |
| `avg_temp_c` | decimal(2) | °C | нет | Средняя температура за дни `[start_date, end_date)` из `weather_daily.csv` |
| `hdd_18` | decimal(1) | °C·сут | нет | Сумма `hdd_18` за дни `[start_date, end_date)` из `weather_daily.csv` |
| `start_reading_gcal` | decimal(3) | Гкал | нет | Достоверное показание на `start_date` |
| `end_reading_gcal` | decimal(3) | Гкал | нет | Достоверное показание на `end_date` |
| `consumption_gcal` | decimal(3) | Гкал | нет | Расход по прибору `end_reading_gcal - start_reading_gcal` |
| `branch_attributed_gcal` | decimal(3) | Гкал | `""` | Расход, относимый на ОПС (совпадает с `consumption_gcal` при `branch_individual`; `""` для `whole_building_shared`) |
| `payment_scheme` | enum | — | нет | Схема оплаты договора |
| `cost_rub` | decimal(2) | руб. | `""` | Точная начисленная стоимость, если она однозначно определена (`""` при неопределённости) |
| `cost_status` | enum | — | нет | `exact`, `uncertain_tariff_change_in_gap`, `shared_meter_unallocated` |
| `cost_uncertainty_note` | string | — | `""` | Пояснение причины неопределённости стоимости |
| `is_synthetic` | const | — | нет | Всегда `true` |

---

## 2. Закрытая разметка оценки (`evaluation/`)

- `evaluation/branches_full_truth.csv` — полные эталонные паспорта до маскирования, включая скрытые латентные факторы генерации.
- `evaluation/knn_heated_area_truth.csv` — {knn_note}
- `evaluation/missing_readings_truth.csv` — истинные значения пропущенных месячных показаний и фактического расхода за смежные месяцы.
- `evaluation/scenarios_truth.json` — точные ID, даты, эталонные сопоставимые ОПС и расчёт базового и избыточного расхода/стоимости (для перетопа в 2025 г.).

## 3. Демонстрация очистки (`raw_import/`)

- `raw_import/raw_branches_sample.csv`, `raw_import/raw_readings_sample.csv`, `raw_import/CLEANING_RULES.md` — отдельные демонстрационные примеры сырых дефектов (дубли, десятичная запятая, синонимы типа отопления, убывающее/ошибочное показание) и ожидаемых правил их очистки.
"""
    path = output_dir / "DATA_DICTIONARY.md"
    path.write_text(content, encoding="utf-8")
    return path


def write_assumptions(
    output_dir: Path,
    config: DatasetConfig,
    scenarios_truth: dict[str, object],
) -> Path:
    sc1 = scenarios_truth["scenario_1_cold_snap"]
    sc2 = scenarios_truth["scenario_2_thaw_overheating"]
    sc3 = scenarios_truth["scenario_3_tariff_hike"]
    sc4 = scenarios_truth["scenario_4_missed_reading"]
    demo_passport_note = (
        " Для ОПС с индивидуальным учётом отопления площадь и тип размещения сохраняются в "
        "паспорте. В контрольной группе KNN отапливаемая площадь скрывается."
        if config.preserve_heat_passports else ""
    )
    if config.require_core_passports:
        masking_note = (
            "- Обязательный минимум заполнен у каждого ОПС. Это населённый пункт, адрес, "
            "тип объекта и размещения, общая и отапливаемая площади, этажность, тип отопления "
            "и график работы. Профили пропусков по филиалам применяются к дополнительным полям.\n"
            "- Отапливаемая площадь берётся из паспорта. Таблица контрольных пропусков для KNN пуста."
        )
    else:
        masking_note = (
            "- Региональные группы филиалов различаются по частоте пропусков в характеристиках.\n"
            f"- Для проверки KNN выделена контрольная группа из {config.knn_holdout_count} ОПС "
            "с известной `total_area_m2` и скрытой `heated_area_m2`. Истинные значения хранятся "
            "в `evaluation/knn_heated_area_truth.csv`."
        )
    content = f"""# Методика генерации и допущения (`energy_v1`)

## 1. Порядок генерации и физическая согласованность

1. **География и климат**: 100 реальных населённых пунктов в 30 субъектах РФ. Координаты заданы на уровне центра населённого пункта (`coord_precision = city_centroid`). Число синтетических ОПС взвешено по рангу населённого пункта. Минимум на локацию — {config.min_branches_per_location}.{demo_passport_note}
2. **Полный паспорт ОПС**: характеристики генерируются иерархически и условно друг от друга:
   `тип объекта и размещение -> тип здания -> площадь и геометрия -> конструктив и утепление -> отопление, автоматика и договор учёта`.
   - Повторяющиеся типы зданий (`embedded_panel_mkd`, `embedded_brick_mkd`, `embedded_monolith_modern`, `detached_brick_soviet`, `detached_wood_rural`, `detached_aerated_concrete`, `detached_modular_modern`) представлены в разных климатических зонах.
   - Площади `total_area_m2` и `heated_area_m2` всегда относятся только к помещениям самого ОПС; `0 < heated_area_m2 <= total_area_m2` проверяется после округления до `0.1` м².
   - При оценке объёма используется `heated_area_m2 * avg_ceiling_height_m`; суммарная площадь ОПС повторно на `building_floors` не умножается.
3. **Погода и HDD**:
   - Для каждой локации генерируется единый суточный ряд `t_mean_c` с годовым ходом и авторегрессионными синоптическими волнами (похолодания и оттепели) за `[2023-01-01, 2026-01-01)` (1 096 дней, с `2024-02-29`).
   - Базовая температура HDD зафиксирована в конфигурации: `T_base = {config.hdd_base_temp_c} °C`.
   - Суточные градусо-сутки строго детерминированы опубликованной температурой: `hdd_18 = max(0.0, 18.0 - t_mean_c)`.
4. **Отопительный сезон и теплопотребление**:
   - Отопительный сезон в локации управляется гистерезисом по 5-дневному скользящему среднему температуры (порог `{config.heating_season_threshold_c} °C`) с отключением отопления в летний период.
   - При летнем режиме приборы `heating_only` показывают измеренный ноль (`0.000` Гкал), а приборы `heating_and_dhw` сохраняют базовую нагрузку ГВС.
   - Суточный расход пропорционален `heated_area_m2`, `hdd_18`, теплопотерям стен/окон/утепления, высоте потолков, доле смежных тёплых помещений, недельному графику, наличию погодозависимой автоматики (предотвращающей перетоп при оттепелях) и индивидуальному фактору здания.
   - У общедомовых приборов (`whole_building_shared`) показания отражают всё здание целиком (умноженная отапливаемая площадь дома), поэтому в `heat_intervals.csv` такой расход **не** приписывается ОПС (`branch_attributed_gcal = ""`, `is_individual_comparable = false`).
5. **Точность показаний и тарифов**:
   - Накопительные показания квантуются до `0.001` Гкал; расход в `heat_intervals.csv` вычисляется строго как разность опубликованных показаний (`Decimal`).
   - Тарифы действуют на непересекающихся полуоткрытых интервалах `[valid_from, valid_to)` со сменой на границе месяца.
   - При фиксированной аренде (`fixed_rent_all_inclusive`) переменный тариф равен `0.00` руб./Гкал — снижение расхода Гкал не уменьшает счёт.
   - Если пропуск показания перекрыл смену тарифа при ненулевом расходе (`gcal_metered` / `two_part_gcal`), точная стоимость помечена как неопределённая (`cost_rub = ""`, `cost_status = uncertain_tariff_change_in_gap`).

## 2. Неполные данные и проверка KNN

- Целевая заполненность применимых описательных полей в `public/branches.csv` составляет около **{config.target_passport_completeness:.0%}**. Знаменатель исключает значения `not_applicable`.
{masking_note}
- В `public/heat_intervals.csv` поле `heated_area_m2` берётся строго из наблюдаемого `public/branches.csv`, без подстановки из закрытого эталона.

## 3. Сценарии 2025 года для защиты (детали в `evaluation/scenarios_truth.json`)

1. **Общегородское похолодание (`{sc1['branch_id']}`, г. {sc1['settlement_name']}, февраль 2025)**: волна холода опустила температуру по всему городу; у `{sc1['branch_id']}` и сопоставимых ОПС расход вырос пропорционально HDD, удельный расход на м²·HDD остался штатным.
2. **Перетоп при оттепели (`{sc2['branch_id']}`, г. {sc2['settlement_name']}, март 2025)**: при весенней оттепели сопоставимые ОПС снизили расход, а `{sc2['branch_id']}` продолжил потреблять завышенное тепло (контрфактический расход `{sc2['counterfactual_march_2025_gcal']}` Гкал, факт `{sc2['observed_march_2025_gcal']}` Гкал, перетоп `+{sc2['excess_gcal']}` Гкал, переплата `{sc2['excess_cost_rub']}` руб. при тарифе `{sc2['tariff_rub_per_gcal']}` руб./Гкал).
3. **Рост счёта из-за тарифа (`{sc3['branch_id']}`, г. {sc3['settlement_name']}, ноябрь 2025 vs ноябрь 2024)**: при близкой погоде и нормальном физическом расходе Гкал счёт вырос за счёт скачка переменного тарифа с `2025-07-01`.
4. **Пропуск одной месячной передачи (`{sc4['branch_id']}`, г. {sc4['settlement_name']}, `2025-02-01`)**: показание за февраль отсутствует (`reading_status = missing`), корректное показание на `2025-03-01` сформировало единый 59-дневный интервал `[2025-01-01, 2025-03-01)` с точной погодой и стоимостью.

## 4. Ограничения V1

- В V1 характеристики паспорта (площади, утепление, тип отопления, схема договора) считаются неизменными на протяжении 2023–2025 гг.
- Основным и единственным биллингуемым ресурсом V1 является тепловая энергия в Гкал (потребление кВт·ч для `electric_only` и иных нужд остаётся за рамками V1).
- Начисления строятся по календарным месячным срезам (1-е число месяца) и при пропуске через смену тарифа точная стоимость не интерполируется в `cost_rub`, а помечается статусом неопределённости.
- Координаты локаций имеют точность `city_centroid` и пригодны для региональной/городской визуализации, но не для точного позиционирования конкретного здания на улице.
"""
    path = output_dir / "ASSUMPTIONS.md"
    path.write_text(content, encoding="utf-8")
    return path


def build_manual_verification_example(
    output_dir: Path,
    scenarios_truth: dict[str, object],
) -> dict[str, str]:
    sc2 = scenarios_truth["scenario_2_thaw_overheating"]
    return {
        "branch_id": str(sc2["branch_id"]),
        "settlement": str(sc2["settlement_name"]),
        "meter_id": str(sc2["meter_id"]),
        "contract_id": str(sc2["contract_id"]),
        "interval_id": str(sc2["march_2025_interval_id"]),
        "start_date": "2025-03-01",
        "end_date": "2025-04-01",
        "duration_days": "31",
        "start_reading_gcal": str(sc2["march_2025_start_reading_gcal"]),
        "end_reading_gcal": str(sc2["march_2025_end_reading_gcal"]),
        "consumption_gcal": str(sc2["observed_march_2025_gcal"]),
        "tariff_rub_per_gcal": str(sc2["tariff_rub_per_gcal"]),
        "cost_rub": str(sc2["observed_march_2025_cost_rub"]),
        "avg_temp_c": str(sc2["march_2025_avg_temp_c"]),
        "hdd_18": str(sc2["march_2025_hdd_18"]),
    }


def write_validation_report(
    output_dir: Path,
    report: ValidationReport,
    seed: int,
    manual_example: dict[str, str],
) -> tuple[Path, Path]:
    metrics = report.metrics
    rule_lines = "\n".join(
        f"| `{rule}` | {count} | {'OK' if count == 0 else 'FAIL'} |"
        for rule, count in report.rule_violations.items()
    )
    table_lines = "\n".join(
        f"| `public/{tbl}` | {cnt} |"
        for tbl, cnt in report.table_row_counts.items()
    )

    md = f"""# Отчёт автоматической проверки датасета `energy_v1`

- **Seed генерации**: `{seed}`
- **Итоговый статус**: `{'PASS' if report.passed else 'FAIL'}` (всего нарушений: `{report.total_violations}`)

## 1. Размеры сгенерированных публичных таблиц

| Таблица | Число строк |
|---|---|
{table_lines}

## 2. Показатели полноты и пригодности для анализа

- **Число субъектов РФ**: `{metrics['distinct_regions']}`
- **Определение знаменателя заполненности паспорта**: количество ячеек по 14 предопределённым описательным полям (`object_type`, `placement_type`, `total_area_m2`, `heated_area_m2`, `avg_ceiling_height_m`, `building_floors`, `build_year`, `wall_material`, `insulation_level`, `window_type`, `adjacent_heated_spaces`, `heating_type`, `weather_automation`, `weekly_schedule`), в которых значение полного паспорта не равно `not_applicable`.
  - Всего ячеек (2 000 × 14): `{metrics['total_descriptive_cells']}`
  - Применимых ячеек (знаменатель): `{metrics['applicable_descriptive_cells']}`
  - Заполненных применимых ячеек (числитель): `{metrics['filled_applicable_cells']}`
  - **Доля заполненности**: `{metrics['completeness_ratio']:.4%}`
- **ОПС с собственным прибором учёта (`branch_individual`)**: `{metrics['usable_branches_individual']}`
- **ОПС с собственным прибором только на отопление (`heating_only`)**: `{metrics['usable_branches_pure_heating']}`
- **ОПС с собственным прибором `heating_only` и заполненной `heated_area_m2`**: `{metrics['usable_branches_pure_heating_with_area']}`
- **Интервалов для индивидуального сравнения (`is_individual_comparable = true`)**: `{metrics['usable_intervals_individual']}`
- **Интервалов для чистого сравнения отопления (`heating_only`)**: `{metrics['usable_intervals_pure_heating']}`
- **Интервалов `heating_only` с заполненной `heated_area_m2`**: `{metrics['usable_intervals_pure_heating_with_area']}`
- **Интервалов с измеренным нулём (`0.000` Гкал)**: `{metrics['measured_zero_intervals']}`
- **Пропущенных месячных показаний (`reading_status = missing`)**: `{metrics['missing_reading_rows']}`
- **Интервалов с неопределённой стоимостью из-за смены тарифа в пропуске**: `{metrics['uncertain_tariff_gap_intervals']}`
- **Интервалов общедомового учёта без распределения**: `{metrics['shared_unallocated_intervals']}`

## 3. Результаты проверок правил валидатора

| Правило | Нарушений | Статус |
|---|---|---|
{rule_lines}

## 4. Сверяемый вручную пример расчёта (демонстрационный объект)

- **ОПС**: `{manual_example['branch_id']}` (г. {manual_example['settlement']})
- **Прибор и договор**: `{manual_example['meter_id']}` / `{manual_example['contract_id']}`
- **Интервал**: `{manual_example['interval_id']}`, даты `[{manual_example['start_date']}, {manual_example['end_date']})` (`{manual_example['duration_days']}` сут., `avg_temp_c = {manual_example['avg_temp_c']} °C`, `hdd_18 = {manual_example['hdd_18']}`)
- **Начальное и конечное показания**: `{manual_example['start_reading_gcal']}` Гкал -> `{manual_example['end_reading_gcal']}` Гкал
- **Разность в Гкал**: `{manual_example['end_reading_gcal']} - {manual_example['start_reading_gcal']} = {manual_example['consumption_gcal']}` Гкал
- **Тариф (`gcal_metered`, фикс = 0.00)**: `{manual_example['tariff_rub_per_gcal']}` руб./Гкал
- **Стоимость в рублях**: `{manual_example['consumption_gcal']} × {manual_example['tariff_rub_per_gcal']} = {manual_example['cost_rub']}` руб.
"""

    md_path = output_dir / "VALIDATION_REPORT.md"
    json_path = output_dir / "validation_report.json"
    md_path.write_text(md, encoding="utf-8")
    payload = report.to_dict()
    payload["seed"] = seed
    payload["manual_example"] = manual_example
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return md_path, json_path
