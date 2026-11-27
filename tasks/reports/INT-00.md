# Отчёт по задаче INT-00 — Основа проекта и воспроизводимый запуск

- Статус: **IN_REVIEW**
- Исполнитель: Google Antigravity
- Зависимости: `—`

## Применённые навыки и правила
- Проверены чтением в `C:\Users\Алексей\.agents\skills\`: `api-integration`, `testing`, `no-comments`.
- Применены правила `AGENTS.md`: без БД/SQLite/ORM/Docker/VPS, без субагентов, без `git push`, `no-comments` соблюдён во всех созданных файлах кода и скриптов (`AST/tokenize` и построчная проверка: `0` комментариев и docstrings).
- По согласованию с владельцем продукта на хосте предварительно установлены `Python 3.12.10` (`py install 3.12`) и `PowerShell 7.7.0` (`winget install Microsoft.PowerShell`).
- Защищённые файлы `For Codex start.txt` (SHA-256 `779BCD7F39A55F0836E425ADA1415516519CE32D63EA935D0A5935F2E35D798E`), `contracts/openapi.json` и `docs/design-preview/index.html` не изменялись.

## Созданные и изменённые файлы
- Корень репозитория: `package.json`, `package-lock.json`, `.gitignore`, `.env.example`, `THIRD_PARTY.md`, `README.md`.
- Скрипты: `scripts/bootstrap.ps1`, `scripts/dev.ps1`, `scripts/check.ps1`.
- Backend:
  - `backend/pyproject.toml` (конфигурация `pytest` с `markers`/`testpaths` и `ruff`)
  - `backend/requirements.in`, `backend/requirements.lock` (зафиксировано 45 Python-пакетов под Python 3.12 без БД-драйверов и ORM)
  - `backend/app/__init__.py`, `backend/app/config.py`, `backend/app/main.py`
  - `backend/tests/conftest.py`, `backend/tests/contracts/test_openapi_document.py`
- Frontend:
  - `frontend/package.json`, `frontend/package-lock.json`
  - `frontend/index.html`, `frontend/vite.config.ts`, `frontend/tsconfig.json`, `frontend/tsconfig.app.json`, `frontend/tsconfig.node.json`, `frontend/eslint.config.js`, `frontend/vitest.config.ts`, `frontend/playwright.config.ts`
  - `frontend/src/main.tsx`, `frontend/src/app/bootstrap.tsx`, `frontend/src/shared/api/schema.d.ts`
- Skeleton-каталоги (без реализации фич):
  - `frontend/src/features/{auth,branches,resources,maintenance,analytics,leaderboard,admin,reports}`, `frontend/src/shared/{ui,api,lib}`, `frontend/src/tests`
  - `backend/app/{api/routes,schemas,domain,services,repositories,storage,seed}`, `backend/tests/{storage,api,domain,seed,contracts}`
  - `data/media/.gitkeep`, `tests/e2e`, `tasks/reports`
- Статус задачи: `tasks/integration/INT-00.md` (`READY` → `IN_PROGRESS` → `IN_REVIEW`).
- Дополнительно `scripts/bootstrap.ps1` создал локальный игнорируемый `.env` из `.env.example` (без секретов) и рабочие окружения `backend/.venv`, `frontend/node_modules`.

## Реализованные критерии готовности
1. **Воспроизводимые окружения и lockfiles**: зафиксированы `backend/requirements.lock` (Python 3.12), корневой `package-lock.json` и `frontend/package-lock.json` (Node.js 24.22.0 / npm 11.19.1). Чистая установка через `pwsh -NoProfile -File .\scripts\bootstrap.ps1` проверена после удаления `backend/.venv`.
2. **Лицензии**: все зависимости в `backend/requirements.lock` и `frontend/package-lock.json` (проверено 45 Python-дистрибутивов и 397 уникальных записей лицензий в `frontend/node_modules`) имеют свободные лицензии (MIT, BSD-2/3-Clause, Apache-2.0, ISC, MPL-2.0, PSF/PSF-2.0, MIT-CMU, 0BSD, CC0/CC-BY-4.0, Unlicense); список задокументирован в `THIRD_PARTY.md`.
3. **OpenAPI и генерация типов**: `contracts/openapi.json` проверен `openapi-spec-validator` (OpenAPI 3.1.0), проверена уникальность `operationId` и разрешение всех `$ref`. Из контракта сгенерирован `frontend/src/shared/api/schema.d.ts`; скрипт `npm --prefix frontend run api:check` проверяет воспроизводимость во временный файл без перезаписи.
4. **Минимальный backend (`/api/v1/health`)**: FastAPI-приложение на loopback `127.0.0.1:8000` с `DEMO_MODE=true`, CORS для `http://127.0.0.1:5173`, корреляцией `X-Request-ID`, проверкой `Origin` на небезопасных методах (`POST/PUT/PATCH/DELETE`), обработчиками ошибок в формате схемы `Error` и публичным `GET /api/v1/health` (`{"status": "ok", "is_demo": true}`).
5. **Минимальный frontend**: страница `BootstrapApp` в `frontend/src/app/bootstrap.tsx` с корпоративной палитрой и демо-баннером из `docs/DESIGN_SYSTEM.md`, типизированным запросом к `/api/v1/health` (типы из `schema.d.ts`), отменой через `AbortController`, состояниями загрузки (скелетон без фиктивных цифр), ошибки (кнопка «Повторить проверку») и явной пустой заглушкой модулей без фальшивых данных.
6. **PowerShell 7 скрипты**: `scripts/bootstrap.ps1`, `scripts/dev.ps1`, `scripts/check.ps1`. Скрипт `dev.ps1` проверяет занятость портов `8000` и `5173`, до появления `backend/app/seed/__main__.py` запускается в режиме `health-only` без создания `data/demo-state.json`, проксирует `/api` на `127.0.0.1:8000` через Vite (`strictPort` на `127.0.0.1:5173`), и завершает дерево обоих процессов при `Ctrl+C`.
7. **Документация**: `README.md` чётко разделяет реализованный каркас `INT-00` и планируемые модули `BE-01..07`, `FE-01..04`, `INT-01..02`.

