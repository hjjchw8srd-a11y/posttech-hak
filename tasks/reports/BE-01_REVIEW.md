# Code Review BE-01 — 26.11.2026

Решение Codex: CHANGES_REQUESTED. Обнаружены5 воспроизведённых дефектов. Код не исправлялся; проверки выполнялись на временных snapshot, рабочий data/demo-state.json не изменялся. Применён code-review; изучены задача, отчёт, domain/repository/storage и целевые tests. Git отсутствует: истории diff нет, review относится к текущим файлам.

## B1 [P1] Успешный commit может записать снимок, который невозможно прочитать
Файлы: backend/app/storage/validator.py:273, backend/app/storage/json_uow.py:439–458, backend/app/storage/codec.py:157–160.

validate_snapshot проверяет visitors<0, но не строгий int (bool проходит); общая валидация записи не совпадает со строгим decoder. Воспроизведение на свежем seed: replace(visitor,visitors=True) → repository.update → commit завершается успешно; следующий read_snapshot выбрасывает StorageCorruptedError: «Некорректное целое поле visitor_statistics.visitors». Type hints dataclass не валидируют вход во время исполнения. Нарушен инвариант STORAGE: весь candidate обязан быть валидным до durable replace.

Исправить границу записи: проверять полную структуру/типы и domain invariants candidate теми же правилами, что load; не полагаться только на будущий Pydantic API. Не заменять исходный main/backup при invalid candidate. Проверить остальные metadata/int/enum/Decimal/nullable поля, чтобы writer не мог создать нечитабельный snapshot. Уместен общий schema-validation/round-trip barrier до записи, без дублирования всех правил вручную.

Regression: invalid bool visitors и version0/new record отвергаются ДО замены файла; main/backup bytes и revision неизменны, read_snapshot успешен. Валидная транзакция остаётся допустимой.

## B2 [P1] Запись после явного commit возвращает успех, но теряется
Файлы: backend/app/storage/json_uow.py:439–458,516–518; backend/app/repositories/__init__.py:294–325.

Воспроизведение: в одном transaction обновить address=REVIEW_FIRST, вызвать tx.commit(), затем update той же branch с возвращённой version, address=REVIEW_SECOND. Второй update возвращает REVIEW_SECOND, но при выходе _committed=True блокирует auto-commit. После restart на диске REVIEW_FIRST. Повторный commit тоже не сохраняет второе изменение, а возвращает изменённый in-memory snapshot. Репозитории можно сохранять и после выхода из with, без закрытия состояния.

Решение: явный commit закрывает transaction для дальнейших мутаций; add/update/archive/save_idempotency должны выдавать domain error при committed/closed. Повторный commit может быть idempotent, но возвращает только реально зафиксированный snapshot. Выход без commit с exception должен закрывать tx и не оставлять возможность мутировать её как рабочую. Не вводить неявную вторую транзакцию.

Regression: commit→update, commit→add/archive/idempotency write и mutation после exit отвергаются явно; commit result соответствует read_snapshot; обычный auto-commit и exception rollback проходят.

## B3 [P1] Fallback блокировки ловит ошибки из тела операции и повторно yield
Файл: backend/app/storage/json_uow.py:97–145, особенно118,124,134.

Воспроизведение: with acquire_file_lock(temp_path,exclusive=False): raise OSError('REVIEW_SIMULATED_IO_ERROR'). Фактический результат: RuntimeError «generator didn't stop after throw()» вместо исходной IO ошибки. except вокруг yield перехватывает не только acquisition errors; shared fallback пытается повторно yield после исключения из пользовательского тела. В exclusive режиме IO ошибки записи также ошибочно превращаются в StorageBusyError (503 busy), хотя lock был успешно получен.

Исправить: fallback SH→EX применяется только к отказу приобретения shared lock, до единственного yield. Исключения из load/fsync/replace/use-case не повторяют тело и не маскируются под busy; release выполняется всегда. Ошибки реального timeout отдельно StorageBusyError, остальные IO — исходная ошибка или корректная domain classification без повторной операции.

Regression: shared/exclusive body OSError, ошибка read/replace, lock timeout и неподдержанный shared acquisition; тело вызывается ровно один раз, нет generator RuntimeError, после ошибки lock доступен другому writer.

## B4 [P1] Append-only журналы позволяют перезаписать историю
Файлы: backend/app/storage/json_uow.py:262–275; backend/app/repositories/__init__.py:304–325.

maintenance_logs и audit_logs созданы с archivable=False, но этот флаг проверяется только archive(), update() не ограничен. Воспроизведение на временном seed: tx.maintenance_logs.update(replace(log,note='REVIEW_REWRITTEN_HISTORY'),admin_scope,expected_version=log.version) успешно сохранило изменённую историю. Это противоречит DATA_MODEL: журналы append-only, исправление новым событием.

