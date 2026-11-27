# Review BE-04
Решение Codex: CHANGES_REQUESTED. Production-код не менялся.

## R1 [P1] Архивный справочник исключает реальные расходы из истории
backend/app/domain/calculations.py: resolve_resource_type и build_consumption_report фильтруют resource_types по archived_at is None. Архивация справочника должна запрещать новые ссылки, но сохранять чтение истории (DATA_MODEL/BE-03). Поэтому факт архивации ресурса сегодня не может удалять его потребление/стоимость за прошлый месяц.

Воспроизведение на immutable копии seed, без изменения рабочего JSON: report October2026 для первой branch до архивации electricity содержит electricity7980.00,heat33600.00,water4320.00,total45900.00. Меняется только resource_type.archived_at: electricity строка исчезает, total становится37920.00 и выглядит полным. Показания, meters и tariffs неизменны. Явный resource_id архивного типа также даёт404 вместо чтения исторического ресурса.

Исправить historical resource resolution/aggregation: типы ресурсов с данными соответствующего периода сохраняются в расчётах независимо от текущего архивного статуса справочника. Не менять запрет новых operational ссылок/списки активного выбора. В пределах BE-04 проверить аналогичные historical filters для выведенных/архивированных приборов, чтобы сохранённая история не пропадала из-за текущего статуса. Правила аннулирования ошибочных readings/tariffs не смешивать с архивацией справочника: исправление не означает считать любые удалённые показания действующими.

Regression: до/после архивации resource type одинаковые historical quantity/cost/total/coverage; запрос конкретного архивного ресурса работает в разрешённом scope; чужой branch по-прежнему404; новые ссылки на архивный тип запрещены как раньше. Воспроизвести и исправить в domain tests и нужных API/service tests. API-контракт/backend composition/locks/frontend не менять.

## Независимые проверки
14 целевых domain+API tests прошли (42.26s,1 предупреждение Starlette/httpx). Использован bundled Python3.12 с site.addsitedir текущего venv и отдельным basetemp. Ruff check backend —All checks passed. Просмотрен pure calculations и целевые persistence/resource service правила. Дополнительный probe воспроизвёл R1. Полный67tests/check/OpenAPI parity повторно не выполнялись и не приписываются Codex.

После исправления R1 обновить tasks/reports/BE-04.md, целевые тесты и Ruff, IN_REVIEW и остановка. Зависимые задачи не начинать. BE-06 независима, её состояние не меняется.
