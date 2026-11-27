# Расчёты — версия v1

Все вычисления Decimal; Decimal строки на API. round HALF_UP до копеек только стоимость каждого тарифного сегмента, итог — сумма округлённых сегментов; количественные промежуточные значения без округления, вывод до 6 знаков. Тариф RUB/единица; физические единицы никогда не складывать. Нулевое потребление допустимо, отсутствующее — null с reason. Дополнительный ресурс учитывается в рублях и собственной единице, но не в predefined rank без согласованной методологии.

## Период и показания
Период [from,to), от локальной полуночи объекта к UTC с timezone; UI month=YYYY-MM. Показания накопительные. Q=(R_to−R_from)×meter.multiplier. Требуются actual readings ровно на границах и вся цепочка замен. Отрицательная разница →422 READING_DECREASE, не abs. Умножитель неизменен у использованного прибора. Между граничными actual показаниями Q точно для полного интервала, но не для его произвольного подинтервала.

Для замены: сумма Q старого до retired_at и нового от installed_at; финальное actual старого и начальное нового в точке замены, без перекрытия/разрыва времени. Сброс = retire + новый meter, без отрицательных readings. Показания возрастают по времени при вставке и исправлении, проверять обоих соседей. Отсутствует граница/связь → quantity=null, quality=insufficient; не интерполировать для рейтинга. Estimated readings могут отображаться отдельно с явным статусом, но не подменять actual.

## Тарифы
Для каждой пары branch/resource split периода по tariff.valid_from/to. На всех границах нужны actual readings: Q_j×price_j; C=sum(round2(Q_j×price_j)). Пересечение тарифов →422, пробел покрытия → стоимость null reason=tariff_gap. Если менялся тариф без reading на границе, месячное Q известно, но точная стоимость null reason=tariff_boundary_reading_missing; никакой скрытой пропорции по дням. Seed содержит readings во всех точках смены тарифа. Тарифы нулевые допустимы.

## Удельные и сводные
q_area=Q/area_m2 только area>0. q_visitor=Q/visitors только visitors>0; 0 посетителей → null reason=zero_visitors. monthly_cost=sum(cost всех активных ресурсов); если хотя бы один обязательный компонент неизвестен, total=null, known_total и completeness_count возвращаются отдельно. Для сети тот же принцип; нельзя показывать known_total как полный итог. Ресурс обязательный для branch, если есть meter с overlap периода. Multiple meters одного ресурса суммируются при полном покрытии каждого.

delta_abs=current−previous; delta_pct=100×delta_abs/previous только previous>0, иначе null. По месяцу к месяцу расходы можно сравнить описательно с подписью периода, но это не доказательство энергоэффективности. Посетители и часы за месяц не подставляются из другого месяца. Площади/часы/тип/отопление в MVP неизменны в пределах 12-месячной истории; изменение этих полей после появления показаний 409 HISTORICAL_DIMENSION_LOCKED, будущая effective-dated история — этап БД.

## Объяснимое ожидание и аномалия
Группа аналогов определяется LEADERBOARD.md; для target нужно ≥5 других eligible peers за тот же месяц. Для electricity/heat/gas expected=median(Q_peer/area_peer)×area_target. Для water expected=median(Q_peer/visitors_peer)×visitors_target. Target исключён из median, even count — среднее центральных двух. Группа уже фиксирует тип, климат, отопление и часы. Это простая peer baseline, не физическая модель здания. Нехватка peers/visitor или expected<=0 → expected=null и insufficient, не нулевая экономия.

deviation_pct=100×(actual−expected)/expected. Аномалия превышения при deviation_pct>20 и actual−expected>0; порог конфигурации v1, только полные actual месяцы. Работает для четырёх standard resources. История показывается отдельно, seasonal rank сравнивает одинаковый месяц. Недостаток данных — quality issue, не аномалия экономии.

potential_saving_qty=max(0,actual−expected). saving_rub рассчитывается только если за период один известный tariff, price×quantity округлить до копеек; иначе null reason=variable_tariff_estimate_unavailable (без необоснованного распределения ожидаемого по тарифам). Recommendation содержит problem, observed, expected, deviation, hypothesis, action, formula, assumptions, quality, source_revision, methodology_version. Гипотезы: свет вне режима/утечка/настройка отопления; не факты. Эффект — верхняя оценка при полном устранении отклонения и неизменной цене, не гарантированная экономия.

## Контрольные примеры
- 1 000→1 250, multiplier=2: 500 кВт·ч; tariff=6: 3 000.00 RUB; area100 →5; visitors0 → water/visitor null.
- Смена тарифа при readings 100→160→200: 60×5+40×6=540.00 RUB. Только 100→200 без промежуточного reading: Q100, cost=null.
- Замена: старый 900→1000, новый 0→50: Q150. Сброс старого 1000→10 запрещён.
- 0.005 RUB →0.01; два таких сегмента дают0.02. Не округлять итог как0.01.
- Peer median10, area100, actual1250: expected1000, deviation25%, saving_qty250; tariff6 →1500.00 RUB. Ровно20% не аномалия.
- Предыдущее потребление0 → delta_pct null; неполный branch в агрегате → total null и known_total отдельно.

Уточнение Tech Lead 26.11.2026: timezone определяет исторические UTC-границы периода и также неизменна после появления показаний. PATCH с фактической сменой timezone возвращает409 HISTORICAL_DIMENSION_LOCKED; прежний timezone допустим. Effective-dated история — за пределами MVP.
