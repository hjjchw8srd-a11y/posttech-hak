# Синтетическая сеть

Seed contract: seed=20261125, seed_version=1, namespace UUIDv5 фиксирует INT-00 в seed config; UUIDv5(namespace,"entity_type:stable_key"). clock для fixtures 2026-11-25T09:00:00Z. Никаких новых случайных цифр при GET или refresh. Все даты, timestamps и generated_at воспроизводимы при одинаковой clock. Production Clock отдельно; seed не меняет системное время.

64 branches = 4 региона × 2 населённых пункта × 8. Тверская, Псковская, Смоленская, Ярославская области; города именуются корректно, адреса и индексы помечены вымышленными и не заявляются реальными отделениями. settlement_id стабилен, у одноимённых поселений разные IDs. Не использовать реальные ФИО/телефоны, users «Демо-сотрудник 01».

Основной cohort в каждом городе: 6 городских branches, 100–249 м², 40 ч/нед, central heating, climate=C1. Ещё2: площадь250–400,48 ч/нед, другой type/heating — демонстрация малой группы и insufficient. Visitor counts 500–4000/месяц, positive кроме заранее заданного zero visitor scenario. Тарифы разные, фиксированы в месяце кроме одного tariff-change example с actual reading в точке смены.

История Nov2025–Oct2026, накопительные actual readings на 13 границах (2025-11-01…2026-11-01), плюс точки тарифов/замен. Электричество/тепло/вода у всех, газ у объектов gas heating; custom resource как пример без рейтинга. Между месяцами сезонные факторы heat: [1.2,1.4,1.5,1.4,1.1,0.7,0.3,0.2,0.2,0.3,0.7,1.0] для Nov→Oct. Количества положительные, коррелируют с площадью/посещаемостью, RNG фиксирован. База расхода подбирается так, чтобы не все объекты были аномальными.

Детерминированные scenario IDs в seed manifest: electricity_spike (+50% от группы), water_leak, missing_boundary, estimated_reading, zero_visitors, tariff_change, replacement_meter, overdue_verification, overdue_maintenance, tie_scores, insufficient_cohort, custom_required_field. Missing/estimated внедрять в October у разных основных объектов так, чтобы хотя бы один город сохранил ≥6 eligible для anomaly и ranking demo. Тесты проверяют число eligible, не надеются на RNG.

По каждой standard resource baseline median и аномалии рассчитывает Service Layer, не фиксированный JSON ответ. Явные ties создавать Decimal значениями. Два tariffs не пересекаются, смена meter не нарушает monotonic readings. 5 roles и scopes: employee на одну branch, maintenance/regional на конкретные регионы, manager/admin global. Минимум по одному user роли. Работы planned/in_progress/completed и две overdue, подрядчик, equipment, custom fields всех4 типов. Генератор выдаёт manifest IDs + ожидаемые qualitative cases, тесты независимыми формулами проверяют количественные значения.

Проверки: identical seed→identical normalized snapshot/hash; все FK/unique корректны; 12 months,4 regions,64 branches; expected anomalies находятся; нет ranked missing readings; login каждого типа; restart сохраняет внесённое изменение. Reset — только явная CLI-команда по STORAGE.md.
