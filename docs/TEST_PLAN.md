# Тест-план

Подготовка окружения приложения: `pwsh -File .\scripts\bootstrap.ps1 -WithBrowsers`. Единая проверка приложения: `pwsh -File .\scripts\check.ps1`. Отдельные команды из корня: `& .\backend\.venv\Scripts\python.exe -m ruff check backend`; `& .\backend\.venv\Scripts\python.exe -m pytest -c backend\pyproject.toml backend\tests -q`; `pwsh -NoProfile -File .\tests\scripts\test_dev_script.ps1`; `npm --prefix frontend run api:check`; `npm --prefix frontend run typecheck`; `pwsh -NoProfile -File .\tests\scripts\test_typecheck.ps1`; `npm --prefix frontend run lint`; `npm --prefix frontend run test -- --run`; `npm --prefix frontend run build`.

| Проверка | Критические случаи | Владелец |
|---|---|---|
| Storage | crash, corruption, stale version, concurrent writers, idempotency | BE-01 |
| RBAC | 5 roles × scope, чужой UUID/photo/export/preview, count leak, Origin | BE-02/INT-02 |
| Domain | примеры CALCULATIONS; tariff gap/boundary; reset/replacement; zero/null | BE-03 |
| Ranking | 3 geography, same city name, ties, missing, group<5, history null, attention | BE-05 |
| Import | preview без business write, atomic commit, duplicate, stale, file limits | BE-04 |
| UI | loading/empty/error, focus/Escape, no stale response/cache leak | FE-01…04 |
| Contract | OpenAPI parse/validate, operationIds unique, generated types no diff, backend parity | INT-01/02 |
| E2E | login→branch→reading→analytics; dynamic field; task complete; rank/export | INT-02 |
| Seed | repeatability, FK, expected anomaly,64 objects/12 months | BE-01/05 |

Для concurrency запускать два writer process в temp dir, assert оба результата либо serialization либо412, никогда lost update. Ошибка fsync/replace не оставляет полфайла. Проверять idempotent replay после commit до network response. По RBAC проверять содержимое ответов, не только status.

Playwright: при остановленном dev-стеке (свободные порты `8000` и `5173`) запустить `npm --prefix frontend run test:e2e` (конфиг `frontend/playwright.config.ts`, тесты `tests/e2e`, baseURL `http://127.0.0.1:5173`, `tests/e2e/support/stack.ts` сам поднимает изолированный стек на временном снимке `TEST_DATA_DIR`, без изменения штатного `data/demo-state.json`). Chrome/Chromium; Desktop 1440, tablet 768, mobile 360; zoom 125/150, клавиатура, контраст. Локальные скриншоты ключевых страниц сохраняются в `tasks/reports/assets` (игнорируются в Git).

Gate: все P0 задачи DONE после review; реальные расчёты и persist restart; API ошибки/403/404/412; нет БД/remote calls/LLM dependency; npm build; одна команда локального старта. Дефекты P0 блокируют demo. Production security, нагрузка multi-host и инфраструктура не входят. Coverage процент не заменяет проверку инвариантов.