Исправить отдельную append-only policy/protocol для этих двух коллекций: add/read разрешены согласно scope, update/archive запрещены; не запрещать update всем archivable=False коллекциям, т.к. sessions/import_previews должны менять служебное состояние. Обеспечить scoped чтение audit и механизм trusted append для действий не-администратора на следующем auth/service этапе (не создавать HTTP auth здесь).

Regression: существующие maintenance_log и audit невозможно update/archive даже admin; невалидный rewrite не меняет main/revision. Добавление нового события допускается; исправление новым событием сохраняет исходное.

## B5 [P1] Immutable mappings заморожены только на верхнем уровне
Файлы: backend/app/domain/common.py:130–133; backend/app/storage/codec.py:222–225 и decode audit/import/idempotency.

freeze_mapping возвращает MappingProxyType(dict(value)); вложенные dict/list остаются mutable. Воспроизведение: frozen=freeze_mapping({'items':[{'label':'original'}]}); frozen['items'][0]['label']='REVIEW_MUTATED' успешно. Таким образом before/after audit, import rows/results и idempotency responses внутри ReadSnapshot могут меняться без repository, version/revision или dirty flag. Shallow copy в MutableSnapshotState разделяет эти значения с base snapshot, что нарушает изоляцию snapshot/rollback.

Исправить recursive freeze вложенных контейнеров (mapping→read-only, sequence→immutable) и согласованный recursive thaw/serialization для JSON. При add/save также устранять alias с внешним mutable request, не только при decoding. Не менять wire/storage JSON формат и не терять типы/scalar Decimal representations.

Regression: loaded snapshot и tx.snapshot вложенные значения неизменяемы, попытка изменения/изменение исходного request не меняет сохранённый snapshot; round-trip nested audit/idempotency/import сохраняет данные. Failed transaction не меняет base snapshot.

## Результаты независимых проверок

Обычный .venv/Scripts/python.exe снова не запускается из среды Codex (launcher error101 с путём основного Python). Чтобы проверить сами модули без переустановки, использован bundled Python3.12 из runtime Codex и `site.addsitedir` для текущих backend/.venv/Lib/site-packages. Это альтернативный интерпретатор той же minor версии, а не изменение окружения/lockfiles проекта.

- Целевой pytest storage+seed: **11 passed,3 deselected,1 warning**. Исключены concurrent_writers, seed_cli, restore_refuses_corrupted_backup_and_cli — они запускают дочерний interpreter, которому требуется отдельная настройка среды. Полный14/23 pass Codex НЕ заявляет.
- Первые диагностические попытки alternative interpreter упёрлись в pytest temp permissions и отсутствие pywin32 .pth registration; устранено в review launcher через новый basetemp и site.addsitedir. Это не дефекты проекта.
- B1–B5 проверены отдельными выполняемыми probes на временном JSON, без правки source и data/demo-state.json.
- Фактические строки probe: INVALID_TYPED_COMMIT_SUCCEEDED=True; READ_AFTER_COMMIT=StorageCorruptedError; POST_COMMIT_UPDATE_RETURNED=REVIEW_SECOND, POST_COMMIT_PERSISTED_ADDRESS=REVIEW_FIRST; LOCK_BODY_OSERROR=RuntimeError generator didn't stop after throw(); APPEND_ONLY_LOG_UPDATE_PERSISTED=True; IMMUTABLE_NESTED_MAPPING_MUTATED=REVIEW_MUTATED.
- Собственный полный check/чистая переустановка/frontend проверки не запускались: frontend не относится к BE-01, а блокирующие backend дефекты уже подтверждены. 14/23 pass полного отчёта Antigravity не покрывают найденные сценарии.

## Ограничение timezone
Fixed-offset fallback для Europe/Moscow приемлем для фиксированной демонстрационной истории2025–2026 и выбранных4 регионов. Он не является полной реализацией IANA и исторических переходов по всей РФ. Не блокирует эту ограниченную seed-задачу. На интеграции добавить tzdata через владельца lockfile и убрать/ограничить fallback, прежде чем разрешать произвольные timezone/history. Нельзя называть fallback универсальным исторически точным.

## Следующее действие
Выполнить только B1–B5 в прежней области BE-01; добавить regression cases в backend/tests/storage и при необходимости seed round-trip test. Не править frontend/main/config/contracts/lockfiles и не начинать BE-02. Полный список команд остаётся в задании BE-01; после исправлений целевые tests, Ruff и check.ps1, реальные результаты в tasks/reports/BE-01.md, статус IN_REVIEW и остановка. FE-01 независима; её состояние этот review не меняет.
