# Отчёт о выполнении INT-01 — Композиция модулей и реальная интеграция

- Статус: IN_REVIEW
- Исполнитель: Google Antigravity

## Исправления по повторному ревью (INT-01_REREVIEW_2)

- **R1 и R3**: приняты Tech Lead (`INT-01_REREVIEW` / `INT-01_REREVIEW_2`), без изменений после принятия.
- **R2 (`backend/tests/contracts/test_runtime_parity.py`)**:
  - **Двусторонние числовые границы request**: в `_compare_constraints` при `is_request=True` и заданном в `contracts/openapi.json` ограничении `minimum` или `maximum` проверяется точная эквивалентность (`runtime_min != spec_min`, `runtime_max != spec_max`), отлавливая как ослабление, так и сужение диапазона (при `is_request=False` сохранена направленная проверка совместимости).
  - **Удаление глобального пропуска `maxLength=2000`**: ветка `if spec_max_len != 2000` удалена полностью. Вместо неё введены точные списки конкретных маршрутов и полей `(method_upper, path, field_name)`:
    - `CUSTOM_VALIDATED_REQUEST_MAX_LENGTH_FIELDS` (48 полей request DTO, где ограничения длины проверяются через Pydantic `BeforeValidator` без публикации `maxLength` в runtime OpenAPI);
    - `RESPONSE_OMITTED_MAX_LENGTH_FIELDS` (147 полей строковых DTO ответов, где `contracts/openapi.json` задаёт `maxLength: 2000`, а Pydantic response DTO сериализуют `str` без дублирования `Field(max_length=2000)`).
    - Для публикуемых в runtime `maxLength: 2000` (`sort`, `ImportErrorDTO.field`/`code`/`message`) и для любых незарегистрированных полей (включая прямые вызовы `_compare_schemas` для request/response) отсутствие `maxLength` теперь отклоняется.
  - **Regression- и поведенческие тесты**:
    - В `test_runtime_openapi_parity_detects_incompatible_schema_mutations` добавлены отдельные негативные проверки: сужение `GET /api/v1/branches` `limit` `minimum` (`1 -> 2`), сужение `limit` `maximum` (`100 -> 99`), удаление `maxLength=2000` у query-параметра `sort`, удаление `maxLength=2000` у `ImportErrorDTO.message` и прямые вызовы `_compare_schemas` без `maxLength=2000` (и для `is_request=True`, и для `is_request=False`).
    - В `test_integrated_runtime_seed_auth_contracts_headers_and_restart_persistence` добавлены runtime-проверки `422` для custom-validated строковых полей: `POST /api/v1/branches` с `address` длиной 2001, `timezone="Invalid/Timezone"` / `open="09:000"`, `POST /api/v1/equipment` с `name` длиной 201 (`TrimmedName`) и `POST /api/v1/tasks` с `title` длиной 2001 (`TitleStr`).

## Изменённые файлы по задаче

- `backend/app/api/composition.py`
- `backend/app/main.py`
- `backend/app/api/routes/maintenance.py` (точечно `read_notification`: `payload: EmptyDTO` по разрешению R3)
- `frontend/src/app/router.tsx`
- `frontend/src/app/bootstrap.tsx`
- `frontend/src/main.tsx`
- `README.md`
- `backend/tests/contracts/test_runtime_parity.py`
- `backend/tests/api/test_exports.py` (точечно по разрешению R1)
- `backend/tests/api/test_maintenance.py` (точечно `json={}` на `notifications/{id}/read` по разрешению R3)
- `tasks/integration/INT-01.md` (статус `IN_REVIEW`)
- `tasks/reports/INT-01.md`

## Применённые skills

- `api-integration`, `testing`, `no-comments`.

## Результаты реальных проверок (после финальных правок R2)

1. Проверка `no-comments` (`ast` / `tokenize.COMMENT` по `backend/tests/contracts/test_runtime_parity.py`):
   Результат: `NO_COMMENTS_VIOLATIONS: []` (exit code 0).
2. Целевой прогон `pytest` + `ruff` (`backend\tests\contracts\test_runtime_parity.py backend\tests\api\test_maintenance.py -q` и `ruff check backend`):
   `7 passed, 1 warning in 19.73s`, `All checks passed!` (exit code 0).
3. Полный прогон `pwsh -NoProfile -File .\scripts\check.ps1` (exit code 0):
   - `Ruff check backend`: `All checks passed!`
   - `Pytest suite`: `93 passed, 1 warning in 120.04s (0:02:00)`
   - `PowerShell dev.ps1 regression tests`: `Все regression-проверки scripts/dev.ps1 пройдены.`
   - `Frontend OpenAPI types check` (`api:check`): exit code 0 (`schema.d.ts` без diff)
   - `Frontend TypeScript check` (`typecheck`): exit code 0
   - `Frontend TypeScript regression check` (`test_typecheck.ps1`): `Regression-проверка typecheck (R3) пройдена успешно.`
   - `Frontend ESLint` (`lint`): exit code 0
   - `Frontend Vitest`: `Test Files 11 passed (11)`, `Tests 44 passed (44)`
   - `Frontend Vite build`: `✓ 752 modules transformed.`, `✓ built in 2.21s`
   - Итог: `Все проверки check.ps1 выполнены успешно.`

## Ограничения

- `INT-02` не начинался; `contracts/openapi.json`, lockfiles и дизайн-файлы не изменялись.
