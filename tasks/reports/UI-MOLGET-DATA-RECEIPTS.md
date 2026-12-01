# UI-MOLGET-DATA-RECEIPTS

Статус IN_REVIEW, 30.11.2026. Продолжение локальных изменений molget 1abe93c.

Причины

- OPS-0057 был жёстко задан в калькуляторе. У демо-сотрудника доступ только к OPS-0304 / 900304. Ответ 404 корректно защищал область доступа.
- В dataset-режиме factual benefit игнорировал выбранный ресурс и отдавал список по всем ресурсам.
- Кнопка режима использовала несуществующий primary-button, file input, ссылки и fieldset имели стандартное оформление браузера.
- По теплу OPS-0304 за 2025-12 есть фактические 7.735 Гкал. В исходном contracts.csv для 2023–2025 payment_scheme=internal_heat_no_bill, direct_billing=False, тариф и отдельное начисление равны нулю. Газ оплачивается отдельным ресурсом. Ноль не является пропуском.

Изменены

- frontend/src/features/analytics/BenefitCalculator.tsx — выбор из доступных dataset ОПС, загрузка и ошибка списка, корректный стартовый выбор, условная подсказка о примере OPS-0004.
- backend/app/api/routes/analytics.py — фильтрация выбранного ресурса при demo_branch в dataset actual. Существующий branch_id-вызов сохраняет список ресурсов. Проверка scope сохранена.
- backend/tests/api/test_benefit_resource.py — две регрессионные проверки ресурса, совместимости branch_id и отказа при чужом scope.
- frontend/src/features/analytics/OverviewPage.tsx — при положительном потреблении и нулевом начислении видны количество и сумма, есть пояснение.
- frontend/src/features/analytics/ReceiptPanel.tsx и frontend/src/final.css — общие кнопки, ссылки-образцы, file selector, скруглённая рамка 16 px, единые подписи.
- frontend/src/features/analytics/DatasetForecast.tsx — промежуток между соседними ссылками действий.

Фактические проверки

- npm run typecheck, npm run lint — успешно.
- npm test -- --run src/tests/analytics/analytics.test.tsx — 6 passed.
- npm run build — успешно, предупреждение о чанке >500 kB.
- pytest test_analytics.py::test_benefit_api_demo_and_branch_scope и test_benefit_resource.py с --basetemp=outputs/local-molget/pytest-benefit-review — 3 passed. Первый запуск остановился из-за запрета доступа к системному Temp, рабочая папка устранила проблему.
- Playwright benefit-check-final.mjs — сотрудник автоматически получает OPS-0304, ответ benefit 200, только heat. Открытие формы таблицы на обзоре, скругление fieldset 16 px, pageerror отсутствуют. Снимки benefit-scoped.png и receipt-styled.png просмотрены.
- git diff --check — успешно.

Ограничения

У сотрудника с единственным доступным ОПС может отсутствовать оценка по аналогам. Данные других объектов ради этого не раскрываются. Исправлен дополнительный источник пустого прогноза — форма квитанции теперь берёт месяц обзора вместо предыдущего календарного месяца за пределами датасета. После ручного выбора или импорта месяц пользователя сохраняется. За пределами 2023–2025 модельных данных по-прежнему нет.

Backend перезапущен, сайт http://127.0.0.1:15178/. Изменения локальные, commit и push не выполнялись.