## Реальные команды проверки и результаты
Все проверки ниже выполнены после финальных правок кода:

1. Чистая установка окружения (после `Remove-Item -Recurse -Force backend\.venv`):
   - Команда: `pwsh -NoProfile -File .\scripts\bootstrap.ps1`
   - Результат: exit code `0`, `Инициализация окружения завершена успешно.` (`backend\.venv` создан на Python 3.12, 45 пакетов установлены `--no-deps -r backend\requirements.lock`, `npm ci` для root и `frontend` выполнены).
2. Единый прогон проверок:
   - Команда: `pwsh -NoProfile -File .\scripts\check.ps1`
   - `Ruff check backend`: `All checks passed!`
   - `Pytest suite` (`backend/tests/contracts/test_openapi_document.py`): `5 passed, 1 warning in 2.50s` (`test_openapi_document_is_valid_31_spec`, `test_openapi_operation_ids_and_refs_are_valid`, `test_health_endpoint_matches_contract`, `test_error_responses_match_contract_schema`, `test_openapi_runtime_docs_available`). Предупреждение: `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.`
   - `npm --prefix frontend run api:check`: exit code `0` (`openapi-typescript 7.13.0`, расхождений с `src/shared/api/schema.d.ts` нет).
   - `npm --prefix frontend run typecheck` (`tsc --noEmit`): exit code `0`.
   - `npm --prefix frontend run lint` (`eslint .`): exit code `0`.
   - `npm --prefix frontend run test -- --run` (`vitest --run`): exit code `0` (`No test files found, exiting with code 0` за счёт `passWithNoTests: true` — модульных тестов UI на этапе INT-00 нет).
   - `npm --prefix frontend run build` (`tsc -b && vite build`): exit code `0`, `29 modules transformed`, `dist/index.html 3.82 kB`, `dist/assets/index-uIuxQNMW.js 226.06 kB`, `built in 524ms`.
