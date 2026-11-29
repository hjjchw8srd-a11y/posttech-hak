# JSON Repository

Изменяемое состояние хранится в `data/demo-state.json` в UTF-8. Для сети 2.1 `data/dataset-2.1.zip` содержит базовые показания, тарифы, посещаемость и месячные представления ОПС. При чтении и проверках JSON-запись замещает базовую запись с тем же UUID, включая архивные метки. Резервная копия изменяемого снимка восстанавливается в паре с тем же индексом. Repository protocols скрывают файловые пути. ReadSnapshot неизменяем и содержит revision. UnitOfWork.transaction принимает ожидаемую версию записи. If-Match соответствует entity.version. Commit увеличивает версии записи и снимка.

## Запись и восстановление
1. Общий portalocker lock data/state.lock на чтение/запись. Lock timeout 5 секунд → 503 STORAGE_BUSY + Retry-After:1. Не удалять lock file вручную.
2. Под exclusive lock перечитать последний snapshot; проверить schema, FK, scope, версии и идемпотентность; не использовать snapshot до lock для commit.
3. Применить весь use case к копии; validate whole candidate, append audit и idempotency record в ту же транзакцию.
4. Записать temp в том же каталоге, flush + fsync. Предыдущий валидный snapshot атомарно скопировать через backup.tmp → demo-state.backup.json. Затем os.replace(temp, main). Ошибка до replace не меняет main; ошибка после replace не даёт повторного эффекта благодаря idempotency key.
5. POSIX fsync каталога; Windows гарантируется атомарная замена в рамках локальной файловой системы, а не абсолютная устойчивость к отключению питания. Сетевые диски и multi-host запрещены.
6. Ответ возвращается только после commit. При повреждении main старт прекращается с actionable error; не перетирать данные seed. Восстановление backup — отдельная явная команда с проверкой snapshot и сохранением повреждённого файла. Нет автоматического сброса.

Чтение под shared lock: load+validate, затем release и immutable snapshot. Exclusive fallback допустим на Windows, если shared не поддерживается. Один worker/один backend process; межпроцессный lock всё равно обязателен для seed/CLI. Sync handlers и filesystem операции выполняются в threadpool. Запись целого snapshot O(N) приемлема только для 64–100 объектов и демонстрационной нагрузки; бюджет 25 MB snapshot. По превышению — явный отказ 507 с инструкцией, не silent truncation.

PATCH/DELETE требуют If-Match: "<version>"; отсутствует → 428; stale → 412, включая races. Все POST с эффектом требуют Idempotency-Key UUID, кроме login/logout: повтор principal+route+key с тем же hash возвращает сохранённый результат, другой body →409. Успешный результат хранить 24 часа; время берётся из Clock. Нельзя раскрывать idempotency record другому пользователю.

Import commit — одна транзакция, все строки или ни одной. Проверки повторяются при commit, изменившийся scope/data →409 IMPORT_STALE. Preview не резервирует meter timestamps. Photo binary и JSON не общая транзакция: сначала durable file, затем metadata; ошибки оставляют orphan, не dangling metadata.

Seed CLI не доступен через HTTP. Первый запуск создаёт snapshot только при отсутствии main И backup; повтор --seed не перезаписывает. Reset только с --reset-demo --confirm и отдельным backup, никогда автоматически. Время, RNG, UUID namespace, Clock внедряются, тесты используют временные каталоги. Обязательные тесты crash-before-replace, corrupted startup, stale update, concurrency, повтор commit.

UnitOfWork expected_revision optional: imports требуют совпадения snapshot revision preview, обычный entity PATCH сравнивает только version изменяемых записей после reread под lock; несвязанные изменения сети не вызывают ложный412. Seed module запускать из backend (либо scripts задаёт PYTHONPATH=backend); tests и scripts команды из корня.
