# INT-02 — Приёмка обязательного MVP и отчёт

- Исполнитель: Google Antigravity.
- Приоритет: P0. Статус: READY.
- Зависимости: INT-01.
- Критерии хакатона: K1,K2,K3,K4,K5,K6,K7.
- Начало: только после явного разрешения владельца и DONE зависимостей.

## Цель
Подтвердить обязательные сценарии и дать Tech Lead доказательства готовности.

## Разрешённые файлы
tests/e2e/*; frontend/playwright.config.*; backend/tests/contracts/test_acceptance.py; tasks/reports/INT-02.md; tasks/reports/assets/*; README.md только уточнение реальных проверок.
Дополнительно только tasks/reports/INT-02.md и собственный статус в этом задании. Чужие файлы, общий router и manifests не менять; при необходимости передать запрос INT-01. Соседние задачи не выполняются в рамках этой.

## Функциональные требования
Выполнить TEST_PLAN,5roles×scope negatives, import atomicity/restart, custom fields, tariffs/replacement, all3 rank levels/exports, shared filters, formula fixtures. E2E temp data isolated от demo. Снимки dashboard/registry/branch/full leaderboard,360/768/1440, keyboard/zoom. Серьёзный дефект возвращать владельцу задачи, не чинить здесь весь frontend/backend. Не публиковать и не сдавать проект автоматически.

## Дизайн
Сохранять docs/DESIGN_CONCEPT.md, DESIGN_SYSTEM.md и docs/design-preview/index.html. UI русский, состояния loading/empty/error, accessible labels/focus, единицы и маркировка демо. Для backend: возвращать явные quality/reason и русский безопасный текст ошибок; дизайн-файлы не править.

## API-контракт
Полный API, роль/область/формулы/экспорт по утверждённым документам.
Нормативны contracts/openapi.json и docs/API_CONTRACT.md, правила доступа docs/ROLE_MATRIX.md. Не вводить локальные несовместимые DTO. Если контракт требует исправления, остановить только затронутую часть и передать точное изменение Tech Lead, не менять его самостоятельно.

## Необходимые skills
testing, api-integration; no-comments. Проверить доступность чтением SKILL.md; отсутствующие навыки не объявлять применёнными. При дефекте использовать systematic-debugging. Требования AGENTS.md обязательны.

## Критерии готовности
P0 acceptance matrix без необъяснённых fails; реальные logs/screenshots и команды; список непроверенных браузеров честный. Build pass, no DB/remote services, one-command start, README соответствует возможностям. Codex review — последняя стадия, не собственное DONE.
Реальные результаты команд приложить к отчёту; нет tests — не выдавать как pass. IN_REVIEW после завершения; Codex проверяет реальные изменения и переводит в DONE/CHANGES_REQUESTED.

## Команды проверки
Из корня проекта после bootstrap. Эти команды — контракт будущих scripts/tests, сейчас не запускались.

pwsh -File .\scripts\check.ps1; npm --prefix frontend run test:e2e; & .\backend\.venv\Scripts\python.exe -m pytest backend/tests/contracts/test_acceptance.py -q

## Ожидаемый результат
Проверяемый модуль в указанных границах, тесты инвариантов и короткий отчёт tasks/reports/INT-02.md с файлами, результатами и ограничениями. Без БД, Docker, публикации и субагентов.

