# INT-01 — Композиция модулей и реальная интеграция

- Исполнитель: Google Antigravity.
- Приоритет: P0. Статус: DONE.
- Зависимости: BE-05, BE-07, FE-02, FE-03, FE-04.
- Критерии хакатона: K1,K4,K6,K7.
- Начало: только после явного разрешения владельца и DONE зависимостей.

## Цель
Собрать модули в одно локальное приложение с настоящим REST.

## Разрешённые файлы
backend/app/{main.py,config.py}; backend/app/api/composition.py; frontend/src/{main.tsx,app/bootstrap.tsx,app/router.tsx}; frontend/src/shared/api/schema.d.ts; frontend/vite.config.ts; scripts/*; README.md; manifests/locks только при обоснованной необходимости; backend/tests/contracts/test_runtime_parity.py.
Дополнительно только tasks/reports/INT-01.md и собственный статус в этом задании. Чужие файлы, общий router и manifests не менять; при необходимости передать запрос INT-01. Соседние задачи не выполняются в рамках этой.

## Функциональные требования
Подключить backend routers/dependencies/UoW, exports ReportingService от BE-07, frontend routes/provider. Инициализация seed через CLI до serve только если store отсутствует. Общий Query invalidation, scoped notifications. Проверить OpenAPI parity, regenerate types только при неизменном normative contract. Убрать production fixture imports, описать единый запуск. Нужные исправления feature файлов возвращать владельцу задачи CHANGES_REQUESTED, не расширять молча свою область.

## Дизайн
Сохранять docs/DESIGN_CONCEPT.md, DESIGN_SYSTEM.md и docs/design-preview/index.html. UI русский, состояния loading/empty/error, accessible labels/focus, единицы и маркировка демо. Для backend: возвращать явные quality/reason и русский безопасный текст ошибок; дизайн-файлы не править.

## API-контракт
Все paths contracts/openapi.json, runtime /openapi.json parity по operation/schema semantics.
Нормативны contracts/openapi.json и docs/API_CONTRACT.md, правила доступа docs/ROLE_MATRIX.md. Не вводить локальные несовместимые DTO. Если контракт требует исправления, остановить только затронутую часть и передать точное изменение Tech Lead, не менять его самостоятельно.

## Необходимые skills
api-integration, testing; no-comments. Проверить доступность чтением SKILL.md; отсутствующие навыки не объявлять применёнными. При дефекте использовать systematic-debugging. Требования AGENTS.md обязательны.

## Критерии готовности
Все routes подключены, login→API→service→JSON работают, после restart новая reading сохранена. dev Ctrl+C завершает оба, no network cloud/DB. Сгенерированные types без diff. Runtime contract matches approved spec. Нет мёртвых buttons для обязательных функций.
Реальные результаты команд приложить к отчёту; нет tests — не выдавать как pass. IN_REVIEW после завершения; Codex проверяет реальные изменения и переводит в DONE/CHANGES_REQUESTED.

## Команды проверки
Из корня проекта после bootstrap. Эти команды — контракт будущих scripts/tests, сейчас не запускались.

pwsh -File .\scripts\check.ps1; npm --prefix frontend run api:check; & .\backend\.venv\Scripts\python.exe -m pytest backend/tests/contracts/test_runtime_parity.py -q; pwsh -File .\scripts\dev.ps1

## Ожидаемый результат
Проверяемый модуль в указанных границах, тесты инвариантов и короткий отчёт tasks/reports/INT-01.md с файлами, результатами и ограничениями. Без БД, Docker, публикации и субагентов.


Разрешение Codex по INT-01_REVIEW.md: дополнительно backend/tests/api/test_exports.py, только безусловное присваивание reporting_service в build_exports_test_app (R1).


Точечное разрешение Codex INT-01_REREVIEW.md: backend/app/api/routes/maintenance.py — только строгий EmptyDTO body read_notification и import; backend/tests/api/test_maintenance.py — только regression body при необходимости. Остальная BE-06 не передаётся.