3. Проверка `scripts/dev.ps1`, портов, proxy и `Ctrl+C`:
   - Занятый порт (`127.0.0.1:8000`): `pwsh -NoProfile -File .\scripts\dev.ps1` вернул exit code `1` и сообщение `Порт 8000 уже занят другим процессом. Освободите порт 8000 и повторите запуск.`
   - Живой запуск + `Ctrl+C`: `GET http://127.0.0.1:8000/api/v1/health` → `{"status":"ok","is_demo":true}`; `GET http://127.0.0.1:5173/api/v1/health` (через Vite proxy) → `{"status":"ok","is_demo":true}`; `GET http://127.0.0.1:5173/` → `200`, содержит `Почта. Энергоконтроль`. После отправки `CTRL_C_EVENT` скрипт завершился с кодом `0`, оба порта `8000` и `5173` закрыты, файл `data/demo-state.json` не создавался.
4. Проверка `no-comments`: AST/tokenize проверка 5 `.py` файлов и построчная проверка `.gitignore`, `.env.example`, `.ps1`, `.ts`, `.js`, `.tsx` — `0` комментариев и docstrings.

## Ограничения и замечания для Codex
- Модульные тесты frontend (`Vitest`) и E2E-тесты (`Playwright`, `npm --prefix frontend run test:e2e`) на этапе `INT-00` не имеют тестовых сценариев (конфигурация и селекторы `tests/e2e` созданы, браузеры Playwright не устанавливались — установка доступна через `pwsh -File .\scripts\bootstrap.ps1 -WithBrowsers` при необходимости в `FE-01..04`/`INT-02`).
- В выводе `npm ci` для `frontend` зафиксированы предупреждения `npm warn install-scripts` (для `esbuild` и `msw` — сборка `vite build` работает штатно за счёт бинарного пакета `@esbuild/win32-x64`) и сообщение `npm audit` о `3 vulnerabilities (1 moderate, 2 critical)` в транзитивном дереве dev-зависимостей (требует оценки при обновлении версий).
- Репозиторий в папке `Postcode` не инициализирован как Git-репозиторий (`.git` отсутствует), поэтому `git status` не применим.
- Статус `tasks/BACKLOG.md` не изменялся согласно ограничению области правки `INT-00` («только `tasks/reports/INT-00.md` и собственный статус в этом задании»).


## Исправления по замечаниям R1–R5 и P2 (26.11.2026)

