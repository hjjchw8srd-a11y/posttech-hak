# Почта. Энергоконтроль

Демонстрационное веб-приложение для учёта энергоресурсов, контроля эксплуатации и анализа энергоэффективности отделений почтовой связи (PostCode Challenge 2.0).

## Единый набор данных

Приложение использует `data/synthetic/data.zip` как источник 2 000 синтетических отделений, приборов, показаний и тарифов. Backend хранит архив, опубликованные прогнозы, демодоступ и сессии в одном JSON-снимке. Реестр, история показаний, аналитика, оба тепловых рейтинга и CSV-выгрузка используют этот источник.

Данные архива доступны только для чтения. Отсутствующие поля паспортов показаны как пропуски. Журнал обслуживания и показатели без источника недоступны. Тепло использует сохранённые модели LightGBM. Другие ресурсы остаются в общем контракте со статусом отсутствия модели.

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

Команда подготавливает единый снимок `.app-data/demo-state.json`, проверяет опубликованный пакет прогнозов и запускает Backend и Frontend. Нажатие `Ctrl+C` останавливает оба процесса. Для подготовки без запуска добавьте `-PrepareOnly`. Для отдельного снимка укажите `-DataDir <папка>`.

- Frontend: http://127.0.0.1:5173
- Healthcheck: http://127.0.0.1:8000/api/v1/health
- Swagger UI: http://127.0.0.1:8000/docs
- OpenAPI JSON: http://127.0.0.1:8000/openapi.json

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
