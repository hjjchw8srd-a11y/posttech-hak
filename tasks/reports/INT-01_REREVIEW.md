# INT-01 — повторное review Codex, 26.11.2026

Решение: CHANGES_REQUESTED. R1 закрыто; R2 закрыто частично. INT-02 BLOCKED. Код не менялся.

## R1 — принято

build_exports_test_app теперь безусловно устанавливает переданный reporting_service. Целевые тесты экспорта проходят; production wiring сохранён.

## R2 — comparator всё ещё пропускает несовместимости (P2)

backend/tests/contracts/test_runtime_parity.py:
- _semantic_schema собирает format/pattern/minLength/maxLength, но _compare_schemas их не сравнивает.
- minimum/maximum сравниваются только когда присутствуют с обеих сторон: удаление runtime-ограничения проходит.
- ветка нового runtime enum при отсутствующем spec enum сравнивает множество enum с самим собой и никогда не выдаёт ошибку. Ограничение входа новым enum несовместимо.
- схемы query/header параметров проверяются только по types/enum, ограничения остаются без проверки.
- requestBody.required не сравнивается, поэтому превращение обязательного тела в необязательное тоже не обнаруживается.

Диагностические вызовы _compare_schemas подтвердили [] (нет ошибок) для четырёх изменений: исчез maximum=100; исчез format=uuid; исчез pattern; появился enum=['only'] у неограниченного строкового входа. Это не эквивалентные формы JSON Schema.

Требуется завершить сравнение уже нормализованных ограничений, включая отсутствие обязательного ограничения; проверять схемы параметров тем же comparator, обязательность requestBody; исправить ветку enum с учётом направления request/response. Добавить негативные regression-тесты на перечисленные случаи, чтобы они не скрывались зелёным прогоном. Существующие runtime/custom-validator различия не маскировать общими пропусками: фиксировать точную необходимость и поведенческую проверку. Normative contract не менять.

## R3 — исправить выявленный gap BE-06 вместо allowlist (P2)

KNOWN_BE06_EMPTY_REQUEST_BODY_GAP пропускает POST /api/v1/notifications/{id}/read. В backend/app/api/routes/maintenance.py:read_notification нет payload DTO, поэтому не объявляется обязательное application/json Empty body и не применяется валидация лишних полей тела. Отправка {} не доказывает соответствие: её допускает и endpoint, который вообще не читает body.

Tech Lead разрешает точечное расширение INT-01:
- backend/app/api/routes/maintenance.py: только добавить строгий пустой DTO в параметры read_notification и необходимый import; можно переиспользовать существующий EmptyDTO. Бизнес-логику сервиса не менять.
- backend/tests/api/test_maintenance.py: только regression для тела read_notification при необходимости; основной contract regression можно разместить в уже разрешённом test_runtime_parity.py.

Проверить: {} с корректными headers проходит; отсутствие обязательного body / неизвестное поле / null отклоняются 422 без записи. Удалить KNOWN_BE06_EMPTY_REQUEST_BODY_GAP и проверять маршрут без исключения. Это разрешение на минимальную правку в рамках текущего review; отдельного согласования владельца для неё не требуется.

## Независимые результаты

- test_runtime_parity.py + test_exports.py: 6 passed, 1 warning in 7.52s.
- ruff check backend: All checks passed.
- Существующие 5 mutation-тестов проходят, но не покрывают указанные false negatives.
- Запуск через bundled Python 3.12 с site.addsitedir(backend/.venv/Lib/site-packages). Полный scripts/check.ps1 независимо не повторялся; заявленные 93 passed/44 passed — результаты исполнителя.

После точечных исправлений выполнить целевые проверки и полный scripts/check.ps1 до exit 0, обновить отчёт и вернуть IN_REVIEW. INT-02, БД, Docker, push и субагенты не разрешены.
