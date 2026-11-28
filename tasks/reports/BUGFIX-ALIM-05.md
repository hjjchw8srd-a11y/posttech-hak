# Исправления карточки работ и выбора ресурса

Дата: 29 ноября 2026. Исходная ветка: alim_05, коммит ef1d00b. Статус: IN_REVIEW.

## Причины и изменения

1. Кнопка «Открыть карточку» создавала карточку ниже длинной таблицы; её заголовок находился на Y=2944 при высоте окна 720. Добавлены фокус заголовка и прокрутка к центру экрана. Проверены открытие и закрытие карточки, сохранены существующие ограничения редактирования выполненных работ.
2. При выборе воды сохранялась метрика intensity_area, запрещённая сервером. Добавлен единый список допустимых метрик ресурса. Для воды выбирается intensity_visitors; несовместимые значения из URL нормализуются до запроса. Фильтры, запрос рейтинга и экспорт используют одну эффективную метрику.
3. Твёрдое топливо имеет analytic_kind=custom, ранее исключённый из рейтингов. Минимальное расширение методологии: разрешён только фактический Q/area, внутри одного resource_id и прежней сопоставимой группы. Общий helper допускает custom исключительно по явному параметру из рейтинга. Аномалии, прогноз нормы и процентные метрики custom не включены. Авторизация, география, минимум объектов и требования к показаниям сохранены. Недостаток данных возвращается как insufficient и отображается штатным сообщением.

## Изменённые файлы

- frontend/src/features/maintenance/MaintenancePage.tsx.
- frontend/src/features/leaderboard/LeaderboardSection.tsx и leaderboardApi.ts.
- backend/app/services/leaderboard.py и recommendations.py.
- frontend/src/tests/leaderboard/leaderboard.test.tsx, frontend/src/tests/maintenance/maintenance.test.tsx.
- backend/tests/domain/test_leaderboard.py.
- tests/scripts/check_alim05_bugs.cjs; docs/LEADERBOARD.md; этот отчёт.

## Реальные проверки

- pytest backend/tests/domain и backend/tests/api/test_exports.py: 27 passed. Отдельный прогон рейтинга и API аналитики: 8 passed.
- Полный frontend vitest с --configLoader runner: 46 passed, 11 файлов.
- Frontend typecheck, lint и build: PASS; ruff затронутых Python-файлов: PASS.
- node tests/scripts/check_alim05_bugs.cjs: PASS. Карточка видима и получает фокус; вода, твёрдое топливо, возврат к электричеству и выбор города Остров не вызывают ошибок API. Вода использует intensity_visitors, твёрдое топливо — intensity_area.

Логи: Postcode/outputs/local-alim_05/fixes-backend.log, fixes-domain-export.log, fixes-frontend-all.log, fixes-build.log, fixes-browser.log.

## Запущенная версия и ограничения

Исправленная копия работает на http://127.0.0.1:15175, backend — http://127.0.0.1:18050. Изменений постоянных пользовательских данных, сброса снимка и публикации в GitHub не выполнялось. Демо-входы браузерных проверок создавали только штатные локальные сессии.

Для твёрдого топлива в некоторых группах мало сопоставимых объектов: в таком случае рейтинг отсутствует по причине insufficient, а не из-за 422. Значения и места не выдумываются. Сборка сохраняет предупреждение о размере frontend chunk; pytest — предупреждение зависимости TestClient/httpx.
