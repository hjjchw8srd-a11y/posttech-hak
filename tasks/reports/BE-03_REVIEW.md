# Review BE-03 — 26.11.2026
Решение Codex: CHANGES_REQUESTED. Один воспроизведённый дефект исторических границ периода. Код не исправлялся, working JSON не менялся; probe использовал временный seed.

## C1 [P1] Часовой пояс изменяется после появления истории показаний
backend/app/services/branches.py, метод update_branch: dimension_changed сравнивает area/hours/type/heating/settlement, но не timezone; затем candidate принимает payload.timezone.

Воспроизведение через настоящий router на test app: у первого seed branch39 readings; admin PATCH /api/v1/branches/{id} с If-Match и {"timezone":"Asia/Vladivostok"} →200, timezone сохранён. Readings при этом остались на московских границах. По CALCULATIONS период начинается в локальную полночь branch: изменение UTC+3→UTC+10 сдвигает все месячные границы на7 часов и делает ранее полные интервалы неполными/несопоставимыми. Отдельной effective-dated истории timezone нет.

Уточнение Tech Lead: timezone не была явно включена в прежний перечень замороженных размерностей; это пробел перечня, но для корректных временных расчётов она также должна быть неизменна после появления показаний. Это не запрос на новую архитектуру/миграцию истории.

Исправить только BE-03: включить фактическую смену timezone в historical dimension guard с409 HISTORICAL_DIMENSION_LOCKED, не блокировать повтор того же значения. До появления readings timezone можно изменить после существующей валидации. Не переносить/не переписывать timestamps истории.

Regression: existing readings + другая timezone→409, bytes/revision/audit/version без изменений; та же timezone→обычный допустимый PATCH; новая branch без readings→смена разрешена. Тесты через API с If-Match и scope. Обновить отчёт tasks/reports/BE-03.md, вернуть IN_REVIEW, остановиться. main/config/frontend/contracts/locks не менять.

## Независимые проверки Codex
11 целевых tests registry/custom_fields/media прошли без исключений,29.46s; bundled Python3.12 с текущими dependencies, отдельный basetemp. Ruff check backend: All checks passed. Просмотрены DTO/services/routes для branches/custom fields/users/catalogs/media и scope/idempotency/photo границы. Полный53pytest/check и58operation parity в этом review не повторялись и не обозначаются независимыми pass; это результаты исполнителя. Git-истории нет.

Локальное расширение tx_scope при создании новой branch с custom_values в разрешённом регионе допустимо в данной операции: оно не расширяет сохранённые права пользователя. Это не блокирующее замечание. Интеграционный router остаётся INT-01.
