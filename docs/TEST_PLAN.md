# Тест-план

Команды ниже — обязательства будущей реализации, сейчас не существуют и не запускались. INT-00 создаёт script contracts и test dirs. Из корня: backend/.venv/Scripts/python.exe -m pytest backend/tests -q; backend/.venv/Scripts/python.exe -m ruff check backend; npm --prefix frontend run typecheck; npm --prefix frontend run lint; npm --prefix frontend run test -- --run; npm --prefix frontend run build. В PowerShell: & .\backend\.venv\Scripts\python.exe … .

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

Playwright: pwsh -File .\scripts\dev.ps1 в отдельном terminal; npm --prefix frontend run test:e2e — script с config tests/e2e, baseURL127.0.0.1:5173, test data только temp snapshot (TEST_DATA_DIR), без demo reset. Chrome/Chromium, Firefox, Edge; Яндекс — ручной smoke установленного браузера, не заявлять unsupported project browser как проверенный. Desktop1440, tablet768, mobile360; zoom125/150, клавиатура, контраст. Скриншоты ключевых страниц tasks/reports/assets.

Gate: все P0 задачи DONE после review; реальные расчёты и persist restart; API ошибки/403/404/412; нет БД/remote calls/LLM dependency; npm build; одна команда локального старта. Дефекты P0 блокируют demo. Production security, нагрузка multi-host и инфраструктура не входят. Coverage процент не заменяет проверку инвариантов.
