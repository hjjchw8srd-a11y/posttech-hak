# Почта. Энергоконтроль

Демонстрационное веб-приложение для учёта энергоресурсов, контроля эксплуатации и анализа энергоэффективности отделений почтовой связи (PostCode Challenge 2.0).

## Текущий статус (этап INT-01)

### Реализовано и интегрировано
- **Backend (`backend/`)**: FastAPI + единая композиция (`backend/app/api/composition.py`, `backend/app/main.py`) со всеми маршрутами `/api/v1`, JSON UnitOfWork и атомарным сохранением в `data/demo-state.json`, демонстрационным входом и cookie-сессиями (`BE-02`), реестром отделений, справочниками, пользовательскими полями и фото (`BE-03`), приборами, показаниями, тарифами и посещаемостью (`BE-04`), импортом/экспортом CSV/XLSX (`BE-05`), эксплуатационными работами и уведомлениями (`BE-06`), аналитикой, рекомендациями, рейтингом трёх уровней и `AnalyticsReportingService` (`BE-07`).
- **Frontend (`frontend/`)**: React + Vite + TanStack Query + React Router (`frontend/src/main.tsx`, `frontend/src/app/bootstrap.tsx`, `frontend/src/app/router.tsx`) с демонстрационным входом, оболочкой с учётом ролей, уведомлениями, реестром и карточкой отделения, показаниями и импортом, эксплуатацией, аналитикой, рейтингом, экспортами и администрированием — подключено к реальному REST API без клиентских mocks.
- **Скрипты (`scripts/`)**: `bootstrap.ps1`, `dev.ps1` и `check.ps1` для установки, единого локального запуска с первичной генерацией `data/demo-state.json` (если отсутствуют main и backup снимки) и полной проверки.

### Следующий этап
- `INT-02`: финальная браузерная E2E-приёмка (Playwright) и проверка критериев демонстрационной готовности.

### Осознанные ограничения
- Базы данных (PostgreSQL, SQLite и др.), ORM, Docker, VPS, интеграция с 1С и внешние LLM/облачные сервисы не подключены и не используются.
- Все данные являются синтетическими и демонстрационными; сервис работает только локально (`127.0.0.1` / `localhost`, `DEMO_MODE=true`).

## Требования к окружению (Windows)
- PowerShell 7 (`pwsh`)
- Python 3.12 (`py -3.12`)
- Node.js 24.x (`>=24 <25`) и npm

## Установка зависимостей (один раз)

```powershell
pwsh -File .\scripts\bootstrap.ps1
```

При необходимости последующего запуска E2E-тестов с браузером Chromium:

```powershell
pwsh -File .\scripts\bootstrap.ps1 -WithBrowsers
```

## Локальный запуск (одной командой)

```powershell
pwsh -File .\scripts\dev.ps1
```

Команда проверяет доступность портов `8000` и `5173`, при отсутствии `data/demo-state.json` и `data/demo-state.backup.json` выполняет первичную генерацию снимка через `python -m app.seed --seed 20261125 --as-of 2026-11-25T09:00:00Z`, запускает backend (`http://127.0.0.1:8000`, 1 worker) и frontend (`http://127.0.0.1:5173`, прокси `/api` -> backend). Нажатие `Ctrl+C` останавливает оба процесса.

- Frontend: http://127.0.0.1:5173
- Healthcheck: http://127.0.0.1:8000/api/v1/health
- Swagger UI: http://127.0.0.1:8000/docs
- OpenAPI JSON: http://127.0.0.1:8000/openapi.json

Для принудительного сброса демонстрационных данных вручную (при остановленном сервере):

```powershell
$env:PYTHONPATH = "backend"
.\backend\.venv\Scripts\python.exe -m app.seed --reset-demo --confirm
```

## Проверки

Единый запуск всех проверок:

```powershell
pwsh -File .\scripts\check.ps1
```

Отдельные команды из корня проекта:

```powershell
& .\backend\.venv\Scripts\python.exe -m ruff check backend
& .\backend\.venv\Scripts\python.exe -m pytest -c backend\pyproject.toml backend\tests -q
& .\backend\.venv\Scripts\python.exe -m pytest backend/tests/contracts/test_runtime_parity.py -q
npm --prefix frontend run api:check
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run test -- --run
npm --prefix frontend run build
```

Полный перечень лицензий зависимостей приведён в [THIRD_PARTY.md](THIRD_PARTY.md).
