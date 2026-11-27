# Review BE-06
Решение Codex: CHANGES_REQUESTED. Код и рабочие данные не изменялись.

## R1 [P1] Право чтения ошибочно ограничено правом завершения
backend/app/services/maintenance.py: get_task и list_task_logs вызывают authorize_task_completion после TASK_READ/LOG_READ. Сотрудник по ROLE_MATRIX имеет R работ и журнала в своём отделении, а ограничение assigned_user_id применяется только к завершению/фиксации выполнения. Сейчас GET карточки и журнала задачи своего отделения с другим исполнителем возвращают403.

Воспроизведено через настоящий router на отдельном временном seed: task находится в employee.branch_ids[0], assigned_user_id другого пользователя; GET /tasks/{id} →403, GET /tasks/{id}/logs →403. Должны быть200 и scoped содержимое (в том числе пустой журнал), без предоставления права complete.

Исправить разделение read и complete policy. Убрать completion guard из чтения task/logs; проверить list_tasks и используемый predicate _is_task_visible_to_scope, чтобы общий список/total соответствовал read scope. Assignment-only правило для employee notifications сохранить по заданию; не переиспользовать его как общий read predicate. Complete не своей задачи в том же branch остаётся403; любые task/logs чужого branch404. Общую ROLE_MATRIX не расширять и не менять.

Regression: employee читает чужую по назначению task своего branch и её logs, list/total включают её; complete этой task403; своя assigned complete разрешена; чужое отделение404; notification assigned-only правило неизменно. Область изменений прежняя BE-06, без main/config/frontend/contracts/locks. После исправлений обновить tasks/reports/BE-06.md, вернуть IN_REVIEW и остановиться.

## Независимые проверки Codex
Все4 целевых maintenance tests прошли (23.88s,1 Starlette/httpx warning); bundled Python3.12 + site.addsitedir текущего venv, отдельный basetemp. Ruff check backend —All checks passed. Дополнительный API probe подтвердил R1. Просмотрены complete/replay/recurrence/notifications; новых блокирующих замечаний в этих проверенных сценариях не выявлено. Полный74tests и9operation parity повторно не выполнялись и не приписываются Codex.

BE-05/BE-07 пока остаются BLOCKED до принятия BE-06. Frontend задачи этим review не затронуты.
