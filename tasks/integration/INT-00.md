# INT-00 — Основа проекта и воспроизводимый запуск

- Исполнитель: Google Antigravity.
- Приоритет: P0. Статус: DONE.
- Зависимости: —.
- Критерии хакатона: K6,K7.
- Начало: только после явного разрешения владельца и DONE зависимостей.

## Цель
Подготовить окружение и фиксированные команды для независимых модулей, не реализуя их бизнес-логику.

## Разрешённые файлы
Root package.json/package-lock.json, .gitignore, .env.example, THIRD_PARTY.md, README.md; scripts/*; frontend/{package.json,package-lock.json,index.html,vite.config.ts,tsconfig*,eslint.config.*,vitest.config.*,playwright.config.*}; frontend/src/{main.tsx,app/bootstrap.tsx,shared/api/schema.d.ts}; backend/{pyproject.toml,requirements.in,requirements.lock}; backend/app/{__init__.py,main.py,config.py}; backend/tests/conftest.py; backend/tests/contracts/test_openapi_document.py. Каталоги skeleton без feature реализации.
Дополнительно только tasks/reports/INT-00.md и собственный статус в этом задании. Чужие файлы, общий router и manifests не менять; при необходимости передать запрос INT-01. Соседние задачи не выполняются в рамках этой.

## Функциональные требования
Применить ARCHITECTURE. Создать bootstrap/dev/check PowerShell7 scripts, обе среды, lockfiles, минимальный health и пустую страницу с демо-маркировкой. Сгенерировать schema.d.ts из уже готового OpenAPI, не менять контракт. dev.ps1 должен после готовности BE-01 создать seed только если store отсутствует; до BE-01 работать health-only. Установки/seed не делать на каждом dev restart. Создать npm scripts lint/typecheck/test/build/test:e2e/api:generate/api:check; api:check генерирует временный types file и сравнивает без перезаписи. Создать tests selectors, Ruff, pytest config, validate OpenAPI инструмент, список свободных лицензий. DEV_MODE true, localhost only. Никаких DB packages.

## Дизайн
Сохранять docs/DESIGN_CONCEPT.md, DESIGN_SYSTEM.md и docs/design-preview/index.html. UI русский, состояния loading/empty/error, accessible labels/focus, единицы и маркировка демо. Для backend: возвращать явные quality/reason и русский безопасный текст ошибок; дизайн-файлы не править.

## API-контракт
/health; JSON Schema типов всего контракта. /openapi.json runtime окончательно сверяется INT-02.
Нормативны contracts/openapi.json и docs/API_CONTRACT.md, правила доступа docs/ROLE_MATRIX.md. Не вводить локальные несовместимые DTO. Если контракт требует исправления, остановить только затронутую часть и передать точное изменение Tech Lead, не менять его самостоятельно.

## Необходимые skills
api-integration, testing; no-comments. Проверить доступность чтением SKILL.md; отсутствующие навыки не объявлять применёнными. При дефекте использовать systematic-debugging. Требования AGENTS.md обязательны.

## Критерии готовности
Чистая установка по lockfiles; schema валидна OpenAPI3.1; unique operationIds; generated types воспроизводимы. Одна команда dev запускает и останавливает оба процесса, занятый порт сообщает ошибку. README отличает выполненные модули от планируемых. Shared bootstrap/component roots не содержат future stubs с фальшивыми данными.
Реальные результаты команд приложить к отчёту; нет tests — не выдавать как pass. IN_REVIEW после завершения; Codex проверяет реальные изменения и переводит в DONE/CHANGES_REQUESTED.

## Команды проверки
Из корня проекта после bootstrap. Эти команды — контракт будущих scripts/tests, сейчас не запускались.

pwsh -File .\scripts\bootstrap.ps1; npm --prefix frontend run api:check; npm --prefix frontend run typecheck; npm --prefix frontend run build; & .\backend\.venv\Scripts\python.exe -m pytest backend/tests/contracts/test_openapi_document.py -q; pwsh -File .\scripts\dev.ps1 (проверить health и Ctrl+C)

## Ожидаемый результат
Проверяемый модуль в указанных границах, тесты инвариантов и короткий отчёт tasks/reports/INT-00.md с файлами, результатами и ограничениями. Без БД, Docker, публикации и субагентов.

## Review Codex 26.11.2026
Исправить R1–R5 из tasks/reports/INT-00_REVIEW.md. Дополнительная разрешённая область regression tests указана там. После исправлений IN_REVIEW; BE-01/FE-01 пока не начинать.


## Повторная приёмка Codex 26.11.2026
DONE. R1–R5 закрыты; доказательства и ограничения независимых runtime проверок: tasks/reports/INT-00_REREVIEW.md. Предыдущие замечания ниже/выше — история review, текущий статус DONE.

