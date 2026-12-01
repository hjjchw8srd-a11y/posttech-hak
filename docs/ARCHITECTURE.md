# Архитектура и стек — решение Tech Lead

## Стек
Frontend: React 19, TypeScript 5, Vite, Tailwind CSS 4, shadcn/ui (только нужные компоненты), TanStack Query 5, React Router 7 в library mode, Recharts. Backend: Python 3.12, FastAPI с Pydantic 2, Uvicorn, stdlib Decimal/JSON, portalocker (межпроцессный lock), openpyxl для XLSX, python-multipart, Pillow для безопасной обработки фотографий. Без Pandas/NumPy до необходимости. Проверки: Pytest/httpx/Ruff, Vitest/Testing Library, Playwright, openapi-typescript, MSW только в тестах.

Node.js 24, npm; Python venv/pip. Точные совместимые patch-версии и лицензии фиксирует INT-00 в package-lock.json и backend/requirements.lock; требования выбираются под Python 3.12, не устанавливаются произвольно latest на каждом запуске. Все зависимости свободных лицензий, отчёт THIRD_PARTY.md, шрифты локальные. Основания: https://vite.dev/guide/ (Node 20.19+/22.12+); https://fastapi.tiangolo.com/how-to/migrate-from-pydantic-v1-to-pydantic-v2/ (Pydantic 2). Версии major — решение проекта, не заявление о последних релизах.

## Структура, которую создаёт Antigravity
- frontend/src/app: router, providers, shell; features/{auth,branches,resources,maintenance,analytics,leaderboard,admin,reports}; shared/{ui,api,lib}; tests.
- backend/app/{api,schemas,domain,services,repositories,storage,seed}; api/routes по модулям, domain без FastAPI/Pydantic transport; schemas — DTO; tests/{storage,api,domain,seed,contracts}.
- contracts/openapi.json — нормативный HTTP-контракт приложения. `frontend/src/shared/api/schema.d.ts` генерируется из него через `npm --prefix frontend run api:generate` и проверяется через `npm --prefix frontend run api:check`.
- scripts/{bootstrap.ps1,dev.ps1,check.ps1}; data/demo-state.json; data/media; tests/e2e; tasks/reports. Данные, .venv, node_modules, uploads, артефакты тестов и локальные env исключаются из Git.

## Границы
Frontend → REST /api/v1 → Service Layer → UnitOfWork/Repository protocols → JsonUnitOfWork → один snapshot JSON. DTO преобразуются в domain; бизнес-логика не открывает файлы. Python services синхронные, FastAPI sync handlers в threadpool; filesystem lock не блокирует event loop. Без микросервисов, очередей, WebSocket и внешней LLM.

Repository: get/list/add/update/archive; UnitOfWork: read_snapshot(), transaction(expected_revision), commit(). Фильтры доступа передаются как обязательный Scope, не как опциональный произвольный predicate клиента. Весь use case, audit и related rows фиксируются одной транзакцией. Сводки вычисляются по одному immutable snapshot; cache key включает revision + scope + filters + methodology_version. В MVP достаточно без persistent cache.

Frontend Query keys: [user_id, scope_revision, resource, filters]; после login/logout очищается весь cache; после мутации invalidation списков, карточки, аналитики и рейтинга. URL хранит фильтры, локальное состояние — только формы. Смена региона сбрасывает город; отменять устаревшие запросы, не хранить второй серверный state. Суммы и ranks приходят с backend; UI форматирует, не пересчитывает. Lazy load графиков/импорта. Правила React применять к SPA, SSR/Next.js здесь не используется.

## Локальная эксплуатация
`scripts/bootstrap.ps1` проверяет runtime, создаёт `backend/.venv` и устанавливает зависимости из lock-файлов; `scripts/dev.ps1` запускает backend и frontend одной командой (Ctrl+C завершает оба процесса); `scripts/check.ps1` запускает единый набор проверок приложения. Требуется PowerShell 7 (`pwsh`), Python 3.12 и Node.js 24. Backend `127.0.0.1:8000`, frontend `127.0.0.1:5173` (`strictPort`), Vite proxy `/api` к backend, `/docs` и `/openapi.json` на backend. Единственный worker, без auto-reload во время concurrency/crash тестов. CORS только точный локальный origin, cookies same-origin через proxy. Secrets не в репозитории. После bootstrap запуск: `pwsh -File .\scripts\dev.ps1`.

Напоминания без daemon/cron: calculate on list/dashboard от server_now; materialize notification при чтении атомарным upsert по (task_id,occurrence_date,kind,recipient_id), только authorized recipients; повторное чтение не дублирует. Просрочено = due_at < now и status не completed/cancelled. Повторяющаяся работа после завершения порождает ровно одно следующее вхождение.

Сервер принимает логин и пароль через `POST /auth/session`. В записи пользователя хранится Argon2id-хеш с индивидуальной солью. Сервер хранит SHA-256 случайного 256-битного токена сессии, идентификатор пользователя и срок действия. Cookie использует `HttpOnly`, `SameSite=Strict`, `Path=/` и `Secure` при HTTPS. Сессия действует 8 часов. При выходе или смене пароля прежняя сессия отзывается. Сервер проверяет Origin всех мутаций. [Параметры Argon2id](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)

Фото: до 5 JPEG/PNG на объект, 5 MB/файл, ≤20 MP; декодировать, удалить EXIF, перекодировать JPEG, UUID filename, никакого клиентского пути. Media отдаются только через scoped endpoint, нет публичного static mount. Upload файлов атомарно до ссылки в snapshot; при ошибке JSON остаются только удаляемые orphan файлы. Сборка мусора лишь явно, не при старте.

## Общие интерфейсы для независимых backend задач
BE-01 создаёт domain/reporting.py вместе с ReadSnapshot и AccessScope value objects. ReportingService.build(dataset, query, scope, snapshot) -> ReportTable; dataset=consumption|leaderboard; ReportQuery содержит month,resource_id,level,region_id,settlement_id,cohort_branch_id,metric,direction,q,sort (все необязательные кроме month; service валидирует сочетания по API). ReportTable: columns:list[ReportColumn(key,label,kind:text|decimal|integer|boolean)], rows:list[dict[str,str|int|bool|None]], source_revision:int, metadata:dict[str,str|int|bool|None]. Отсутствующие поля query = None, не неявные defaults. BE-05 только потребляет этот protocol, BE-07 реализует; внедрение INT-01. Все выходные значения Decimal уже сериализованы строкой. Scope revision frontend = user.version, при изменении прав сервер отзывает сессии.
