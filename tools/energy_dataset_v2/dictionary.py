import pandas as pd

from .verify import KEYS
from .gas_personnel import NEW_KEYS


PURPOSE = {
    'locations': 'Синтетическая география; координаты центров населённых пунктов',
    'branches': 'Паспорт ОПС и состояние оборудования на начало периода',
    'rooms': 'Покомнатный баланс площади, объёма и мощности',
    'boilers': 'Отдельные котлы собственных котельных',
    'weather_daily': 'Общая синтетическая погода для местности на дату',
    'heating_seasons': 'Агрегат дней отопительного сезона за календарный год',
    'heat_operation_hours': 'Плановые и фактические режимы эксплуатации и посещаемость за месяц',
    'heat_room_temperatures': 'Покомнатные точечные замеры, без вывода о длительности нарушения',
    'contracts': 'Датированные условия договора, включая порог и ставку требования',
    'tariffs': 'Фиксированная часть и ставка за единицу ресурса',
    'meters': 'Приборы с начальным показанием, границей учёта и оплаты',
    'readings': 'Накопительные показания в единице прибора на границе месяца',
    'heat_intervals': 'Тепло в Гкал за закрытый календарный месяц',
    'resource_intervals': 'Расход и начисления по каждому прибору и ресурсу',
    'monthly_invoices': 'Сумма начислений по ОПС и месяцу',
    'passport_history': 'Версии состояния оборудования на дату расчёта',
    'passport_changes': 'Журнал датированных мероприятий и затрат',
    'contractual_events': 'Договорные свидетельства и жалобы, заявленная сумма отдельно от выплаты',
    'claim_payments': 'Фактические выплаты в синтетической истории',
    'gas_equipment': 'Газовое оборудование и состояние обслуживания на начало месяца',
    'personnel_plan': 'План штата, работы и ставок, доступный на начало месяца',
    'personnel_payroll': 'Закрытые агрегированные начисления за месяц до удержаний',
}