### Что исправлено
- **R1 (`scripts/dev.ps1`, `tests/scripts/test_dev_script.ps1`)**: добавлена обязательная ранняя валидация `Assert-LoopbackHost` и `Assert-ValidPorts` до проверки портов, seed и запуска дочерних процессов. Разрешены только loopback-адреса (`127.0.0.1`, `::1`, `localhost`). Недопустимые значения (`0.0.0.0`, `::`, `192.168.1.10`, `evil.example`, пустая строка) отклоняются исключением до вызова launcher. Добавлен regression-тест с подменённым `-StackStarter`, подтверждающий, что launcher не вызывается.
- **R2 (`scripts/dev.ps1`, `tests/scripts/test_dev_script.ps1`)**: команда запуска seed согласована с контрактом `BE-01`: `-m app.seed --seed 20261125 --as-of 2026-11-25T09:00:00Z`. Временным тестовым рабочим каталогом через `-SeedCommandRunner` проверено, что аргументы передаются полностью, а при наличии `data/demo-state.json` (в том числе повреждённого) или `data/demo-state.backup.json` seed не запускается. Production seed-заглушка не создавалась.
- **R3 (`frontend/package.json`, `tests/scripts/test_typecheck.ps1`)**: скрипт `typecheck` изменён на явную проверку обоих TypeScript-проектов: `tsc -p tsconfig.app.json --noEmit && tsc -p tsconfig.node.json --noEmit`. Добавлен regression-тест `tests/scripts/test_typecheck.ps1`: во временной изолированной копии в `$env:TEMP` проверяется включение `bootstrap.tsx` и `vite.config.ts` в `--listFiles` и обязательное падение `npm run typecheck` при временной ошибке типов.
- **R4 (`.env.example`, `backend/app/config.py`, `backend/app/main.py`, `backend/tests/conftest.py`, `backend/tests/contracts/test_bootstrap_config.py`)**:
  - Убран статический fallback на module-level `settings` внутри `create_app`: `create_app(custom_settings: Settings | None = None)` сохраняет совместимость вызова без аргументов (`build_settings()` перечитывает текущие переменные окружения) и принимает явный `Settings` для изоляции, сохраняя экземпляр в `application.state.settings`.
  - В `Settings.resolve_storage_paths` пути `state_file` и `media_dir` автоматически выводятся из `data_dir`, а при заданном `TEST_DATA_DIR` все три пути (`data_dir`, `state_file`, `media_dir`) принудительно размещаются внутри `test_data_dir`. Из `.env.example` удалены жёсткие `STATE_FILE` и `MEDIA_DIR`.
  - В `backend/tests/conftest.py` удалена прямая мутация `os.environ` для `DEMO_MODE`: все переменные тестовой среды (`TEST_DATA_DIR`, `DATA_DIR`, `STATE_FILE`, `MEDIA_DIR`, `DEMO_MODE`) устанавливаются через `monkeypatch.setenv` и передаются через явный `Settings(_env_file=None, ...)` в `create_app`.
  - Добавлены тесты `backend/tests/contracts/test_bootstrap_config.py`, включая запуск двух изолированных приложений с разными `tmp_path` и `demo_mode`/`frontend_origin` без записи в реальный каталог `data/`.
- **R5 (`frontend/package.json`, `frontend/package-lock.json`, `frontend/vitest.config.ts`, `frontend/src/tests/setup.ts`, `frontend/src/tests/bootstrap.test.tsx`, `THIRD_PARTY.md`)**:
  - `vitest` обновлён до `5.1.2` (совместимое дерево без уязвимых `tinypool`/`@vitest/mocker` с `GHSA-85c8-ppgw-ccpr`, `GHSA-5gmw-xhrv-c9v3`, `GHSA-82fw-gwwq-j7x9`, `GHSA-qxg6-89mg-rqv8`).
  - В `frontend/vitest.config.ts` удалён `passWithNoTests: true` и подключён `setupFiles: ["./src/tests/setup.ts"]`.
  - Добавлен regression-тест `frontend/src/tests/bootstrap.test.tsx` (через `msw/node`): проверяет переход `loading -> ready` и сценарий ошибки `503 -> Повторить проверку -> ready`.
- **P2 (`scripts/bootstrap.ps1`, `package.json`, `frontend/package.json`, `frontend/vite.config.ts`, `scripts/dev.ps1`, `README.md`)**:
  - В `scripts/bootstrap.ps1` и манифестах зафиксирована политика `Node.js 24.x` (`engines.node: ">=24 <25"`).
  - В `scripts/dev.ps1` и `frontend/vite.config.ts` синхронизированы `BindHost`, `BackendPort` и `FrontendPort` через `BACKEND_HOST`, `BACKEND_PORT`, `FRONTEND_ORIGIN`, `VITE_BACKEND_TARGET`, `VITE_FRONTEND_HOST`, `VITE_FRONTEND_PORT`.

### Повторные проверки после исправлений R1–R5
Все команды выполнены из корня проекта после финальных правок:

