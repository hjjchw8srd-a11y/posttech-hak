# BE-05 — Review Codex, 26.11.2026

Решение: CHANGES_REQUESTED. Production-код не изменялся.

## R1 — Нет контроля revision preview → commit (P1)

Нормативное требование docs/STORAGE.md:21: imports требуют совпадения snapshot revision preview. В services/imports.py preview хранит только scope_revision=user.version, commit не сравнивает revision данных и ограничивается повторной проверкой строк. Поэтому изменение данных, сохраняющее монотонность, не отклоняет устаревший preview.

Воспроизведение: существующий test_import_xlsx_commit_concurrency_ttl_scope_race_idempotency_and_restart выполнен в памяти с единственной заменой промежуточного manual reading value="70" на value="40". Предпросмотр содержит value=50 на 20 января, промежуточное показание value=40 на 18 января. Проверка assert stale_commit.status_code == 409 (строка 690) падает: commit допускается. Исходный тест ловит только нарушение монотонности.

Требуется сохранять исходную/ожидаемую ревизию и проверять её под exclusive lock до мутаций; определить ревизию с учётом записи самого preview. Повтор уже успешного Idempotency-Key должен по-прежнему возвращать прежний результат. Добавить regression на совместимое изменение между preview и commit и неизменность readings/аудита/preview при отказе. Если для хранения revision требуется изменение domain/codec/validator вне BE-05, передать Tech Lead точный запрос на расширение владения; контракт молча не менять.

## R2 — Целевой набор тестов не зелёный (P2)

Фактический прогон: 5 passed, 1 failed, 1 warning, 13.44s. test_exports_scope_isolation_filter_parity_formula_protection_and_formats падает на test_exports.py:348: ожидается apostrophe + LF + CR_TASK, фактически apostrophe + CR + CR_TASK. Экспорт сохраняет исходный CR и экранирует опасный текст; согласовать assertion с исходным значением, отдельно проверить LF и CR в CSV/XLSX и сохранение текстового типа. Не менять корректный экспорт только ради ошибочного ожидания теста.

## Проверки и пределы

- Целевые test_imports.py + test_exports.py: 5 pass / 1 fail.
- ruff check backend: All checks passed.
- Диагностический сценарий R1: воспроизведён без изменения production и исходных tests.
- Использован bundled Python 3.12 с зависимостями backend/.venv через site.addsitedir: штатный Python недоступен в sandbox. Полный backend suite в этом review не запускался. Заявленные исполнителем 90 passed независимо не подтверждены.
- Старое сообщение о конфликте test_analytics.py неактуально: domain-файл уже переименован в принятой BE-07.

INT-01 остаётся BLOCKED до исправления и повторной приёмки BE-05. Следующие задачи не запускать.