DESCRIPTIONS = {
    'branch_id': 'Стабильный бизнес-ключ ОПС; совпадает с реестром v1',
    'location_id': 'Ключ населённого пункта', 'filial_id': 'Ключ филиала', 'filial_name': 'Название филиала',
    'synthetic_address': 'Вымышленный адрес из реестра v1', 'room_id': 'Ключ помещения', 'purpose': 'Назначение помещения',
    'region_code': 'Код региона', 'region_name': 'Название региона', 'federal_district': 'Федеральный округ',
    'settlement_name': 'Название населённого пункта', 'settlement_type': 'Тип населённого пункта',
    'climate_profile': 'Климатическая категория симуляции', 'coord_precision': 'Точность координат: центр города',
    'latitude': 'Широта центра населённого пункта', 'longitude': 'Долгота центра населённого пункта',
    'object_type': 'Тип ОПС или отдельный склад', 'placement_type': 'Встроенное или отдельное здание',
    'building_archetype': 'Комбинация типа ограждений и размещения', 'building_floors': 'Число этажей здания',
    'branch_floor': 'Этаж ОПС', 'build_year': 'Год строительства', 'last_renovation_year': 'Год последнего капремонта',
    'adjacent_heated_spaces': 'Какие соседние помещения отапливаются', 'heated_fraction': 'Доля площади комнаты с отоплением',
    'include_in_comfort_average': 'Учитывать комнату при оценке комфорта; исключает чердак и внутренний склад',
    'emitter_type': 'Тип отопительного прибора', 'emitter_power_kw': 'Установленная мощность приборов комнаты',
    'boiler_id': 'Ключ единицы котельного оборудования', 'nominal_power_kw': 'Номинальная мощность котла',
    'efficiency_pct': 'КПД котла в процентах', 'fuel': 'Топливо котла',
    'outdoor_lighting_hours_day': 'Период активности наружного освещения; мощность масштабируется отдельно',
    'meter_id': 'Ключ счётчика', 'resource': 'Вид ресурса: heat, electricity, water, gas',
    'initial_value': 'Стартовое накопительное показание на 2023-01-01', 'unit': 'Единица ресурса: Gcal, kWh или m3',
    'accounting_boundary': 'Объём относится к конкретному ОПС в этой версии',
    'billing_boundary': 'utility_bill оплачивается; internal_submeter отражает полезное тепло без повторного счёта',
    'meter_scope': 'Прибор только отопления либо полного расхода соответствующего ресурса',
    'installed_before_2023': 'Прибор существовал к началу первой границы показаний',
    'reading_id': 'Ключ накопительного показания', 'reading_date': 'Дата границы периода',
    'reading_value': 'Накопительное показание в единице прибора', 'reading_gcal': 'Накопительное тепло; применимо только к теплу',
    'reading_status': 'Качество опубликованного показания', 'quantity': 'Разность показаний в единице ресурса',
    'start_value': 'Накопительное показание на начало', 'end_value': 'Накопительное показание на окончание',
    'contract_id': 'Ключ договора на ОПС, ресурс и срок', 'tariff_id': 'Ключ датированной ставки',
    'payment_scheme': 'Фиксированная, переменная, смешанная или неоплачиваемая схема',
    'billing_unit': 'Единица учёта тарифа', 'direct_billing': 'Ресурс оплачивается отдельно',
    'minimum_working_c': 'Договорной порог температуры в рабочие часы',
    'claim_rub_per_confirmed_hour': 'Рубли за подтверждённый час нарушения',
    'cost_rub': 'Начисление за период: фиксированная часть плюс количество × ставка',
    'variable_tariff_rub_per_unit': 'Переменная ставка в рублях за единицу ресурса',
    'variable_tariff_rub_per_gcal': 'Переменная ставка за Гкал, только для тепла',
    'fixed_part_rub_per_month': 'Фиксированное месячное начисление',
    'interval_id': 'Ключ интервала ресурса', 'months_spanned': 'Число календарных месяцев в интервале',
    'is_individual_comparable': 'Расход можно отнести к этому ОПС',
    'consumption_gcal': 'Разность двух граничных показаний тепла', 'branch_attributed_gcal': 'Часть тепла, отнесённая к ОПС',
    'cost_status': 'Статус точности начисления', 'cost_uncertainty_note': 'Причина неопределённости начисления, если есть',
    'event_id': 'Ключ датированного договорного события', 'event_type': 'Замер регистратором или жалоба',
    'evidence_source': 'Тип источника договорного свидетельства', 'confirmed_hours': 'Часы из непрерывного замера',
    'claim_rub': 'Сумма к предъявлению по свидетельству; для жалобы неприменимо',
    'paid_rub': 'Сумма фактического возмещения', 'payment_id': 'Ключ выплаты',
    'resolution_status': 'Выплата, право на требование или необходимость замера',
    'investment_cost_rub': 'Цена выполненного мероприятия, отдельно от счёта и возмещения',
    'field': 'Изменённое поле состояния оборудования', 'old_value': 'Предыдущее состояние поля',
    'new_value': 'Новое состояние поля', 'effective_from': 'Первый день действия версии или мероприятия',
    'effective_to': 'Первая дата по окончании действия версии',
    'month': 'Первый день закрываемого календарного месяца', 'observation_type': 'Рабочий или нерабочий точечный замер',
    'working_hours': 'Плановые рабочие часы за месяц', 'outside_schedule_hours': 'Дополнительные часы за месяц',
    'planned_visitors': 'План посещений, доступный к расчётной дате', 'visitors': 'Фактические посещения за месяц',
    'person_hours': 'Сумма человеко-часов сотрудников и посетителей',
    'staff_person_hours': 'Человеко-часы сотрудников', 'average_people_during_open_hours': 'Среднее число людей в рабочее время',
    'planned_door_open_minutes_day': 'Плановая длительность открытия двери, мин/сутки',
    'door_open_minutes_day': 'Наблюдаемая длительность открытия двери, включая неисправность',
    'daylight_hours': 'Приблизительная длительность светового дня',
    'heating_days': 'Дни отопления в календарном году', 'is_heating_day': 'День внутри отопительного сезона',
    'cold_spell': 'Синтетическое погодное похолодание в местности', 'weekday': 'День недели, 0 = понедельник',
    'hdd_18': 'Градусо-сутки относительно 18 °C', 'cdd_22': 'Градусо-сутки относительно 22 °C',
    'is_synthetic': 'Флаг синтетического происхождения записи',
}