1. `pwsh -NoProfile -File .\scripts\bootstrap.ps1` — exit code `0`, `Инициализация окружения завершена успешно.`, `found 0 vulnerabilities` (`added 396 packages, and audited 403 packages`).
2. `pwsh -NoProfile -File .\scripts\check.ps1` — exit code `0`, все 9 шагов пройдены:
   - `Ruff check backend`: `All checks passed!`
   - `Pytest suite` (`pytest -c backend\pyproject.toml backend\tests -q`): `9 passed, 1 warning in 2.03s` (5 контрактных OpenAPI/health тестов + 4 теста `test_bootstrap_config.py`).
   - `PowerShell dev.ps1 regression tests` (`tests/scripts/test_dev_script.ps1`): `Все regression-проверки scripts/dev.ps1 пройдены.`
   - `Frontend OpenAPI types check` (`npm --prefix frontend run api:check`): exit code `0`.
   - `Frontend TypeScript check` (`npm --prefix frontend run typecheck`): exit code `0` (`tsconfig.app.json` + `tsconfig.node.json`).
   - `Frontend TypeScript regression check` (`tests/scripts/test_typecheck.ps1`): `Regression-проверка typecheck (R3) пройдена успешно.`
   - `Frontend ESLint` (`npm --prefix frontend run lint`): exit code `0`.
   - `Frontend Vitest` (`npm --prefix frontend run test -- --run`, Vitest `5.1.2`): `Test Files 1 passed (1)`, `Tests 2 passed (2)` (`src/tests/bootstrap.test.tsx`).
   - `Frontend Vite build` (`npm --prefix frontend run build`): exit code `0`, `29 modules transformed`, `built in 515ms`.
3. `npm --prefix frontend audit --json` — exit code `0`, `vulnerabilities.total = 0` (`info: 0, low: 0, moderate: 0, high: 0, critical: 0`).
4. Проверка лицензий `frontend/node_modules`: `380` уникальных записей лицензий, нестандартных/несвободных лицензий не обнаружено (`[]`).
5. Живой запуск `scripts/dev.ps1` + занятый порт + `CTRL_C_EVENT`:
   - Занятый порт `8000`: exit code `1`, сообщение `Порт 8000 уже занят другим процессом...`.
   - Живой запуск: `GET http://127.0.0.1:8000/api/v1/health` → `{"status":"ok","is_demo":true}`; Vite proxy `GET http://127.0.0.1:5173/api/v1/health` → `{"status":"ok","is_demo":true}`; `GET http://127.0.0.1:5173/` → `200`; `data/demo-state.json` отсутствует (`False`); при `CTRL_C_EVENT` выход `0` и закрытие портов `8000` и `5173`.
6. Проверка `no-comments`: проверено `6` Python-файлов (`AST/tokenize`) и `15` не-Python файлов — `0` комментариев и docstrings.

### Обновлённые/добавленные файлы (дополнительно к списку выше)
- Добавлены: `backend/tests/contracts/test_bootstrap_config.py`, `frontend/src/tests/setup.ts`, `frontend/src/tests/bootstrap.test.tsx`, `tests/scripts/test_dev_script.ps1`, `tests/scripts/test_typecheck.ps1`.
- Обновлены: `.env.example`, `package.json`, `package-lock.json`, `README.md`, `THIRD_PARTY.md`, `scripts/bootstrap.ps1`, `scripts/dev.ps1`, `scripts/check.ps1`, `backend/app/config.py`, `backend/app/main.py`, `backend/tests/conftest.py`, `frontend/package.json`, `frontend/package-lock.json`, `frontend/vite.config.ts`, `frontend/vitest.config.ts`, `tasks/integration/INT-00.md`, `tasks/reports/INT-00.md`.
- Локальный `.env` синхронизирован из `.env.example`.

### Оставшиеся ограничения
- E2E-тесты Playwright (`test:e2e`) и браузеры Playwright относятся к `INT-02` и на этапе `INT-00` не запускались.
- Папка проекта по-прежнему не содержит `.git`, а `tasks/BACKLOG.md` не изменялся согласно области правки `INT-00`.
