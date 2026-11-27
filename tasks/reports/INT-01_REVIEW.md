# INT-01 — Code Review Codex, 26.11.2026

Решение: CHANGES_REQUESTED. Production-код не изменялся. INT-02 остаётся BLOCKED.

## R1 — Исправить настройку export-test helper (P2)

Подтверждено: backend/tests/api/test_exports.py:253 ожидает 503 REPORTING_UNAVAILABLE, получает 200. create_app теперь правильно подключает AnalyticsReportingService, но build_exports_test_app присваивает reporting_service только при ненулевом аргументе. В сценарии reporting_service=None необходимо явно присвоить app.state.reporting_service = None. Не отключать production wiring и не менять ожидаемый статус на 200.

Tech Lead разрешает точечное расширение INT-01 на backend/tests/api/test_exports.py: только безусловное присваивание переданного reporting_service в build_exports_test_app вместо условного if. Остальная логика файла и реализация BE-05 не передаются во владение. Это разрешение входит в текущий review и не требует дополнительного согласования владельца для данной тестовой правки.

## R2 — Недостаточная проверка OpenAPI schema parity (P2)

backend/tests/contracts/test_runtime_parity.py:test_runtime_openapi_matches_normative_contract проверяет paths/methods, operationId, имена/required параметров (с исключением If-Match) и наличие успешных status codes. Она не проверяет requestBody, schemas параметров, response content schemas/media types, response headers и контракт ошибок. Например, изменение типа поля JSON requestBody или response в runtime этот тест не обнаружит. Сквозной smoke проверяет несколько фактических payload по нормативной схеме, но не покрывает всё API и входные схемы. Поэтому критерий задания «runtime contract matches approved spec по operation/schema semantics» пока не подтверждён.

Требуется расширить parity в разрешённом test_runtime_parity.py: разрешать $ref отдельно в каждом документе и проверять семантику входов/выходов (типы, required, nullability, enum, ограничения и media types), а также обязательные contract headers/error envelopes. Учитывать эквивалентные JSON Schema формы и различия имён компонентов/описаний; простое побайтовое равенство схем не требуется. Явно обосновать исключение If-Match или покрыть его контрактное поведение 428/422/412; не пропускать несовместимости молча. Добавить проверку, что намеренное несовместимое изменение схемы действительно обнаруживается. Найденные feature-несовместимости передать Tech Lead, не менять normative contract или чужие modules.

## Независимые проверки

- contracts/test_runtime_parity.py + api/test_exports.py: 4 passed, 1 failed, 1 warning in 7.11s. Оба новых integration-теста прошли, падение — R1.
- ruff check backend: All checks passed.
- frontend typecheck и lint --max-warnings=0: exit 0.
- Дополнительная сверка успешных response media types и top-level required полей не выявила расхождений; это не заменяет вложенную schema parity.
- Backend тесты запускались bundled Python 3.12 с зависимостями backend/.venv через site.addsitedir из-за sandbox. Полный backend suite независимо не повторялся; результат 91 passed/1 failed — отчёт исполнителя.

После R1/R2: выполнить scripts/check.ps1 полностью до exit 0, обновить tasks/reports/INT-01.md, остановиться на IN_REVIEW. БД/Docker/субагенты/push и INT-02 не разрешены.

Frontend Vitest: npm --prefix frontend run test -- --run --configLoader runner --maxWorkers 1: 11 файлов, 44 passed, exit 0. configLoader runner применён из-за sandbox-ограничений esbuild; конфигурации не менялись.