SUFFIX_UNITS = {'_m2k_w': 'м²·К/Вт', '_w_m2k': 'Вт/(м²·К)', '_m2': 'м²', '_m3': 'м³', '_mm': 'мм',
                '_m': 'м', '_c': '°C', '_kw': 'кВт', '_kwh': 'кВт·ч', '_pct': '%', '_gcal': 'Гкал',
                '_rub': '₽', '_hours_day': 'ч/сутки', '_minutes_day': 'мин/сутки', '_days': 'сутки'}

UNITS = {**dict.fromkeys(['reading_value', 'initial_value', 'quantity', 'start_value', 'end_value'], 'см. unit'),
         'fixed_part_rub_per_month': '₽/месяц', 'variable_tariff_rub_per_unit': '₽/ед.',
         'variable_tariff_rub_per_gcal': '₽/Гкал', 'claim_rub_per_confirmed_hour': '₽/ч',
         'latitude': '°', 'longitude': '°', 'wall_r_m2k_w': 'м²·К/Вт', 'window_u_w_m2k': 'Вт/(м²·К)',
         'hdd_18': '°C·сутки', 'cdd_22': '°C·сутки', 'confirmed_hours': 'ч', 'working_hours': 'ч/месяц',
         'outside_schedule_hours': 'ч/месяц', 'person_hours': 'чел.·ч', 'staff_person_hours': 'чел.·ч',
         'daylight_hours': 'ч/сутки', 'visitors': 'посещений/месяц', 'planned_visitors': 'посещений/месяц',
         'employees_per_shift': 'чел./смена', 'average_people_during_open_hours': 'чел.',
         'cleaning_days_per_week': 'раз/неделю', 'heated_fraction': 'доля'}


def dictionary(public):
    rows = []
    for table, data in sorted(public.items()):
        for field, dtype in data.dtypes.items():
            kind = 'date/time' if pd.api.types.is_datetime64_any_dtype(dtype) else (
                'boolean' if pd.api.types.is_bool_dtype(dtype) else 'numeric' if pd.api.types.is_numeric_dtype(dtype) else 'text/enum')
            unit = UNITS.get(field, next((unit for suffix, unit in SUFFIX_UNITS.items() if field.endswith(suffix)), '—'))
            if table in NEW_KEYS:
                unit = next((unit for prefix, unit in (
                    ('planned_rate_rub_per_hour', '₽/ч'), ('planned_headcount', 'чел.'),
                    ('planned_paid_hours', 'чел.·ч'), ('paid_regular_hours', 'чел.·ч'),
                    ('paid_overtime_hours', 'чел.·ч'), ('seasonal_headcount', 'чел.'),
                    ('planned_operations', 'операций/месяц'), ('actual_operations', 'операций/месяц'),
                    ('days_since_', 'дни')) if field.startswith(prefix)), unit)
                if field.endswith('_kopecks'):
                    unit = 'коп.'
                if field.endswith('_age_years'):
                    unit = 'лет'
            description = DESCRIPTIONS.get(field, field.replace('_', ' '))
            applies = 'условно; not_applicable' if data[field].astype(str).eq('not_applicable').any() else 'все строки'
            rows.append((table, field, kind, unit, field in (KEYS | NEW_KEYS)[table], applies, description, PURPOSE[table]))
    return pd.DataFrame(rows, columns=['table', 'field', 'type', 'unit', 'key', 'applicability', 'description', 'table_purpose'])
